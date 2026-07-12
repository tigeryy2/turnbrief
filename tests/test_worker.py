from pathlib import Path

from turnbrief.adapters import HookEvent
from turnbrief.config import Paths, Profile, UserConfig, save_config
from turnbrief.store import Store
from turnbrief.worker import run_job


def test_job_publishes_sanitized_immutable_and_latest_reports(tmp_path: Path, monkeypatch) -> None:
    project = tmp_path / "project"
    project.mkdir()
    paths = Paths(data_dir=tmp_path / "data", config_dir=tmp_path / "config")
    paths.ensure()
    save_config(
        paths,
        UserConfig(profiles={"default": Profile(open_debounce_seconds=0)}),
    )
    store = Store(paths.database)
    store.initialize()
    project_id = store.enable_project(str(project), str(project), "default")
    result = store.record_event(
        project_id,
        HookEvent(
            source="codex",
            event="Stop",
            source_session_id="session-1",
            source_turn_id="turn-1",
            cwd=str(project),
            permission_mode="default",
            assistant_message="Implemented it.",
            raw={},
        ),
    )
    assert result.job_id is not None

    monkeypatch.setattr(
        "turnbrief.worker.run_reviewer",
        lambda *_: (
            "<html><head><title>Brief</title></head><body><script>x</script>"
            "<h1>Implementation completed successfully</h1>"
            "<p>sk-proj-abcdefghijklmnopqrstuvwxyz123456</p></body></html>"
        ),
    )
    monkeypatch.setattr("turnbrief.publication._schedule_open_locked", lambda *_: None)

    run_job(result.job_id, paths)

    jobs = store.job_statuses()
    assert jobs[0]["status"] == "succeeded"
    immutable = Path(jobs[0]["report_path"])
    latest = immutable.parent / "latest.html"
    assert immutable.exists()
    assert latest.exists()
    assert "<script" not in immutable.read_text()
    assert "sk-proj" not in immutable.read_text()
    assert "Repository · project" in immutable.read_text()
    assert "Content-Security-Policy" in latest.read_text()
    assert "turn-00001.html" in (immutable.parent / "index.html").read_text()


def test_dispatch_claims_each_pending_job_once(tmp_path: Path, monkeypatch) -> None:
    from turnbrief.worker import dispatch

    project = tmp_path / "project"
    project.mkdir()
    paths = Paths(data_dir=tmp_path / "data", config_dir=tmp_path / "config")
    paths.ensure()
    save_config(paths, UserConfig())
    store = Store(paths.database)
    store.initialize()
    project_id = store.enable_project(str(project), str(project), "default")
    for sequence in range(3):
        store.record_event(
            project_id,
            HookEvent(
                source="codex",
                event="Stop",
                source_session_id="session-1",
                source_turn_id=f"turn-{sequence}",
                cwd=str(project),
                permission_mode="default",
                assistant_message="done",
                raw={},
            ),
        )
    launches = []
    monkeypatch.setattr(
        "turnbrief.worker.subprocess.Popen", lambda command, **_: launches.append(command)
    )

    dispatch(paths)
    dispatch(paths)

    assert len(launches) == 3
    assert len({command[-1] for command in launches}) == 3
