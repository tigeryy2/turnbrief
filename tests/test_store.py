import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from turnbrief.adapters import HookEvent, normalize_hook
from turnbrief.store import Store


def stop(turn_id: str, mode: str = "default") -> HookEvent:
    return HookEvent(
        source="codex",
        event="Stop",
        source_session_id="session-1",
        source_turn_id=turn_id,
        cwd="/repo",
        permission_mode=mode,
        assistant_message="done",
        raw={},
    )


def test_first_stop_wins_and_plan_turn_does_not_enqueue(tmp_path: Path) -> None:
    store = Store(tmp_path / "turnbrief.sqlite3")
    store.initialize()
    project_id = store.enable_project("/repo", "/repo/.git", "default")

    first = store.record_event(project_id, stop("turn-1"))
    duplicate = store.record_event(project_id, stop("turn-1"))
    planned = store.record_event(project_id, stop("turn-2", "plan"))

    assert first.job_id is not None
    assert duplicate.duplicate is True
    assert duplicate.job_id is None
    assert planned.job_id is None
    assert store.pending_jobs() == [first.job_id]


def test_publication_never_regresses(tmp_path: Path) -> None:
    store = Store(tmp_path / "turnbrief.sqlite3")
    store.initialize()
    project_id = store.enable_project("/repo", "/repo/.git", "default")
    older = store.record_event(project_id, stop("turn-1"))
    newer = store.record_event(project_id, stop("turn-2"))

    older_lease = store.claim_job(older.job_id, 30)
    newer_lease = store.claim_job(newer.job_id, 30)
    assert older_lease is not None and newer_lease is not None

    assert store.publish(newer_lease, "/newer.html").is_latest is True
    older_result = store.publish(older_lease, "/older.html")
    assert older_result.accepted is True
    assert older_result.is_latest is False
    assert store.project_latest(project_id) == "/newer.html"


def test_claude_fallback_stop_attaches_to_latest_prompt(tmp_path: Path) -> None:
    store = Store(tmp_path / "turnbrief.sqlite3")
    store.initialize()
    project_id = store.enable_project("/repo", "/repo/.git", "default")
    prompt = HookEvent(
        source="claude",
        event="UserPromptSubmit",
        source_session_id="session-1",
        source_turn_id="fallback-prompt",
        cwd="/repo",
        permission_mode="default",
        prompt="Fix it",
        raw={},
    )
    finished = HookEvent(
        source="claude",
        event="Stop",
        source_session_id="session-1",
        source_turn_id="fallback-stop",
        cwd="/repo",
        permission_mode="default",
        turn_match="latest_open",
        assistant_message="Fixed.",
        raw={},
    )

    store.record_event(project_id, prompt)
    result = store.record_event(project_id, finished)

    assert result.job_id is not None
    context = store.job_context(result.job_id)
    assert context is not None
    assert context.prompt == "Fix it"

    duplicate = store.record_event(project_id, finished)
    assert duplicate.duplicate is True
    assert duplicate.job_id is None
    assert store.pending_jobs() == [result.job_id]


def test_claude_fallback_stop_advances_across_multiple_turns(tmp_path: Path) -> None:
    store = Store(tmp_path / "turnbrief.sqlite3")
    store.initialize()
    project_id = store.enable_project("/repo", "/repo/.git", "default")

    def event(name: str, **values) -> HookEvent:
        return normalize_hook(
            "claude",
            {
                "hook_event_name": name,
                "session_id": "session-1",
                "cwd": "/repo",
                "permission_mode": "default",
                **values,
            },
        )

    first_prompt = event("UserPromptSubmit", prompt="First task")
    first_stop = event("Stop", last_assistant_message="First result")
    second_prompt = event("UserPromptSubmit", prompt="Second task")
    second_stop = event("Stop", last_assistant_message="Second result")
    assert first_stop.source_turn_id == second_stop.source_turn_id

    store.record_event(project_id, first_prompt)
    first = store.record_event(project_id, first_stop)
    store.record_event(project_id, second_prompt)
    second = store.record_event(project_id, second_stop)
    replay = store.record_event(project_id, second_stop)

    assert first.job_id is not None
    assert second.job_id is not None
    assert second.job_id != first.job_id
    assert replay.duplicate is True
    assert store.pending_jobs() == [first.job_id, second.job_id]


