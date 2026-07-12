from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class HookEvent:
    source: str
    event: str
    source_session_id: str
    source_turn_id: str
    cwd: str
    permission_mode: str
    prompt: str | None = None
    assistant_message: str | None = None
    agent_id: str | None = None
    agent_type: str | None = None
    source_name: str | None = None
    model: str | None = None
    timestamp: str | None = None
    raw: dict[str, Any] | None = None


SUPPORTED_EVENTS = {"SessionStart", "UserPromptSubmit", "SubagentStop", "Stop"}


def _fallback_turn_id(source: str, payload: dict[str, Any]) -> str:
    stable = {
        "source": source,
        "session": payload.get("session_id"),
        "event": payload.get("hook_event_name"),
        "prompt": payload.get("prompt"),
        "cwd": payload.get("cwd"),
        "timestamp": payload.get("timestamp"),
    }
    digest = hashlib.sha256(json.dumps(stable, sort_keys=True).encode()).hexdigest()[:20]
    return f"fallback-{digest}"


def normalize_hook(source: str, payload: dict[str, Any]) -> HookEvent:
    if source not in {"codex", "claude"}:
        raise ValueError(f"Unsupported source: {source}")
    event = str(payload.get("hook_event_name") or "")
    if event not in SUPPORTED_EVENTS:
        raise ValueError(f"Unsupported hook event: {event or '(missing)'}")
    session_id = str(payload.get("session_id") or "")
    cwd = str(payload.get("cwd") or "")
    if not session_id or not cwd:
        raise ValueError("Hook payload requires session_id and cwd")

    turn_id = payload.get("turn_id") or payload.get("prompt_id")
    if not turn_id:
        turn_id = _fallback_turn_id(source, payload)

    return HookEvent(
        source=source,
        event=event,
        source_session_id=session_id,
        source_turn_id=str(turn_id),
        cwd=cwd,
        permission_mode=str(payload.get("permission_mode") or "default"),
        prompt=payload.get("prompt"),
        assistant_message=payload.get("last_assistant_message"),
        agent_id=payload.get("agent_id"),
        agent_type=payload.get("agent_type") or payload.get("subagent_type"),
        source_name=payload.get("source"),
        model=payload.get("model"),
        timestamp=payload.get("timestamp"),
        raw=payload,
    )
