from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from contextlib import contextmanager, suppress
from pathlib import Path

from turnbrief.config import Paths, Profile, load_config, load_project_notes
from turnbrief.evidence import capture_git_evidence
from turnbrief.html_report import diagnostic_report, sanitize_report
from turnbrief.jobs import JobLease
from turnbrief.publication import publish_report, report_directory
from turnbrief.redaction import redact_payload, redact_text
from turnbrief.reviewers import ReviewerError, build_prompt, run_reviewer
from turnbrief.store import Store

_report_directory = report_directory


def dispatch(paths: Paths | None = None, delay: float = 0) -> None:
    if delay:
        time.sleep(delay)
    runtime_paths = paths or Paths()
    store = Store(runtime_paths.database)
    store.initialize()
    for lease in store.claim_jobs(30):
        environment = os.environ.copy()
        environment["TURNBRIEF_WORKER"] = "1"
        try:
            subprocess.Popen(
                [sys.executable, "-m", "turnbrief", "_worker", str(lease.id), lease.token],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=environment,
                start_new_session=True,
                close_fds=True,
            )
        except OSError as exc:
            store.retry(lease, 0, redact_text(f"Could not start worker: {exc}"))


@contextmanager
def _lease_heartbeat(store: Store, lease: JobLease, timeout_seconds: int):
    stopped = threading.Event()

    def renew() -> None:
        while not stopped.wait(30):
            if not store.renew_lease(lease, timeout_seconds):
                return

    thread = threading.Thread(target=renew, name=f"turnbrief-lease-{lease.id}", daemon=True)
    thread.start()
    try:
        yield
    finally:
        stopped.set()
        thread.join()


def _failed_report(
    store: Store,
    paths: Paths,
    lease: JobLease,
    profile: Profile,
    title: str,
    error: str,
) -> None:
    publish_report(
        store,
        paths,
        lease,
        diagnostic_report(title, error),
        failed=True,
        error=error,
        open_debounce_seconds=profile.open_debounce_seconds,
    )


def run_job(job_id: int, paths: Paths | None = None, token: str | None = None) -> None:
    runtime_paths = paths or Paths()
    runtime_paths.ensure()
    store = Store(runtime_paths.database)
    store.initialize()
    config = load_config(runtime_paths)
    default_profile = next(iter(config.profiles.values()), Profile())
    longest_timeout = max(
        (item.timeout_seconds for item in config.profiles.values()),
        default=default_profile.timeout_seconds,
    )
    lease = store.leased_job(job_id, token) if token else store.claim_job(job_id, longest_timeout)
    if not lease:
        return
    if not store.renew_lease(lease, longest_timeout):
        return
    root = Path(lease.project_root)
    profile = default_profile
    with _lease_heartbeat(store, lease, longest_timeout):
        try:
            profile = config.profile(lease.profile)
            notes = load_project_notes(root)
            notes_data, _ = redact_payload(notes.model_dump())
            notes = type(notes).model_validate(notes_data)
            profile = config.profile(notes.profile or lease.profile)
            if notes.max_context_bytes:
                profile = profile.model_copy(
                    update={
                        "max_context_bytes": min(profile.max_context_bytes, notes.max_context_bytes)
                    }
                )
            patch_limit = min(
                profile.max_patch_bytes, notes.max_patch_bytes or profile.max_patch_bytes
            )
            evidence, _ = capture_git_evidence(root, patch_limit)
            history = store.history(lease.id)
            prompt = build_prompt(profile, notes, history, evidence)
            raw_html = run_reviewer(profile, prompt, root, runtime_paths.data_dir / "scratch")
            repository_name = evidence.get("repository_name")
            content = sanitize_report(
                redact_text(raw_html),
                repository_name=(
                    str(repository_name) if isinstance(repository_name, str) else None
                ),
            )
            publish_report(
                store,
                runtime_paths,
                lease,
                content,
                failed=False,
                open_debounce_seconds=profile.open_debounce_seconds,
            )
        except ReviewerError as exc:
            error = redact_text(str(exc))
            if exc.transient and lease.attempt <= profile.retry_count:
                delay = min(30, 2**lease.attempt)
                if store.retry(lease, delay, error):
                    with suppress(OSError):
                        subprocess.Popen(
                            [
                                sys.executable,
                                "-m",
                                "turnbrief",
                                "_dispatch",
                                "--delay",
                                str(delay),
                            ],
                            stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            start_new_session=True,
                            close_fds=True,
                        )
                return
            _failed_report(store, runtime_paths, lease, profile, "Reviewer failed", error)
        except Exception as exc:
            message = redact_text(f"{type(exc).__name__}: {exc}")
            _failed_report(store, runtime_paths, lease, profile, "Turnbrief failed safely", message)
