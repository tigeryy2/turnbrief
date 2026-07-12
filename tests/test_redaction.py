from turnbrief.redaction import redact_payload


def test_redacts_secret_values_and_sensitive_paths() -> None:
    payload = {
        "prompt": "Use sk-proj-abcdefghijklmnopqrstuvwxyz123456",
        "api_key": "top-secret-value",
        "path": "/work/.env",
        "nested": {"authorization": "Bearer abcdefghijklmnopqrstuvwxyz"},
    }

    result, counts = redact_payload(payload)

    assert "sk-proj" not in str(result)
    assert "top-secret" not in str(result)
    assert result["api_key"] == "[REDACTED:CREDENTIAL]"
    assert result["path"] == "[REDACTED:SENSITIVE_PATH]"
    assert counts["credential"] >= 2
    assert counts["sensitive_path"] == 1


def test_redacts_common_tokens_and_assignments_in_free_text() -> None:
    value = """STRIPE=sk_live_abcdefghijklmnop
    GOOGLE=AIzaabcdefghijklmnopqrstuvwxyz1234567890
    SLACK=xoxb-1234567890-abcdefghijkl
    JWT=eyJabcdefghijk.eyJabcdefghijk.abcdefghijklmnop
    password = \"correct-horse-battery-staple\"
    postgres://user:database-password@example.test/db"""

    redacted, counts = redact_payload({"patch": value})

    assert "sk_live_" not in redacted["patch"]
    assert "AIza" not in redacted["patch"]
    assert "xoxb-" not in redacted["patch"]
    assert "eyJabcdefghijk" not in redacted["patch"]
    assert "correct-horse" not in redacted["patch"]
    assert "database-password" not in redacted["patch"]
    assert counts["credential"] == 6


def test_redacts_sensitive_paths_and_quoted_secrets_in_every_string() -> None:
    payload = {
        "prompt": (
            "Read /Users/alice/.ssh/id_rsa and .env.production, then set "
            'password="correct horse battery staple".'
        ),
        "examples": ["Inspect /work/.aws/credentials before continuing."],
    }

    result, counts = redact_payload(payload)

    rendered = str(result)
    assert ".ssh" not in rendered
    assert ".env.production" not in rendered
    assert ".aws" not in rendered
    assert "correct horse" not in rendered
    assert counts["sensitive_path"] == 3
    assert counts["credential"] == 1
