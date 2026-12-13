"""Dedicated offline unit tests for secret-redaction helpers and logging filters (Task 64, NFR-04)."""

from __future__ import annotations

import logging

import pytest

from talent_scout.utils.redaction import (
    REDACTED_PLACEHOLDER,
    SecretRedactingFilter,
    redact_exception,
    redact_secrets,
)


def test_longest_first_secret_replacement_prevents_partial_leakage() -> None:
    short_secret = "abc123"
    long_secret = "abc123_extended_secret_token"
    raw = f"Request used {long_secret} and fallback {short_secret}"

    cleaned = redact_secrets(raw, [short_secret, long_secret])

    assert long_secret not in cleaned
    assert short_secret not in cleaned
    assert "_extended_secret_token" not in cleaned
    assert cleaned == f"Request used {REDACTED_PLACEHOLDER} and fallback {REDACTED_PLACEHOLDER}"


@pytest.mark.parametrize(
    ("raw_text", "forbidden_substrings"),
    [
        (
            "x-goog-api-key: AIzaFakeGoogleKey987654",
            ["AIzaFakeGoogleKey987654"],
        ),
        (
            "x-api-key='partner-secret-token-4455'",
            ["partner-secret-token-4455"],
        ),
        (
            "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.payload.sig",
            ["eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.payload.sig"],
        ),
        (
            "ADZUNA_APP_ID=app_12345 ADZUNA_APP_KEY='key_998877' GEMINI_API_KEY=gem_secret_1",
            ["app_12345", "key_998877", "gem_secret_1"],
        ),
        (
            "https://api.adzuna.com/v1/api/jobs/in/search/1?app_id=id111&app_key=secret222&what=sql",
            ["id111", "secret222"],
        ),
    ],
)
def test_header_bearer_query_and_env_pattern_redaction(
    raw_text: str,
    forbidden_substrings: list[str],
) -> None:
    cleaned = redact_secrets(raw_text)
    for secret in forbidden_substrings:
        assert secret not in cleaned
    assert REDACTED_PLACEHOLDER in cleaned


def test_redact_secrets_and_exception_handle_non_string_inputs() -> None:
    cleaned_int = redact_secrets(12345)  # type: ignore[arg-type]
    assert cleaned_int == "12345"

    cleaned_dict = redact_secrets(
        {"api_key": "raw-inline-secret", "nested": "token-xyz"},  # type: ignore[arg-type]
        ["token-xyz"],
    )
    assert "token-xyz" not in cleaned_dict
    assert REDACTED_PLACEHOLDER in cleaned_dict

    exc_text = redact_exception(
        RuntimeError("Upstream failed Authorization: Bearer topsecret999"),
        ["topsecret999"],
    )
    assert exc_text.startswith("RuntimeError: ")
    assert "topsecret999" not in exc_text
    assert REDACTED_PLACEHOLDER in exc_text


def test_secret_redacting_filter_update_secrets_and_dict_args() -> None:
    log_filter = SecretRedactingFilter(["old_secret_111"])
    log_filter.update_secrets(["new_secret_222", "", None])

    # Dictionary-based logging args must scrub string values without altering non-strings.
    record_dict = logging.LogRecord(
        name="talent_scout.test",
        level=logging.WARNING,
        pathname=__file__,
        lineno=1,
        msg="Attempt %(attempt)d failed using %(token)s",
        args={"attempt": 2, "token": "new_secret_222"},
        exc_info=None,
    )
    assert log_filter.filter(record_dict) is True
    assert record_dict.args == {"attempt": 2, "token": REDACTED_PLACEHOLDER}
    assert "new_secret_222" not in record_dict.getMessage()

    # Non-string record.msg passes through cleanly while tuple args are still scrubbed.
    record_tuple = logging.LogRecord(
        name="talent_scout.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Error calling endpoint with %s (code=%d)",
        args=("new_secret_222", 503),
        exc_info=None,
    )
    assert log_filter.filter(record_tuple) is True
    assert record_tuple.args == (REDACTED_PLACEHOLDER, 503)
    assert "new_secret_222" not in record_tuple.getMessage()


def test_redaction_formatting_and_idempotency_cases() -> None:
    assert redact_secrets("token=abc123", ["abc123"]) == "token=[REDACTED]"
    assert redact_secrets("token=[REDACTED]") == "token=[REDACTED]"
    assert (
        redact_secrets("Authorization: Bearer mytoken999", ["mytoken999"])
        == "Authorization: [REDACTED]"
    )
    assert redact_secrets("Authorization: Bearer mytoken999") == "Authorization: [REDACTED]"
    assert redact_secrets("Authorization: [REDACTED]") == "Authorization: [REDACTED]"
    assert (
        redact_secrets("https://x?app_key=secret123&what=sql", ["secret123"])
        == "https://x?app_key=[REDACTED]&what=sql"
    )
    assert (
        redact_secrets("GEMINI_API_KEY='gem_secret_1'", ["gem_secret_1"])
        == "GEMINI_API_KEY='[REDACTED]'"
    )
    # Partial prefix match must still redact the remaining suffix.
    assert redact_secrets("token=abc123_extra", ["abc123"]) == "token=[REDACTED]"
