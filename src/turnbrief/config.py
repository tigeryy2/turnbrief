from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from platformdirs import user_config_path, user_data_path
from pydantic import BaseModel, ConfigDict, Field, ValidationError

DEFAULT_REPORT_PROMPT = """Create a concise, self-contained HTML briefing that helps a human understand the coding-agent session, especially the latest turn. Synthesize the work; do not reproduce a transcript, dump code, or merely restyle the agent's final response.

Make the latest turn the narrative center and use earlier turns only to explain intent, decisions, progress, or change. Immediately above the title, add one small quiet line in the form "Repository · <repository name>", using the exact repository_name from captured Git evidence. Do not add any other metadata strip for session shape, branch, commit baseline, or working-tree state unless one of those facts materially changes the conclusion.

Lead with a plain-language bottom line. Then cover what the latest turn actually did and why, the most important results, plan progress when a real plan exists, validation, concrete uncertainty or blockers, and prioritized next actions. Put consequential information first.

Let typography, spacing, alignment, and quiet dividers create the hierarchy. Cards are reserved for genuine diagram nodes or side-by-side comparisons; keep findings, evidence, validation, lists, and explanatory prose flat. Never nest cards.

Use a diagram only when it explains a real multi-step relationship. Do not create Session Progress, a timeline, or ornamental progress dots for a single review turn with no implementation plan. Do not use metric cards, finding counters, decorative dashboards, repeated summaries, or giant tables.

If an original plan appears, include Plan Progress: summarize it, map completed work to it, show what remains, and explain deviations. If no plan was captured, do not invent one and do not create a section to explain its absence unless that affects the reader.

Be exact about validation. Distinguish files or tests read from checks actually executed and passed. Never use "tested", "verified", or "validated" for static inspection. If the task was review-only, say the review completed; do not say no fixes were captured when remediation was not part of the task.

Avoid grey attribution captions and incidental evidence commentary in the reading flow. Do not add a standalone report-basis or limitations section, and do not add an audit-trail disclaimer. Return only a complete static HTML document."""

BUILTIN_PROMPT_FINGERPRINTS = {
    "fb1953a3e22b76224e09aa5669326c99bbc3924a98d34b483b5dbd14d813bd5f",
    "cfeb885d5b7e9a1a1dfc609e5d1de88aa640128a729887eeffa31ae6b8e83d42",
    "5f1a89638b19b91d512e726c460a73a0b66fc6d21fdadc483b375b3e81279269",
    "44ca642442e18f57f17b7abd5e80fdd510a280ed5e245832363e6908530b06d3",
    "92a50d2ede1985d44121c6027df730c2cd69ba7c696df89f2acae4105d094dd6",
    "0d2594c8632a1b10c9834c9fb9ee866303dd3744fd914d8c7a57f54113a6bcfc",
}


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reviewer: str = "claude"
    model: str = "opus"
    prompt: str | None = Field(default=None, min_length=1)
    timeout_seconds: int = Field(default=1800, ge=30, le=7200)
    retry_count: int = Field(default=2, ge=0, le=5)
    max_patch_bytes: int = Field(default=200_000, ge=10_000, le=2_000_000)
    max_context_bytes: int = Field(default=500_000, ge=20_000, le=4_000_000)
    open_debounce_seconds: float = Field(default=5.0, ge=0, le=60)

    @property
    def report_prompt(self) -> str:
        return self.prompt or DEFAULT_REPORT_PROMPT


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
        fingerprint = hashlib.sha256((profile.prompt or "").encode()).hexdigest()
        if profile.prompt and fingerprint in BUILTIN_PROMPT_FINGERPRINTS:
            config.profiles[name] = profile.model_copy(update={"prompt": None})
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
