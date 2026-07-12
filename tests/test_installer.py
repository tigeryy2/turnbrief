import json
from pathlib import Path

from turnbrief.installer import install_hooks, is_turnbrief_handler, uninstall_hooks


def test_codex_install_preserves_unrelated_hooks(tmp_path: Path) -> None:
    config = tmp_path / "hooks.json"
    config.write_text(
        json.dumps(
            {
                "hooks": {
                    "Stop": [
                        {"hooks": [{"type": "command", "command": "/usr/local/bin/plannotator"}]}
                    ]
                }
            }
        )
    )

    install_hooks("codex", config, "/usr/local/bin/turnbrief")
    installed = json.loads(config.read_text())
    commands = [hook["command"] for group in installed["hooks"]["Stop"] for hook in group["hooks"]]
    assert "/usr/local/bin/plannotator" in commands
    assert any("turnbrief hook codex" in command for command in commands)

    uninstall_hooks("codex", config)
    removed = json.loads(config.read_text())
    assert removed["hooks"]["Stop"][0]["hooks"][0]["command"] == "/usr/local/bin/plannotator"


def test_reinstall_refreshes_turnbrief_executable_path(tmp_path: Path) -> None:
    config = tmp_path / "settings.json"
    install_hooks("claude", config, "/old/turnbrief")
    install_hooks("claude", config, "/new/turnbrief")

    installed = json.loads(config.read_text())
    commands = [
        handler["command"]
        for groups in installed["hooks"].values()
        for group in groups
        for handler in group["hooks"]
    ]
    assert all(command.startswith("/new/turnbrief") for command in commands)


def test_quoted_executable_path_remains_owned_across_reinstall_and_uninstall(
    tmp_path: Path,
) -> None:
    config = tmp_path / "settings.json"
    executable = "/Applications/Turnbrief Tools/turnbrief"

    install_hooks("claude", config, executable)
    install_hooks("claude", config, executable)
    installed = json.loads(config.read_text())
    handlers = [
        handler
        for groups in installed["hooks"].values()
        for group in groups
        for handler in group["hooks"]
    ]

    assert len(handlers) == 4
    assert all(is_turnbrief_handler(handler) for handler in handlers)

    uninstall_hooks("claude", config)
    removed = json.loads(config.read_text())
    assert removed.get("hooks") == {}


def test_reinstall_collapses_duplicate_legacy_handlers(tmp_path: Path) -> None:
    config = tmp_path / "settings.json"
    legacy = "'/Applications/Turnbrief Tools/turnbrief' hook claude"
    config.write_text(
        json.dumps(
            {
                "hooks": {
                    event: [
                        {"hooks": [{"type": "command", "command": legacy}]},
                        {"hooks": [{"type": "command", "command": legacy}]},
                    ]
                    for event in ("SessionStart", "UserPromptSubmit", "SubagentStop", "Stop")
                }
            }
        )
    )

    install_hooks("claude", config, "/Applications/Turnbrief Tools/turnbrief")

    installed = json.loads(config.read_text())
    handlers = [
        handler
        for groups in installed["hooks"].values()
        for group in groups
        for handler in group["hooks"]
        if is_turnbrief_handler(handler)
    ]
    assert len(handlers) == 4
