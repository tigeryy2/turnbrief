from pathlib import Path

from turnbrief.config import (
    DEFAULT_REPORT_PROMPT,
    Paths,
    Profile,
    UserConfig,
    load_config,
    save_config,
)


def test_default_prompt_is_human_visual_and_plan_oriented() -> None:
    assert "human" in DEFAULT_REPORT_PROMPT
    assert "latest turn" in DEFAULT_REPORT_PROMPT
    assert "diagram" in DEFAULT_REPORT_PROMPT
    assert "Plan Progress" in DEFAULT_REPORT_PROMPT
    assert "what remains" in DEFAULT_REPORT_PROMPT
    assert "deviations" in DEFAULT_REPORT_PROMPT
    assert "single review turn" in DEFAULT_REPORT_PROMPT
    assert "files or tests read" in DEFAULT_REPORT_PROMPT
    assert "executed" in DEFAULT_REPORT_PROMPT
    assert "metadata strip" in DEFAULT_REPORT_PROMPT
    assert "attribution captions" in DEFAULT_REPORT_PROMPT
    assert "remediation was not part" in DEFAULT_REPORT_PROMPT
    assert "single review turn" in DEFAULT_REPORT_PROMPT
    assert "Cards are reserved" in DEFAULT_REPORT_PROMPT
    assert "repository name" in DEFAULT_REPORT_PROMPT
    assert "Report basis and limitations" not in DEFAULT_REPORT_PROMPT
    assert "best-effort briefing, not an audit trail" not in DEFAULT_REPORT_PROMPT


def test_load_config_migrates_bundled_prompt_text_to_builtin_selection(tmp_path: Path) -> None:
    paths = Paths(data_dir=tmp_path / "data", config_dir=tmp_path / "config")
    save_config(
        paths,
        UserConfig(
            profiles={
                "default": Profile(prompt=DEFAULT_REPORT_PROMPT),
                "custom": Profile(prompt="Keep my custom report instructions."),
            }
        ),
    )

    loaded = load_config(paths)
    persisted = UserConfig.model_validate_json(paths.config_file.read_text())

    assert loaded.profiles["default"].prompt is None
    assert loaded.profiles["default"].report_prompt == DEFAULT_REPORT_PROMPT
    assert persisted.profiles["default"].prompt is None
    assert loaded.profiles["custom"].prompt == "Keep my custom report instructions."
    assert loaded.profiles["custom"].report_prompt == "Keep my custom report instructions."
