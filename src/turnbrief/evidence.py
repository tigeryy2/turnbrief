from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

from turnbrief.redaction import is_sensitive_path, redact_payload


def _git(root: Path, *args: str, timeout: int = 10) -> tuple[int, str]:
    environment = os.environ.copy()
    environment.update(
        {
            "GIT_OPTIONAL_LOCKS": "0",
            "GIT_PAGER": "cat",
            "PAGER": "cat",
        }
    )
    try:
        result = subprocess.run(
            [
                "git",
                "-C",
                str(root),
                "-c",
                "core.fsmonitor=false",
                "-c",
                "core.untrackedCache=false",
                "-c",
                "core.hooksPath=/dev/null",
                *args,
            ],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            check=False,
            env=environment,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, f"[git unavailable: {exc}]"
    return result.returncode, result.stdout if result.returncode == 0 else result.stderr


def _lines(output: str) -> list[str]:
    safe = []
    for line in output.splitlines():
        porcelain = (
            len(line) > 3
            and line[2] == " "
            and all(character in " MADRCU?!" for character in line[:2])
        )
        candidate = line[3:] if porcelain else line
        if line and not is_sensitive_path(candidate):
            safe.append(line)
    return safe


def capture_git_evidence(root: Path, max_patch_bytes: int) -> tuple[dict[str, Any], dict[str, int]]:
    inside, _ = _git(root, "rev-parse", "--is-inside-work-tree")
    if inside:
        return {
            "git": False,
            "repository_name": root.name,
            "observation": "Project is not a Git worktree.",
        }, {}

    _, head = _git(root, "rev-parse", "HEAD")
    _, branch = _git(root, "branch", "--show-current")
    _, status = _git(root, "status", "--short", "--untracked-files=all")
    _, staged_names = _git(
        root, "diff", "--cached", "--name-only", "--no-ext-diff", "--no-textconv"
    )
    _, unstaged_names = _git(root, "diff", "--name-only", "--no-ext-diff", "--no-textconv")
    _, untracked = _git(root, "ls-files", "--others", "--exclude-standard")

    tracked_paths = sorted(set(_lines(staged_names) + _lines(unstaged_names)))
    staged_paths = _lines(staged_names)
    unstaged_paths = _lines(unstaged_names)

    staged = ""
    if staged_paths:
        _, staged = _git(
            root,
            "diff",
            "--cached",
            "--no-ext-diff",
            "--no-textconv",
            "--",
            *staged_paths,
            timeout=20,
        )
    unstaged = ""
    if unstaged_paths:
        _, unstaged = _git(
            root,
            "diff",
            "--no-ext-diff",
            "--no-textconv",
            "--",
            *unstaged_paths,
            timeout=20,
        )
    patch = f"## Staged\n{staged}\n## Unstaged\n{unstaged}"
    encoded = patch.encode("utf-8")
    truncated = len(encoded) > max_patch_bytes
    if truncated:
        patch = encoded[:max_patch_bytes].decode("utf-8", errors="ignore") + "\n[PATCH TRUNCATED]"

    evidence = {
        "git": True,
        "repository_name": root.name,
        "head": head.strip(),
        "branch": branch.strip() or "(detached)",
        "status": _lines(status),
        "tracked_changed_paths": tracked_paths,
        "untracked_filenames": _lines(untracked),
        "patch": patch,
        "patch_truncated": truncated,
        "capture_note": "Git state was captured asynchronously near Stop and may include later activity.",
    }
    return redact_payload(evidence)
