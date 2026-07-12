from __future__ import annotations

import json
import os
from pathlib import Path

from platformdirs import user_config_path, user_data_path
from pydantic import BaseModel, ConfigDict, Field, ValidationError

LEGACY_DEFAULT_REPORT_PROMPT = """Create a concise, self-contained HTML briefing for a human following this coding-agent session.
Lead with a BLUF/TL;DR, then cover task intent, session-so-far state, latest-turn work and rationale,
captured evidence, validation, risks or uncertainty, blockers, and likely next actions. Prefer a useful
diagram, timeline, table, or focused code excerpt when it makes the work easier to understand. Clearly
distinguish agent claims from captured evidence and live observations. State that Turnbrief is a
best-effort briefing, not an audit trail. Return only a complete HTML document."""

PREVIOUS_DEFAULT_REPORT_PROMPT = """Create a concise, self-contained HTML briefing whose purpose is to help a human quickly and accurately understand what the coding agent has done so far in this session, with special emphasis on the latest turn. Condense the work into a clear explanation for the human; do not produce a transcript or a code dump.

Start with a BLUF/TL;DR. Lean heavily on visual communication: diagrams, flowcharts, timelines, progress trackers, comparison tables, checklists, and structured to-do lists. Prefer visuals and compact, clearly labeled sections over long prose. Use focused code excerpts only when they materially improve understanding.

If an original plan appears in the captured context, include a prominent Plan Progress section. Summarize the plan, map completed work to it, show what remains, and call out deviations, reordered steps, or scope changes together with their reason and effect. If no original plan was captured, do not invent one; say that no original plan was available.

Explain the session so far, then focus on what changed in the latest turn and why. Include captured evidence and validation, concrete risks or uncertainty, blockers, and the most likely next actions. Clearly distinguish agent claims from captured evidence and live observations. State that Turnbrief is a best-effort briefing, not an audit trail. Return only a complete static HTML document."""

V013_DEFAULT_REPORT_PROMPT = """Create a concise, self-contained HTML briefing that helps a human quickly and accurately understand the coding-agent session, especially the latest turn. Synthesize the work; do not reproduce a transcript, dump code, or merely restyle the agent's final response.

First determine the session shape from the captured history. If it is a single-turn session, say so and do not imply a longer workflow. Make the latest turn the visual and narrative center of the page; use earlier turns only to explain intent, progress, decisions, or change over time.

Lead with a plain-language BLUF/TL;DR and outcome. Then show: session or plan progress; what the latest turn actually did and why; the most important results; validation and evidence; risks, blockers, and uncertainty; and a prioritized next-action checklist. Use short labels that answer human questions such as "Where are we?", "What just changed?", and "What still needs attention?"

Lean heavily on meaningful visual communication: a compact timeline for sequence, a progress tracker for plan state, a flow diagram for causality, a comparison table for alternatives, and checklists for completed or remaining work. Choose only visuals that encode real information. Avoid decorative dashboards, arbitrary metric cards, giant tables, repeated summaries, and cards within cards. Put the most consequential item first and move supporting detail into compact sections or disclosure blocks.

If an original plan appears in the captured context, include a prominent Plan Progress section. Summarize the plan, map completed work to it, show what remains, and call out deviations, reordered steps, or scope changes with their reason and effect. If no plan was captured, do not invent one; state that clearly and use a simple session-status summary instead.

Be exact about validation. Distinguish files or tests the source agent read or inspected from checks it actually executed and passed. Never use "tested", "verified", or "validated" when the evidence only shows static inspection. Clearly separate agent claims, captured evidence, live observations, and Turnbrief inference. State that Turnbrief is a best-effort briefing, not an audit trail. Return only a complete static HTML document."""

V014_DEFAULT_REPORT_PROMPT = """Create a concise, self-contained HTML briefing that helps a human understand the coding-agent session, especially the latest turn. Synthesize the work; do not reproduce a transcript, dump code, or merely restyle the agent's final response.

First determine the session shape. If it is a single-turn session, say so only when that fact helps; do not add a header metadata line such as "current session", "review only", branch state, or repository lifecycle. Make the latest turn the narrative center and use earlier turns only to explain intent, decisions, progress, or change.

Lead with a plain-language bottom line and outcome. Then cover what the latest turn actually did and why, the most important results, plan progress when a plan exists, validation, concrete uncertainty or blockers, and prioritized next actions. Put consequential information first.

Use meaningful visual communication when it improves understanding: a compact timeline for sequence, a plan tracker for progress, a flow for causality, a comparison for alternatives, or a checklist for completed and remaining work. Do not use metric cards, finding counters, decorative dashboards, repeated summaries, giant tables, or cards within cards.

If an original plan appears, include Plan Progress: summarize it, map completed work to it, show what remains, and call out deviations or scope changes with their reason and effect. If no plan was captured, do not invent one and do not spend a full section explaining its absence unless that materially affects the reader.

Be exact about validation. Distinguish files or tests read or inspected from checks actually executed and passed. Never use "tested", "verified", or "validated" for static inspection. If the task was review-only, say the review completed; do not say no fixes were captured when remediation was not part of the task.

Avoid grey attribution captions and incidental evidence commentary in the reading flow. Clearly distinguish claims, evidence, observations, and inference through precise wording. Consolidate necessary provenance, repository-state caveats, and limitations into one small disclosure near the bottom. State once that Turnbrief is a best-effort briefing, not an audit trail. Return only a complete static HTML document."""

