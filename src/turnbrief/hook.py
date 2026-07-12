from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import replace
from typing import Any

from turnbrief.adapters import normalize_hook
from turnbrief.config import Paths
from turnbrief.project import canonical_project
from turnbrief.redaction import redact_payload
from turnbrief.store import Store

MAX_HOOK_BYTES = 5_000_000


def _wake_dispatcher() -> None:
    environment = os.environ.copy()
    environment["TURNBRIEF_DISPATCHER"] = "1"
    subprocess.Popen(
        [sys.executable, "-m", "turnbrief", "_dispatch"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=environment,
        start_new_session=True,
        close_fds=True,
    )


def handle_hook(source: str, payload: dict[str, Any], paths: Paths | None = None) -> bool:
    if os.environ.get("TURNBRIEF_REVIEWER") == "1":
        return False
    raw_cwd = payload.get("cwd")
    if not isinstance(raw_cwd, str) or not raw_cwd:
        return False
    try:
        root, identity = canonical_project(raw_cwd)
    except OSError:
        return False
    runtime_paths = paths or Paths()
    store = Store(runtime_paths.database)
    store.initialize()
    project = store.find_project(identity)
    if not project:
        return False

    redacted, counts = redact_payload(payload)
    event = normalize_hook(source, redacted)
    event = replace(event, cwd=str(root), raw=redacted)
    result = store.record_event(int(project["id"]), event, counts)
    if result.job_id is not None:
        _wake_dispatcher()
    return True


def run_hook(source: str) -> int:
    try:
        content = sys.stdin.buffer.read(MAX_HOOK_BYTES + 1)
        if len(content) > MAX_HOOK_BYTES:
            return 0
        payload = json.loads(content or b"{}")
        if not isinstance(payload, dict):
            return 0
        event_name = payload.get("hook_event_name")
        handle_hook(source, payload)
        if event_name in {"Stop", "SubagentStop"}:
            print('{"continue":true}')
    except Exception:
        # Source-agent continuity is the invariant. Diagnostics remain available via doctor/status.
        return 0
    return 0
