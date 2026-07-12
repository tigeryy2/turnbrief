from pathlib import Path

from turnbrief.config import Paths
from turnbrief.hook import handle_hook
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
