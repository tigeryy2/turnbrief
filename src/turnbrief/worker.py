from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

from turnbrief.config import Paths, Profile, load_config, load_project_notes
from turnbrief.evidence import capture_git_evidence
from turnbrief.html_report import atomic_write, diagnostic_report, sanitize_report, write_index
from turnbrief.redaction import redact_payload, redact_text
from turnbrief.reviewers import ReviewerError, build_prompt, run_reviewer
from turnbrief.store import JobContext, Store


def _slug(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:16]


def _report_directory(paths: Paths, job: JobContext) -> Path:
    session_epoch = f"{job.source_session_id}:{job.epoch}"
    return paths.reports / _slug(str(job.project_id)) / _slug(session_epoch)


def dispatch(paths: Paths | None = None, delay: float = 0) -> None:
    if delay:
        time.sleep(delay)
    runtime_paths = paths or Paths()
    store = Store(runtime_paths.database)
    store.initialize()
    for job_id in store.pending_jobs():
        environment = os.environ.copy()
        environment["TURNBRIEF_WORKER"] = "1"
        subprocess.Popen(
            [sys.executable, "-m", "turnbrief", "_worker", str(job_id)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=environment,
            start_new_session=True,
            close_fds=True,
        )


def _schedule_open(
    path: Path, project_id: int, sequence: int, debounce: float, paths: Paths
) -> None:
    token = uuid.uuid4().hex
    candidate = paths.data_dir / "open" / f"project-{project_id}.json"
    candidate.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = candidate.with_suffix(".tmp")
    temporary.write_text(
        json.dumps({"token": token, "path": str(path), "sequence": sequence, "delay": debounce})
    )
    os.chmod(temporary, 0o600)
    temporary.replace(candidate)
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


def _publish_files(
    store: Store,
    paths: Paths,
    job: JobContext,
    content: str,
    failed: bool,
    error: str | None = None,
) -> tuple[Path, bool]:
    directory = _report_directory(paths, job)
    immutable = directory / f"turn-{job.sequence:05d}.html"
    atomic_write(immutable, content)
    is_latest = (
        store.fail(job.id, error or "Reviewer failed", str(immutable))
        if failed
        else store.publish(job.id, str(immutable))
    )
    entries = []
    for report in sorted(directory.glob("turn-*.html")):
        sequence = int(report.stem.split("-")[-1])
        entries.append((sequence, report.name, "generated"))
    write_index(directory, entries)
    if is_latest:
        latest = directory / "latest.html"
        atomic_write(latest, content)
        return latest, True
    return immutable, False


def run_job(job_id: int, paths: Paths | None = None) -> None:
    runtime_paths = paths or Paths()
    runtime_paths.ensure()
    store = Store(runtime_paths.database)
    store.initialize()
    existing = store.job_context(job_id)
    if not existing:
        return
    config = load_config(runtime_paths)
    profile = next(iter(config.profiles.values()), None)
    if profile is None:
        profile = Profile()
    longest_timeout = max(
        (item.timeout_seconds for item in config.profiles.values()),
        default=profile.timeout_seconds,
    )
    job = store.claim_job(job_id, longest_timeout)
    if not job:
        return
    root = Path(job.project_root)
    try:
        profile = config.profile(existing.profile)
        notes = load_project_notes(root)
        notes_data, _ = redact_payload(notes.model_dump())
        notes = type(notes).model_validate(notes_data)
        profile = config.profile(notes.profile or existing.profile)
        if notes.max_context_bytes:
            profile = profile.model_copy(
                update={
                    "max_context_bytes": min(profile.max_context_bytes, notes.max_context_bytes)
                }
            )
        patch_limit = min(profile.max_patch_bytes, notes.max_patch_bytes or profile.max_patch_bytes)
        evidence, _ = capture_git_evidence(root, patch_limit)
        history = store.history(job.id)
        prompt = build_prompt(profile, notes, history, evidence)
        raw_html = run_reviewer(profile, prompt, root, runtime_paths.data_dir / "scratch")
        content = sanitize_report(redact_text(raw_html))
        opened, is_latest = _publish_files(store, runtime_paths, job, content, failed=False)
        if is_latest:
            _schedule_open(
                opened, job.project_id, job.sequence, profile.open_debounce_seconds, runtime_paths
            )
    except ReviewerError as exc:
        error = redact_text(str(exc))
        attempts = store.attempt_count(job.id)
        if exc.transient and attempts <= profile.retry_count:
            delay = min(30, 2**attempts)
            store.retry(job.id, delay, error)
            subprocess.Popen(
                [sys.executable, "-m", "turnbrief", "_dispatch", "--delay", str(delay)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                close_fds=True,
            )
            return
        content = diagnostic_report("Reviewer failed", error)
        opened, is_latest = _publish_files(
            store, runtime_paths, job, content, failed=True, error=error
        )
        if is_latest:
            _schedule_open(
                opened, job.project_id, job.sequence, profile.open_debounce_seconds, runtime_paths
            )
    except Exception as exc:
        message = redact_text(f"{type(exc).__name__}: {exc}")
        content = diagnostic_report("Turnbrief failed safely", message)
        opened, is_latest = _publish_files(
            store, runtime_paths, job, content, failed=True, error=message
        )
        if is_latest:
            _schedule_open(
                opened, job.project_id, job.sequence, profile.open_debounce_seconds, runtime_paths
            )
