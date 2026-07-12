# Turnbrief

**Keep up with your agents.** Turnbrief observes eligible Codex and Claude Code turns and creates
self-contained HTML briefings that explain what happened, why it happened, what evidence supports it,
and what remains uncertain.

Turnbrief is passive: its hooks persist a redacted lifecycle event, wake a detached worker, and return.
Reviewer failures never block or continue the source agent. Reports are best-effort briefings, not audit
records.

## Status

Early macOS v1. The storage format and CLI may change before 1.0.

## Install

Requires Python 3.12+, `uv`, and an authenticated Claude Code or Codex CLI.

```bash
uv tool install .
turnbrief init --reviewer claude --model opus
turnbrief install all
turnbrief enable /path/to/project
```

Codex requires reviewing and trusting the new user hook with `/hooks`, followed by a new session.
Turnbrief merges its handlers into the existing hook files and removes only its own handlers on
`turnbrief uninstall`.

## Commands

```text
turnbrief init [--reviewer claude|codex] [--model MODEL]
turnbrief install codex|claude|all
turnbrief uninstall codex|claude|all
turnbrief enable [PATH] [--profile NAME]
turnbrief disable [PATH]
turnbrief projects
turnbrief status [--json]
turnbrief open [latest|session|turn] [JOB]
turnbrief retry JOB
turnbrief export SESSION [--output FILE]
turnbrief delete turn|session|project IDENTIFIER [--yes]
turnbrief doctor
turnbrief paths
turnbrief update
```

`turnbrief update` refreshes the current `uv tool` installation from its original package source.
Local-path development installs are rebuilt even when the version is unchanged. Configuration,
reports, the event database, and hook definitions are not modified by the update command. A profile
still using an older built-in default prompt is migrated when configuration is next loaded; custom
prompts remain untouched.

## Briefing behavior

The default briefing is designed for human understanding rather than transcript reconstruction. It
identifies whether the capture is a single turn or a longer session, makes the latest turn dominant, and
compares progress against the original plan when one is present. It favors meaningful timelines, flows,
comparisons, and checklists over decorative metrics or giant tables. It also distinguishes static
inspection from tests or checks the source agent actually executed. Incidental repository metadata and
attribution do not interrupt the reading flow; necessary provenance is consolidated near the bottom.
Single review turns do not receive artificial progress diagrams. Ordinary findings, evidence, and lists
stay flat; cards are reserved for the bottom line or genuine diagram/comparison units.

The reviewer follows a bundled reference template and authors the report content plus any report-specific
diagram CSS. Turnbrief rebuilds that output into a canonical document shell, generates a responsive table
of contents from section headings, and supplies house styles for typography, timelines, tables, mobile
layouts, and printing. The template includes optional plan stages, process flow, before/after comparison,
and validation-bar patterns; unsupported visuals are omitted. Custom profile prompts remain supported.

## Data and safety

Turnbrief stores its SQLite ledger and reports in the macOS user application-data directory. Data is
retained until explicitly deleted. Likely credentials and sensitive paths are redacted before storage
or provider transmission. Git evidence includes tracked staged and unstaged patches up to a configured
cap, plus untracked filenames only. Ignored files are never read.

Generated pages are sanitized with `nh3`/Ammonia, receive a restrictive Content Security Policy, and
allow no scripts, forms, frames, active embeds, or external loads. Reviewers receive only Turnbrief's
redacted evidence and cannot inspect project files directly. Reviewer processes receive a recursion
guard. Claude runs in safe mode with no tools; Codex runs from an isolated scratch Git repository with
user config, hooks, rules, web search, shell tools, apps, and multi-agent features disabled.
Project-owned `.turnbrief.json` may provide fenced style notes/examples or
tighten evidence limits; it cannot replace safety instructions, choose commands, or expand access.

Linked Git worktrees share activation through their Git common directory. Separate clones do not.

## Development

```bash
uv sync --dev
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

## License

MIT
