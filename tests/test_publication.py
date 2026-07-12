from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest

from turnbrief.adapters import HookEvent
from turnbrief.config import Paths
from turnbrief.publication import delete_reports, publish_report
from turnbrief.store import Store


def _stop(turn_id: str, project: Path) -> HookEvent:
    return HookEvent(
        source="codex",
        event="Stop",
        source_session_id="session-1",
        source_turn_id=turn_id,
        cwd=str(project),
        permission_mode="default",
        assistant_message="done",
        raw={},
    )


def test_older_completion_cannot_regress_latest_projection(tmp_path: Path, monkeypatch) -> None:
    paths = Paths(data_dir=tmp_path / "data", config_dir=tmp_path / "config")
    paths.ensure()
    project = tmp_path / "project"
    project.mkdir()
    store = Store(paths.database)
    store.initialize()
    project_id = store.enable_project(str(project), str(project), "default")
    older_id = store.record_event(project_id, _stop("older", project)).job_id
    newer_id = store.record_event(project_id, _stop("newer", project)).job_id
    assert older_id is not None and newer_id is not None
    older = store.claim_job(older_id, 30)
    newer = store.claim_job(newer_id, 30)
    assert older is not None and newer is not None
    monkeypatch.setattr("turnbrief.publication._schedule_open_locked", lambda *_: None)

    barrier = Barrier(2)

    def complete(lease, content):
        barrier.wait()
        return publish_report(
            store,
            paths,
            lease,
            content,
            failed=False,
            open_debounce_seconds=0,
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(
            executor.map(
                lambda item: complete(*item),
                [(newer, "NEWER"), (older, "OLDER")],
            )
        )

    assert all(result.accepted for result in results)
    newest = Path(store.project_latest(project_id))
    assert newest.read_text() == "NEWER"
    assert (newest.parent / "latest.html").read_text() == "NEWER"
    index = (newest.parent / "index.html").read_text()
    assert "turn-00001.html" in index
    assert "turn-00002.html" in index


def test_deletion_clears_projections_and_does_not_block_reused_job_id(
    tmp_path: Path, monkeypatch
) -> None:
    paths = Paths(data_dir=tmp_path / "data", config_dir=tmp_path / "config")
    paths.ensure()
    project = tmp_path / "project"
    project.mkdir()
    store = Store(paths.database)
    store.initialize()
    project_id = store.enable_project(str(project), str(project), "default")
    first_id = store.record_event(project_id, _stop("first", project)).job_id
    assert first_id is not None
    first = store.claim_job(first_id, 30)
    assert first is not None
    monkeypatch.setattr("turnbrief.publication._schedule_open_locked", lambda *_: None)
    first_result = publish_report(
        store,
        paths,
        first,
        "FIRST",
        failed=False,
        open_debounce_seconds=0,
    )
    assert first_result.path is not None
    directory = first_result.path.parent

    assert delete_reports(store, paths, "turn", str(first_id), project_id) == 1
    assert store.project_latest(project_id) is None
    assert not directory.exists()
    stale = publish_report(
        store,
        paths,
        first,
        "STALE",
        failed=False,
        open_debounce_seconds=0,
    )
    assert stale.accepted is False
    assert not directory.exists()
    with store.connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0

    second_id = store.record_event(project_id, _stop("second", project)).job_id
    assert second_id == first_id
    second = store.claim_job(second_id, 30)
    assert second is not None
    second_result = publish_report(
        store,
        paths,
        second,
        "SECOND",
        failed=False,
        open_debounce_seconds=0,
    )

    assert second.publication_sequence > first.publication_sequence
    assert second_result.is_latest is True
    assert Path(store.project_latest(project_id)).read_text() == "SECOND"


@pytest.mark.parametrize("kind", ["session", "project"])
def test_aggregate_deletion_removes_derived_report_tree(
    kind: str, tmp_path: Path, monkeypatch
) -> None:
    paths = Paths(data_dir=tmp_path / "data", config_dir=tmp_path / "config")
    paths.ensure()
    project = tmp_path / "project"
    project.mkdir()
    store = Store(paths.database)
    store.initialize()
    project_id = store.enable_project(str(project), str(project), "default")
    job_id = store.record_event(project_id, _stop("turn-1", project)).job_id
    assert job_id is not None
    lease = store.claim_job(job_id, 30)
    assert lease is not None
    monkeypatch.setattr("turnbrief.publication._schedule_open_locked", lambda *_: None)
    published = publish_report(
        store,
        paths,
        lease,
        "REPORT",
        failed=False,
        open_debounce_seconds=0,
    )
    assert published.path is not None
    project_report_directory = published.path.parent.parent
    identifier = "session-1" if kind == "session" else str(project_id)

    assert delete_reports(store, paths, kind, identifier, project_id) == 1

    if kind == "session":
        assert project_report_directory.exists()
        assert list(project_report_directory.iterdir()) == []
        assert store.project_latest(project_id) is None
    else:
        assert not project_report_directory.exists()
        assert store.find_project(str(project)) is None
