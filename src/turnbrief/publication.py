from __future__ import annotations

import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path

from turnbrief.config import Paths
from turnbrief.html_report import atomic_write, write_index
from turnbrief.jobs import JobContext, JobLease
from turnbrief.store import Store


@dataclass(frozen=True)
class PublicationResult:
    path: Path | None
    accepted: bool
    is_latest: bool = False


def _slug(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:16]


def report_directory(paths: Paths, job: JobContext) -> Path:
    session_epoch = f"{job.source_session_id}:{job.epoch}"
    return paths.reports / _slug(str(job.project_id)) / _slug(session_epoch)


def _project_directory(paths: Paths, project_id: int) -> Path:
    return paths.reports / _slug(str(project_id))


@contextmanager
def _project_lock(paths: Paths, project_id: int):
    directory = paths.data_dir / "locks"
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock_path = directory / f"project-{project_id}.lock"
    descriptor = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)


def _rebuild_directory(directory: Path, reports: list[dict]) -> Path | None:
    if not reports:
        shutil.rmtree(directory, ignore_errors=True)
        return None
    entries = [
        (int(report["sequence"]), Path(report["report_path"]).name, str(report["status"]))
        for report in reports
    ]
    write_index(directory, entries)
    newest = max(reports, key=lambda report: int(report["publication_sequence"]))
    latest = directory / "latest.html"
    atomic_write(latest, Path(newest["report_path"]).read_text())
    return latest


def _schedule_open_locked(
    path: Path,
    project_id: int,
    publication_sequence: int,
    debounce: float,
    paths: Paths,
) -> None:
    candidate = paths.data_dir / "open" / f"project-{project_id}.json"
    candidate.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if candidate.exists():
        try:
            current = json.loads(candidate.read_text())
            if int(current.get("sequence", 0)) > publication_sequence:
                return
        except (OSError, ValueError, json.JSONDecodeError):
            pass
    token = uuid.uuid4().hex
    atomic_write(
        candidate,
        json.dumps(
            {
                "token": token,
                "path": str(path),
                "sequence": publication_sequence,
                "delay": debounce,
            }
        ),
    )
    with suppress(OSError):
        subprocess.Popen(
            [sys.executable, "-m", "turnbrief", "_open_candidate", str(candidate), token],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
        )


def open_candidate(candidate: Path, token: str) -> None:
    try:
        initial = json.loads(candidate.read_text())
        time.sleep(float(initial.get("delay", 5)))
        current = json.loads(candidate.read_text())
        if current.get("token") != token:
            return
        subprocess.run(["open", current["path"]], check=False, timeout=10)
    except (OSError, ValueError, json.JSONDecodeError, subprocess.TimeoutExpired):
        return


def publish_report(
    store: Store,
    paths: Paths,
    lease: JobLease,
    content: str,
    *,
    failed: bool,
    error: str | None = None,
    open_debounce_seconds: float,
) -> PublicationResult:
    directory = report_directory(paths, lease)
    suffix = "" if lease.attempt == 1 else f"-attempt-{lease.attempt}"
    immutable = directory / f"turn-{lease.sequence:05d}{suffix}.html"
    with _project_lock(paths, lease.project_id):
        if store.leased_job(lease.id, lease.token) is None:
            return PublicationResult(path=None, accepted=False)
        atomic_write(immutable, content)
        completion = (
            store.fail(lease, error or "Reviewer failed", str(immutable))
            if failed
            else store.publish(lease, str(immutable))
        )
        if not completion.accepted:
            immutable.unlink(missing_ok=True)
            return PublicationResult(path=None, accepted=False)
        latest = _rebuild_directory(directory, store.session_reports(lease.session_id))
        if completion.is_latest and latest is not None:
            _schedule_open_locked(
                latest,
                lease.project_id,
                lease.publication_sequence,
                open_debounce_seconds,
                paths,
            )
        return PublicationResult(
            path=latest if completion.is_latest else immutable,
            accepted=True,
            is_latest=completion.is_latest,
        )


def delete_reports(
    store: Store,
    paths: Paths,
    kind: str,
    identifier: str,
    project_id: int | None = None,
) -> int:
    project_ids = store.target_project_ids(kind, identifier, project_id)
    with ExitStack() as locks:
        for affected_project_id in sorted(project_ids):
            locks.enter_context(_project_lock(paths, affected_project_id))
        result = store.delete_target(kind, identifier, project_id)
        affected_directories = {Path(path).parent for path in result.report_paths}
        for report_path in result.report_paths:
            Path(report_path).unlink(missing_ok=True)
        for affected_project_id in result.project_ids:
            candidate = paths.data_dir / "open" / f"project-{affected_project_id}.json"
            candidate.unlink(missing_ok=True)
            if kind == "project":
                shutil.rmtree(_project_directory(paths, affected_project_id), ignore_errors=True)
                continue
            reports = store.project_reports(affected_project_id)
            project_directory = _project_directory(paths, affected_project_id)
            for directory in (
                item for item in affected_directories if item.parent == project_directory
            ):
                remaining = [
                    report for report in reports if Path(report["report_path"]).parent == directory
                ]
                _rebuild_directory(directory, remaining)
        return len(result.report_paths)
