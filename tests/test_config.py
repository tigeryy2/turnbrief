from pathlib import Path

from turnbrief.config import (
    DEFAULT_REPORT_PROMPT,
    LEGACY_DEFAULT_REPORT_PROMPT,
    PREVIOUS_DEFAULT_REPORT_PROMPT,
    V013_DEFAULT_REPORT_PROMPT,
    V014_DEFAULT_REPORT_PROMPT,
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


def test_load_config_migrates_only_legacy_default_prompt(tmp_path: Path) -> None:
    paths = Paths(data_dir=tmp_path / "data", config_dir=tmp_path / "config")
    save_config(
        paths,
        UserConfig(
            profiles={
                "default": Profile(prompt=LEGACY_DEFAULT_REPORT_PROMPT),
                "previous": Profile(prompt=PREVIOUS_DEFAULT_REPORT_PROMPT),
                "v013": Profile(prompt=V013_DEFAULT_REPORT_PROMPT),
                "v014": Profile(prompt=V014_DEFAULT_REPORT_PROMPT),
                "custom": Profile(prompt="Keep my custom report instructions."),
            }
        ),
    )

    loaded = load_config(paths)
    persisted = UserConfig.model_validate_json(paths.config_file.read_text())

    assert loaded.profiles["default"].prompt == DEFAULT_REPORT_PROMPT
    assert persisted.profiles["default"].prompt == DEFAULT_REPORT_PROMPT
    assert loaded.profiles["previous"].prompt == DEFAULT_REPORT_PROMPT
    assert persisted.profiles["previous"].prompt == DEFAULT_REPORT_PROMPT
    assert loaded.profiles["v013"].prompt == DEFAULT_REPORT_PROMPT
    assert persisted.profiles["v013"].prompt == DEFAULT_REPORT_PROMPT
    assert loaded.profiles["v014"].prompt == DEFAULT_REPORT_PROMPT
    assert persisted.profiles["v014"].prompt == DEFAULT_REPORT_PROMPT
    assert loaded.profiles["custom"].prompt == "Keep my custom report instructions."