def test_subagent_stop_never_enqueues_report(tmp_path: Path) -> None:
    store = Store(tmp_path / "turnbrief.sqlite3")
    store.initialize()
    project_id = store.enable_project("/repo", "/repo/.git", "default")
    store.record_event(
        project_id,
        HookEvent(
            source="codex",
            event="UserPromptSubmit",
            source_session_id="session-1",
            source_turn_id="turn-1",
            cwd="/repo",
            permission_mode="default",
            prompt="Parent task",
            raw={},
        ),
    )
    child = store.record_event(
        project_id,
        HookEvent(
            source="codex",
            event="SubagentStop",
            source_session_id="session-1",
            source_turn_id="turn-1",
            cwd="/repo",
            permission_mode="default",
            assistant_message="Child summary",
            agent_id="child-1",
            agent_type="reviewer",
            raw={},
        ),
    )

    assert child.job_id is None
    assert store.pending_jobs() == []


def test_unmatched_subagent_stop_does_not_create_turn(tmp_path: Path) -> None:
    store = Store(tmp_path / "turnbrief.sqlite3")
    store.initialize()
    project_id = store.enable_project("/repo", "/repo/.git", "default")
    event = normalize_hook(
        "claude",
        {
            "hook_event_name": "SubagentStop",
            "session_id": "session-1",
            "cwd": "/repo",
            "permission_mode": "default",
            "agent_id": "child-1",
            "agent_type": "reviewer",
            "last_assistant_message": "Child summary",
        },
    )

    result = store.record_event(project_id, event)

    assert result.job_id is None
    with store.connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM turns").fetchone()[0] == 0
    assert store.pending_jobs() == []


def test_newer_session_can_publish_after_high_sequence_old_session(tmp_path: Path) -> None:
    store = Store(tmp_path / "turnbrief.sqlite3")
    store.initialize()
    project_id = store.enable_project("/repo", "/repo/.git", "default")
    old_jobs = [store.record_event(project_id, stop(f"old-{index}")).job_id for index in range(3)]
    assert all(old_jobs)
    old_lease = store.claim_job(old_jobs[-1], 30)
    assert old_lease is not None
    assert store.publish(old_lease, "/old.html").is_latest is True
    new_turn = stop("new-1")
    new_turn = HookEvent(**{**new_turn.__dict__, "source_session_id": "session-2"})
    new_job = store.record_event(project_id, new_turn).job_id
    assert new_job is not None

    new_lease = store.claim_job(new_job, 30)
    assert new_lease is not None
    assert store.publish(new_lease, "/new.html").is_latest is True
    assert store.project_latest(project_id) == "/new.html"


def test_clear_creates_distinct_report_epoch(tmp_path: Path) -> None:
    from turnbrief.config import Paths
    from turnbrief.worker import _report_directory

    store = Store(tmp_path / "turnbrief.sqlite3")
    store.initialize()
    project_id = store.enable_project("/repo", "/repo/.git", "default")
    first_job = store.record_event(project_id, stop("turn-1")).job_id
    assert first_job is not None
    store.record_event(
        project_id,
        HookEvent(
            source="codex",
            event="SessionStart",
            source_session_id="session-1",
            source_turn_id="unused",
            cwd="/repo",
            permission_mode="default",
            source_name="clear",
            raw={},
        ),
    )
    second_job = store.record_event(project_id, stop("turn-2")).job_id
    assert second_job is not None
    first = store.job_context(first_job)
    second = store.job_context(second_job)
    assert first is not None and second is not None

    assert first.epoch == 1
    assert second.epoch == 2
    assert _report_directory(Paths(data_dir=tmp_path), first) != _report_directory(
        Paths(data_dir=tmp_path), second
    )


