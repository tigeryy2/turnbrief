import io
from pathlib import Path
from types import SimpleNamespace

from turnbrief.config import Paths
from turnbrief.hook import handle_hook, recent_hook_errors, record_hook_error, run_hook
from turnbrief.project import canonical_project
from turnbrief.store import Store


def test_enabled_stop_persists_and_wakes_dispatcher(tmp_path: Path, monkeypatch) -> None:
    project = tmp_path / "project"
    project.mkdir()
    paths = Paths(data_dir=tmp_path / "data", config_dir=tmp_path / "config")
    store = Store(paths.database)
    store.initialize()
    root, identity = canonical_project(project)
    store.enable_project(str(root), identity, "default")
    woke = []
    monkeypatch.setattr("turnbrief.hook._wake_dispatcher", lambda: woke.append(True))

    handled = handle_hook(
        "codex",
        {
            "hook_event_name": "Stop",
            "session_id": "session-1",
            "turn_id": "turn-1",
            "cwd": str(project),
            "permission_mode": "default",
            "last_assistant_message": "Done sk-proj-abcdefghijklmnopqrstuvwxyz123456",
        },
        paths,
    )

    assert handled is True
    assert woke == [True]
    assert len(store.pending_jobs()) == 1
    with store.connect() as connection:
        payload = connection.execute("SELECT payload_json FROM events").fetchone()[0]
    assert "sk-proj" not in payload


def test_every_enabled_hook_wakes_dispatcher_for_recovery(tmp_path: Path, monkeypatch) -> None:
    project = tmp_path / "project"
    project.mkdir()
    paths = Paths(data_dir=tmp_path / "data", config_dir=tmp_path / "config")
    store = Store(paths.database)
    store.initialize()
    root, identity = canonical_project(project)
    store.enable_project(str(root), identity, "default")
    woke = []
    monkeypatch.setattr("turnbrief.hook._wake_dispatcher", lambda: woke.append(True))

    handled = handle_hook(
        "codex",
        {
            "hook_event_name": "UserPromptSubmit",
            "session_id": "session-1",
            "turn_id": "turn-1",
            "cwd": str(project),
            "prompt": "Continue",
        },
        paths,
    )

    assert handled is True
    assert woke == [True]


def test_hook_error_journal_is_bounded_and_redacted(tmp_path: Path) -> None:
    paths = Paths(data_dir=tmp_path / "data", config_dir=tmp_path / "config")

    record_hook_error(
        "codex",
        RuntimeError('password="correct horse battery staple" at /Users/alice/.ssh/id_rsa'),
        paths,
    )

    errors = recent_hook_errors(paths)
    assert len(errors) == 1
    assert errors[0]["source"] == "codex"
    assert "correct horse" not in errors[0]["error"]
    assert ".ssh" not in errors[0]["error"]


def test_run_hook_persists_unexpected_failures(tmp_path: Path, monkeypatch) -> None:
    paths = Paths(data_dir=tmp_path / "data", config_dir=tmp_path / "config")
    monkeypatch.setenv("TURNBRIEF_DATA_DIR", str(paths.data_dir))
    monkeypatch.setenv("TURNBRIEF_CONFIG_DIR", str(paths.config_dir))
    monkeypatch.setattr(
        "turnbrief.hook.sys.stdin",
        SimpleNamespace(buffer=io.BytesIO(b'{"hook_event_name":"Stop"}')),
    )
    monkeypatch.setattr(
        "turnbrief.hook.handle_hook",
        lambda *_: (_ for _ in ()).throw(RuntimeError("unexpected failure")),
    )

    assert run_hook("codex") == 0
    assert recent_hook_errors(paths)[0]["error"] == "RuntimeError: unexpected failure"
