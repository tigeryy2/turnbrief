from __future__ import annotations

import subprocess
from pathlib import Path


def canonical_project(path: str | Path) -> tuple[Path, str]:
    candidate = Path(path).expanduser().resolve()
    if candidate.is_file():
        candidate = candidate.parent
    root = _git(candidate, "rev-parse", "--show-toplevel")
    if root:
        project_root = Path(root).resolve()
        common = _git(project_root, "rev-parse", "--git-common-dir")
        if common:
            common_path = Path(common)
            if not common_path.is_absolute():
                common_path = project_root / common_path
            return project_root, str(common_path.resolve())
    return candidate, str(candidate)


def _git(cwd: Path, *args: str) -> str | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(cwd), *args],
            check=False,
            capture_output=True,
            text=True,
            timeout=3,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode:
        return None
    return result.stdout.strip()
