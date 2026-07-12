import subprocess
from pathlib import Path

from turnbrief.evidence import capture_git_evidence


def test_git_evidence_excludes_sensitive_files_and_untracked_contents(tmp_path: Path) -> None:
    subprocess.run(["git", "init", str(tmp_path)], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(tmp_path), "config", "user.email", "test@example.com"], check=True
    )
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.name", "Test"], check=True)
    (tmp_path / "safe.txt").write_text("before\n")
    (tmp_path / ".env").write_text("SECRET=tracked\n")
    subprocess.run(["git", "-C", str(tmp_path), "add", "safe.txt", ".env"], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(tmp_path),
            "-c",
            "core.hooksPath=/dev/null",
            "commit",
            "--no-gpg-sign",
            "-m",
            "initial",
        ],
        check=True,
    )
    (tmp_path / "safe.txt").write_text("after\n")
    (tmp_path / ".env").write_text("SECRET=changed\n")
    (tmp_path / "notes.txt").write_text("untracked secret body\n")

    evidence, _ = capture_git_evidence(tmp_path, 100_000)

    assert ".env" not in str(evidence)
    assert "SECRET=" not in str(evidence)
    assert "notes.txt" in evidence["untracked_filenames"]
    assert "untracked secret body" not in str(evidence)
    assert "safe.txt" in evidence["tracked_changed_paths"]
    assert evidence["repository_name"] == tmp_path.name


def test_non_git_evidence_still_names_the_project(tmp_path: Path) -> None:
    project = tmp_path / "plain-project"
    project.mkdir()

    evidence, _ = capture_git_evidence(project, 100_000)

    assert evidence == {
        "git": False,
        "repository_name": "plain-project",
        "observation": "Project is not a Git worktree.",
    }