def test_only_one_concurrent_worker_claims_job(tmp_path: Path) -> None:
    database = tmp_path / "turnbrief.sqlite3"
    store = Store(database)
    store.initialize()
    project_id = store.enable_project("/repo", "/repo/.git", "default")
    job_id = store.record_event(project_id, stop("turn-1")).job_id
    assert job_id is not None

    def claim():
        return Store(database).claim_job(job_id, 30)

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: claim(), range(2)))

    assert sum(result is not None for result in results) == 1


def test_reclaimed_attempt_rejects_stale_completion(tmp_path: Path) -> None:
    store = Store(tmp_path / "turnbrief.sqlite3")
    store.initialize()
    project_id = store.enable_project("/repo", "/repo/.git", "default")
    job_id = store.record_event(project_id, stop("turn-1")).job_id
    assert job_id is not None
    stale = store.claim_job(job_id, 30)
    assert stale is not None
    with store.connect() as connection:
        connection.execute(
            "UPDATE jobs SET lease_until='2000-01-01T00:00:00+00:00' WHERE id=?", (job_id,)
        )
    current = store.claim_job(job_id, 30)
    assert current is not None

    rejected = store.publish(stale, "/stale.html")
    accepted = store.publish(current, "/current.html")

    assert rejected.accepted is False
    assert accepted.is_latest is True
    assert store.project_latest(project_id) == "/current.html"
    with store.connect() as connection:
        attempts = connection.execute(
            "SELECT number, outcome FROM attempts WHERE job_id=? ORDER BY number", (job_id,)
        ).fetchall()
    assert [tuple(row) for row in attempts] == [(1, "abandoned"), (2, "succeeded")]


def test_initialize_migrates_existing_job_order_without_resetting_publication(
    tmp_path: Path,
) -> None:
    database = tmp_path / "turnbrief.sqlite3"
    with closing(sqlite3.connect(database)) as connection:
        connection.executescript(
            """
            CREATE TABLE projects (
                id INTEGER PRIMARY KEY, root TEXT NOT NULL, identity TEXT NOT NULL UNIQUE,
                profile TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1, latest_path TEXT,
                published_sequence INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE sessions (
                id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id),
                source TEXT NOT NULL, source_session_id TEXT NOT NULL, epoch INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                UNIQUE(project_id, source, source_session_id, epoch)
            );
            CREATE TABLE turns (
                id INTEGER PRIMARY KEY, session_id INTEGER NOT NULL REFERENCES sessions(id),
                source_turn_id TEXT NOT NULL, sequence INTEGER NOT NULL, cwd TEXT NOT NULL,
                permission_mode TEXT NOT NULL DEFAULT 'default', prompt TEXT, assistant_message TEXT,
                stop_recorded INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                UNIQUE(session_id, source_turn_id), UNIQUE(session_id, sequence)
            );
            CREATE TABLE jobs (
                id INTEGER PRIMARY KEY, turn_id INTEGER NOT NULL UNIQUE REFERENCES turns(id),
                status TEXT NOT NULL DEFAULT 'pending', attempt_count INTEGER NOT NULL DEFAULT 0,
                available_at TEXT NOT NULL, lease_until TEXT, report_path TEXT, error TEXT,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            INSERT INTO projects VALUES (1, '/repo', 'identity', 'default', 1, '/old.html', 1, 't', 't');
            INSERT INTO sessions VALUES (1, 1, 'codex', 'session-1', 1, 't', 't');
            INSERT INTO turns VALUES (1, 1, 'turn-1', 1, '/repo', 'default', NULL, 'done', 1, 't', 't');
            INSERT INTO jobs VALUES (1, 1, 'succeeded', 1, 't', NULL, '/old.html', NULL, 't', 't');
            """
        )

    store = Store(database)
    store.initialize()
    with store.connect() as connection:
        job = connection.execute(
            "SELECT publication_sequence, lease_token FROM jobs WHERE id=1"
        ).fetchone()
        project = connection.execute(
            "SELECT next_publication_sequence, published_sequence FROM projects WHERE id=1"
        ).fetchone()

    assert tuple(job) == (1, None)
    assert tuple(project) == (1, 1)
