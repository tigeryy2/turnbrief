from turnbrief.adapters import normalize_hook


def test_codex_stop_uses_turn_id_and_last_message() -> None:
    event = normalize_hook(
        "codex",
        {
            "hook_event_name": "Stop",
            "session_id": "session-1",
            "turn_id": "turn-7",
            "cwd": "/repo",
            "permission_mode": "default",
            "last_assistant_message": "Done.",
        },
    )

    assert event.event == "Stop"
    assert event.source_turn_id == "turn-7"
    assert event.turn_match == "exact"
    assert event.assistant_message == "Done."


def test_claude_missing_prompt_id_gets_stable_fallback() -> None:
    payload = {
        "hook_event_name": "UserPromptSubmit",
        "session_id": "session-1",
        "cwd": "/repo",
        "prompt": "Fix it",
    }

    first = normalize_hook("claude", payload)
    second = normalize_hook("claude", payload)

    assert first.source_turn_id == second.source_turn_id
    assert first.source_turn_id.startswith("generated-")
    assert first.turn_match == "exact"


def test_missing_stop_id_explicitly_matches_latest_open_turn() -> None:
    event = normalize_hook(
        "claude",
        {
            "hook_event_name": "Stop",
            "session_id": "session-1",
            "cwd": "/repo",
            "last_assistant_message": "Done.",
        },
    )

    assert event.turn_match == "latest_open"


def test_native_id_named_fallback_is_still_exact() -> None:
    event = normalize_hook(
        "codex",
        {
            "hook_event_name": "Stop",
            "session_id": "session-1",
            "turn_id": "fallback-native-id",
            "cwd": "/repo",
        },
    )

    assert event.turn_match == "exact"
