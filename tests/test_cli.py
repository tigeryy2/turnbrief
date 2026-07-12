import argparse
import subprocess
from pathlib import Path

import pytest

from turnbrief.cli import command_update


def test_update_reinstalls_uv_tool(monkeypatch, tmp_path: Path, capsys) -> None:
    tools = tmp_path / "tools"
    prefix = tools / "turnbrief"
    calls: list[list[str]] = []
    monkeypatch.setattr("turnbrief.cli.sys.prefix", str(prefix))
    monkeypatch.setattr("turnbrief.cli.shutil.which", lambda name: "/usr/bin/uv")
    monkeypatch.setattr("turnbrief.cli._installed_source", lambda: "file:///repo/turnbrief")

    def run(command, **kwargs):
        calls.append(command)
        if command[1:] == ["tool", "dir"]:
            return subprocess.CompletedProcess(command, 0, stdout=str(tools), stderr="")
        if command[1:] == ["tool", "upgrade", "--reinstall", "turnbrief"]:
            return subprocess.CompletedProcess(command, 0)
        return subprocess.CompletedProcess(command, 0, stdout="0.1.1\n", stderr="")

    monkeypatch.setattr("turnbrief.cli.subprocess.run", run)

    assert command_update(argparse.Namespace()) == 0
    assert ["/usr/bin/uv", "tool", "upgrade", "--reinstall", "turnbrief"] in calls
    assert "Updated Turnbrief to 0.1.1" in capsys.readouterr().out


def test_update_rejects_non_uv_environment(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr("turnbrief.cli.sys.prefix", str(tmp_path / "project" / ".venv"))
    monkeypatch.setattr("turnbrief.cli.shutil.which", lambda name: "/usr/bin/uv")
    monkeypatch.setattr(
        "turnbrief.cli.subprocess.run",
        lambda *args, **kwargs: subprocess.CompletedProcess(
            args[0], 0, stdout=str(tmp_path / "tools"), stderr=""
        ),
    )

    with pytest.raises(ValueError, match="installed uv tool"):
        command_update(argparse.Namespace())
