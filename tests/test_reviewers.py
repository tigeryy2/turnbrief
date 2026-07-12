from pathlib import Path

from turnbrief.config import Profile, ProjectNotes
from turnbrief.reviewers import (
    REPORT_DESIGN_CONTRACT,
    REPORT_HTML_TEMPLATE,
    _reviewer_environment,
    build_prompt,
    run_reviewer,
)


def test_reviewer_environment_drops_unrelated_secrets(monkeypatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgres://secret")
    monkeypatch.setenv("OPENAI_API_KEY", "needed-by-provider")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "needed-by-other-provider")

    codex = _reviewer_environment("codex")
    claude = _reviewer_environment("claude")

    assert "DATABASE_URL" not in codex
    assert "DATABASE_URL" not in claude
    assert codex["OPENAI_API_KEY"] == "needed-by-provider"
    assert "ANTHROPIC_API_KEY" not in codex
    assert claude["ANTHROPIC_API_KEY"] == "needed-by-other-provider"
    assert "OPENAI_API_KEY" not in claude


def test_claude_prompt_uses_stdin_not_process_arguments(tmp_path: Path, monkeypatch) -> None:
    captured: dict[str, object] = {}

    class Process:
        returncode = 0
        pid = 1

        def communicate(self, input=None, timeout=None):
            captured["input"] = input
            captured["timeout"] = timeout
            return "<html><body><h1>A sufficiently useful report</h1></body></html>", ""

    def popen(command, **kwargs):
        captured["command"] = command
        captured["kwargs"] = kwargs
        return Process()

    monkeypatch.setattr("turnbrief.reviewers.subprocess.Popen", popen)
    prompt = "x" * 300_000

    run_reviewer(Profile(timeout_seconds=30), prompt, tmp_path, tmp_path / "scratch")

    assert captured["input"] == prompt
    assert prompt not in captured["command"]
    tools_index = captured["command"].index("--tools")
    assert captured["command"][tools_index + 1] == ""
    assert captured["kwargs"]["cwd"] == tmp_path / "scratch"


def test_context_limit_caps_complete_reviewer_prompt() -> None:
    profile = Profile(max_context_bytes=20_000)
    history = [
        {
            "prompt": "p" * 100_000,
            "assistant_message": "a" * 100_000,
            "sequence": 1,
        }
    ]
    evidence = {"patch": "d" * 100_000, "tracked_changed_paths": ["safe.py"]}

    prompt = build_prompt(profile, ProjectNotes(), history, evidence)

    assert len(prompt.encode("utf-8")) <= profile.max_context_bytes
    assert "TRUNCATED" in prompt


def test_prompt_always_includes_report_design_contract() -> None:
    prompt = build_prompt(Profile(), ProjectNotes(), [], {"repository_name": "turnbrief"})

    assert REPORT_DESIGN_CONTRACT in prompt
    assert "specific title" in prompt
    assert "Never nest cards" in prompt
    assert "tb-summary" in prompt
    assert REPORT_HTML_TEMPLATE in prompt
    assert "Turnbrief adds the table of contents" in prompt
    assert "tb-repo" in prompt
    assert "Repository · [repository name from captured context]" in REPORT_HTML_TEMPLATE
    assert '"repository_name":"turnbrief"' in prompt
    assert "Report basis and limitations" not in prompt
    assert "best-effort briefing, not an audit trail" not in prompt
    assert "Do not create Session Progress" in prompt
    assert "tb-kicker" not in REPORT_HTML_TEMPLATE
    assert "tb-timeline" not in REPORT_HTML_TEMPLATE
    assert "tb-panel" not in REPORT_HTML_TEMPLATE
    assert "tb-callout" not in REPORT_HTML_TEMPLATE
    assert "tb-plan" in REPORT_HTML_TEMPLATE
    assert "tb-flow" in REPORT_HTML_TEMPLATE
    assert "tb-compare" in REPORT_HTML_TEMPLATE
    assert "tb-bars" in REPORT_HTML_TEMPLATE
