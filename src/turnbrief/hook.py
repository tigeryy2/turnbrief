from __future__ import annotations

import fcntl
import json
import os
import subprocess
import sys
from contextlib import suppress
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from turnbrief.adapters import normalize_hook
from turnbrief.config import Paths
from turnbrief.project import canonical_project
from turnbrief.redaction import redact_payload, redact_text
from turnbrief.store import Store

MAX_HOOK_BYTES = 5_000_000
MAX_ERROR_JOURNAL_BYTES = 100_000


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
    store.record_event(int(project["id"]), event, counts)
    _wake_dispatcher()
    return True


def _error_journal(paths: Paths) -> str:
    return str(paths.data_dir / "hook-errors.jsonl")


def record_hook_error(source: str, error: Exception, paths: Paths | None = None) -> None:
    runtime_paths = paths or Paths()
    runtime_paths.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = _error_journal(runtime_paths)
    record = (
        json.dumps(
            {
                "source": source,
                "error": redact_text(f"{type(error).__name__}: {error}")[:2_000],
                "recorded_at": datetime.now(UTC).isoformat(),
            }
        ).encode()
        + b"\n"
    )
    descriptor = os.open(path, os.O_CREAT | os.O_RDWR | os.O_APPEND, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        size = os.fstat(descriptor).st_size
        if size > MAX_ERROR_JOURNAL_BYTES:
            os.lseek(descriptor, max(0, size - (MAX_ERROR_JOURNAL_BYTES // 2)), os.SEEK_SET)
            tail = os.read(descriptor, MAX_ERROR_JOURNAL_BYTES // 2)
            tail = tail[tail.find(b"\n") + 1 :] if b"\n" in tail else b""
            os.ftruncate(descriptor, 0)
            os.lseek(descriptor, 0, os.SEEK_SET)
            os.write(descriptor, tail)
        os.write(descriptor, record)
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)


def recent_hook_errors(paths: Paths, limit: int = 10) -> list[dict[str, str]]:
    path = paths.data_dir / "hook-errors.jsonl"
    try:
        lines = path.read_text().splitlines()[-limit:]
    except OSError:
        return []
    errors = []
    for line in lines:
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            errors.append({str(key): str(item) for key, item in value.items()})
    return errors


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
    except Exception as exc:
        with suppress(Exception):
            record_hook_error(source, exc)
        return 0
    return 0