DEFAULT_REPORT_PROMPT = """Create a concise, self-contained HTML briefing that helps a human understand the coding-agent session, especially the latest turn. Synthesize the work; do not reproduce a transcript, dump code, or merely restyle the agent's final response.

Make the latest turn the narrative center and use earlier turns only to explain intent, decisions, progress, or change. Do not add a metadata strip for session shape, branch, commit baseline, or working-tree state unless one of those facts materially changes the conclusion.

Lead with a plain-language bottom line. Then cover what the latest turn actually did and why, the most important results, plan progress when a real plan exists, validation, concrete uncertainty or blockers, and prioritized next actions. Put consequential information first.

Let typography, spacing, alignment, and quiet dividers create the hierarchy. Cards are reserved for genuine diagram nodes or side-by-side comparisons; keep findings, evidence, validation, lists, and explanatory prose flat. Never nest cards.

Use a diagram only when it explains a real multi-step relationship. Do not create Session Progress, a timeline, or ornamental progress dots for a single review turn with no implementation plan. Do not use metric cards, finding counters, decorative dashboards, repeated summaries, or giant tables.

If an original plan appears, include Plan Progress: summarize it, map completed work to it, show what remains, and explain deviations. If no plan was captured, do not invent one and do not create a section to explain its absence unless that affects the reader.

Be exact about validation. Distinguish files or tests read from checks actually executed and passed. Never use "tested", "verified", or "validated" for static inspection. If the task was review-only, say the review completed; do not say no fixes were captured when remediation was not part of the task.

Avoid grey attribution captions and incidental evidence commentary in the reading flow. Consolidate necessary provenance, repository-state caveats, and limitations into one small disclosure near the bottom. State once that Turnbrief is a best-effort briefing, not an audit trail. Return only a complete static HTML document."""

LEGACY_DEFAULT_REPORT_PROMPTS = (
    LEGACY_DEFAULT_REPORT_PROMPT,
    PREVIOUS_DEFAULT_REPORT_PROMPT,
    V013_DEFAULT_REPORT_PROMPT,
    V014_DEFAULT_REPORT_PROMPT,
)


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reviewer: str = "claude"
    model: str = "opus"
    prompt: str = DEFAULT_REPORT_PROMPT
    timeout_seconds: int = Field(default=1800, ge=30, le=7200)
    retry_count: int = Field(default=2, ge=0, le=5)
    max_patch_bytes: int = Field(default=200_000, ge=10_000, le=2_000_000)
    max_context_bytes: int = Field(default=500_000, ge=20_000, le=4_000_000)
    open_debounce_seconds: float = Field(default=5.0, ge=0, le=60)


class UserConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    default_profile: str = "default"
    profiles: dict[str, Profile] = Field(default_factory=lambda: {"default": Profile()})

    def profile(self, name: str) -> Profile:
        try:
            return self.profiles[name]
        except KeyError as exc:
            raise ValueError(f"Unknown profile: {name}") from exc


class ProjectNotes(BaseModel):
    """The only repository-owned customization Turnbrief accepts."""

    model_config = ConfigDict(extra="forbid")

    profile: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_.-]{1,64}$")
    style_notes: str = Field(default="", max_length=20_000)
    examples: list[str] = Field(default_factory=list, max_length=5)
    max_patch_bytes: int | None = Field(default=None, ge=10_000, le=2_000_000)
    max_context_bytes: int | None = Field(default=None, ge=20_000, le=4_000_000)


class Paths:
    def __init__(self, data_dir: Path | None = None, config_dir: Path | None = None) -> None:
        env_data = os.environ.get("TURNBRIEF_DATA_DIR")
        env_config = os.environ.get("TURNBRIEF_CONFIG_DIR")
        self.data_dir = Path(
            data_dir or env_data or user_data_path("turnbrief", ensure_exists=False)
        )
        self.config_dir = Path(
            config_dir or env_config or user_config_path("turnbrief", ensure_exists=False)
        )
        self.database = self.data_dir / "turnbrief.sqlite3"
        self.reports = self.data_dir / "reports"
        self.config_file = self.config_dir / "config.json"

    def ensure(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.config_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.reports.mkdir(parents=True, exist_ok=True, mode=0o700)


def load_config(paths: Paths) -> UserConfig:
    if not paths.config_file.exists():
        return UserConfig()
    try:
        config = UserConfig.model_validate_json(paths.config_file.read_text())
    except (OSError, ValidationError) as exc:
        raise ValueError(f"Invalid Turnbrief config at {paths.config_file}: {exc}") from exc
    migrated = False
    for name, profile in config.profiles.items():
        if profile.prompt in LEGACY_DEFAULT_REPORT_PROMPTS:
            config.profiles[name] = profile.model_copy(update={"prompt": DEFAULT_REPORT_PROMPT})
            migrated = True
    if migrated:
        save_config(paths, config)
    return config


def save_config(paths: Paths, config: UserConfig) -> None:
    paths.ensure()
    temporary = paths.config_file.with_suffix(".tmp")
    temporary.write_text(config.model_dump_json(indent=2) + "\n")
    os.chmod(temporary, 0o600)
    temporary.replace(paths.config_file)


def load_project_notes(root: Path) -> ProjectNotes:
    path = root / ".turnbrief.json"
    if not path.exists():
        return ProjectNotes()
    try:
        if path.stat().st_size > 100_000:
            raise ValueError(f"Project config exceeds 100000 bytes: {path}")
        return ProjectNotes.model_validate(json.loads(path.read_text()))
    except (OSError, json.JSONDecodeError, ValidationError) as exc:
        raise ValueError(f"Invalid constrained project config at {path}: {exc}") from exc
