"""Reusable secret-redaction helpers for logs, exceptions, and diagnostics (NFR-04)."""

from __future__ import annotations

import logging
import re
from typing import Iterable

REDACTED_PLACEHOLDER = "[REDACTED]"

_REDACTED_TOKEN_BOUNDARY = r"\[REDACTED\](?:[&\s'\",;}\]]|$)"

_SENSITIVE_QUERY_RE = re.compile(
    r"(\b(?:app_id|app_key|api_key|key|token|secret|password)\s*=\s*)"
    + rf"(?!{_REDACTED_TOKEN_BOUNDARY})"
    + r"(?:\[REDACTED\]|[^&\s'\"}\]])+",
    flags=re.IGNORECASE,
)
_SENSITIVE_HEADER_RE = re.compile(
    r"(\b(?:x-goog-api-key|x-api-key|authorization)\s*[:=]\s*['\"]?)"
    + rf"(?!{_REDACTED_TOKEN_BOUNDARY})"
    + r"(?:Bearer\s+\[REDACTED\](?=[\s'\",;}\]]|$)|Bearer\s+(?:\[REDACTED\]|[^\s'\",;}\]])+|(?:\[REDACTED\]|[^\s'\",;}\]])+)",
    flags=re.IGNORECASE,
)
_SENSITIVE_BEARER_RE = re.compile(
    r"(\bBearer\s+)"
    + rf"(?!{_REDACTED_TOKEN_BOUNDARY})"
    + r"[A-Za-z0-9._\-+/=]+",
    flags=re.IGNORECASE,
)
_SENSITIVE_ENV_RE = re.compile(
    r"(\b(?:ADZUNA_APP_ID|ADZUNA_APP_KEY|GEMINI_API_KEY|APP_ACCESS_CODE)\s*[:=]\s*['\"]?)"
    + rf"(?!{_REDACTED_TOKEN_BOUNDARY})"
    + r"(?:\[REDACTED\]|[^\s'\",;}\]])+",
    flags=re.IGNORECASE,
)
_BARE_GOOGLE_KEY_RE = re.compile(r"\bAIza[0-9A-Za-z\-_]{16,}\b")


def redact_secrets(text: str, secrets: Iterable[str | None] = ()) -> str:
    """Scrub explicit secrets and common credential patterns from *text*."""
    if not isinstance(text, str):
        text = str(text)

    cleaned = text
    # Sort longest-first so a shorter substring secret does not partially mask a longer one.
    unique_secrets = sorted(
        {s for s in secrets if isinstance(s, str) and s},
        key=len,
        reverse=True,
    )
    for secret in unique_secrets:
        cleaned = cleaned.replace(secret, REDACTED_PLACEHOLDER)

    cleaned = _SENSITIVE_QUERY_RE.sub(rf"\1{REDACTED_PLACEHOLDER}", cleaned)
    cleaned = _SENSITIVE_HEADER_RE.sub(rf"\1{REDACTED_PLACEHOLDER}", cleaned)
    cleaned = _SENSITIVE_BEARER_RE.sub(rf"\1{REDACTED_PLACEHOLDER}", cleaned)
    cleaned = _SENSITIVE_ENV_RE.sub(rf"\1{REDACTED_PLACEHOLDER}", cleaned)
    cleaned = _BARE_GOOGLE_KEY_RE.sub(REDACTED_PLACEHOLDER, cleaned)
    return cleaned


def redact_exception(exc: BaseException, secrets: Iterable[str | None] = ()) -> str:
    """Return a secret-safe formatted exception type and message string."""
    return f"{type(exc).__name__}: {redact_secrets(str(exc), secrets)}"


class SecretRedactingFilter(logging.Filter):
    """Logging filter that scrubs configured secrets from log messages and args."""

    def __init__(self, secrets: Iterable[str | None] = ()) -> None:
        super().__init__()
        self._secrets: tuple[str, ...] = tuple(
            s for s in secrets if isinstance(s, str) and s
        )

    def update_secrets(self, secrets: Iterable[str | None]) -> None:
        """Replace the active tuple of explicit secret values to mask."""
        self._secrets = tuple(s for s in secrets if isinstance(s, str) and s)

    def filter(self, record: logging.LogRecord) -> bool:
        """Scrub ``record.msg`` and formatting arguments before emission."""
        if isinstance(record.msg, str):
            record.msg = redact_secrets(record.msg, self._secrets)
        if record.args:
            if isinstance(record.args, dict):
                record.args = {
                    k: redact_secrets(v, self._secrets) if isinstance(v, str) else v
                    for k, v in record.args.items()
                }
            elif isinstance(record.args, tuple):
                record.args = tuple(
                    redact_secrets(arg, self._secrets) if isinstance(arg, str) else arg
                    for arg in record.args
                )
        return True
