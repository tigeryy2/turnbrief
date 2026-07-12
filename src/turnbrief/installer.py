from __future__ import annotations

import json
import os
import shlex
from pathlib import Path
from typing import Any

EVENTS = ("SessionStart", "UserPromptSubmit", "SubagentStop", "Stop")
MARKER = "turnbrief hook"


def default_hook_path(source: str) -> Path:
    if source == "codex":
        return Path.home() / ".codex" / "hooks.json"
    if source == "claude":
        return Path.home() / ".claude" / "settings.json"
    raise ValueError(f"Unsupported source: {source}")


def _read(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        value = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Cannot parse hook config {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"Hook config must be a JSON object: {path}")
    return value


def _write(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".turnbrief.tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n")
    os.chmod(temporary, 0o600)
    temporary.replace(path)


def _command(source: str, executable: str) -> str:
    return f"{shlex.quote(executable)} hook {source}"


def install_hooks(source: str, path: Path, executable: str) -> None:
    config = _read(path)
    hooks = config.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise ValueError(f"'hooks' must be an object in {path}")
    command = _command(source, executable)
    for event in EVENTS:
        groups = hooks.setdefault(event, [])
        if not isinstance(groups, list):
            raise ValueError(f"hooks.{event} must be an array in {path}")
        existing_handlers = [
            handler
            for group in groups
            if isinstance(group, dict)
            for handler in group.get("hooks", [])
            if isinstance(handler, dict) and MARKER in str(handler.get("command", ""))
        ]
        already_present = bool(existing_handlers)
        if already_present:
            for handler in existing_handlers:
                handler["command"] = command
                handler["timeout"] = 10
            continue
        group: dict[str, Any] = {"hooks": [{"type": "command", "command": command, "timeout": 10}]}
        if event == "SessionStart":
            group["matcher"] = "startup|resume|clear|compact" if source == "codex" else "*"
        groups.append(group)
    _write(path, config)


def uninstall_hooks(source: str, path: Path) -> None:
    del source  # Marker-based removal is stable across executable relocations.
    config = _read(path)
    hooks = config.get("hooks")
    if not isinstance(hooks, dict):
        return
    for event in EVENTS:
        groups = hooks.get(event)
        if not isinstance(groups, list):
            continue
        kept_groups: list[Any] = []
        for group in groups:
            if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
                kept_groups.append(group)
                continue
            kept_handlers = [
                handler
                for handler in group["hooks"]
                if not (isinstance(handler, dict) and MARKER in str(handler.get("command", "")))
            ]
            if kept_handlers:
                kept_group = dict(group)
                kept_group["hooks"] = kept_handlers
                kept_groups.append(kept_group)
        if kept_groups:
            hooks[event] = kept_groups
        else:
            hooks.pop(event, None)
    _write(path, config)
