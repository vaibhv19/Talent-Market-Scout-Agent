"""Cross-session user preference persistence backed by LangGraph Store (Task 72, FR-28).

Resolves Decision D-11 with LangGraph's built-in ``InMemoryStore`` behind ``BaseStore``:
- Stores strictly non-sensitive, explicitly approved user preferences (``currency`` only
  in Task 72) scoped to ``("talent_scout", "user_preferences", resolved_user_id)`` under
  key ``"defaults"``.
- Rejects missing/blank user identifiers rather than sharing a ``"default_user"`` bucket.
- Validates stored currency values against the project's ISO-4217 allowlist and degrades
  cleanly on corrupted values or Store read/write exceptions without exposing user IDs.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import re

from langchain_core.runnables import RunnableConfig
from langgraph.store.base import BaseStore
from langgraph.store.memory import InMemoryStore
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from talent_scout.config.currencies import is_verified_iso_currency
from talent_scout.utils.redaction import redact_secrets

PREFERENCE_NAMESPACE_ROOT: tuple[str, str] = ("talent_scout", "user_preferences")
PREFERENCE_RECORD_KEY: str = "defaults"
ALLOWED_PERSISTED_PREFERENCE_KEYS: frozenset[str] = frozenset({"currency"})

_MAX_USER_ID_LENGTH = 128
_INVALID_USER_ID_RE = re.compile(r"[\x00-\x1f\x7f*?]")


@dataclass(frozen=True)
class PreferenceLoadResult:
    """Outcome of loading cross-session preferences from LangGraph ``Store``."""

    currency: str | None = None
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class PreferenceSaveResult:
    """Outcome of persisting explicit user preferences to LangGraph ``Store``."""

    saved: bool = False
    currency: str | None = None
    warnings: tuple[str, ...] = ()


def normalize_preference_currency(value: object) -> str:
    """Validate and normalize a persisted ISO-4217 reporting currency code."""
    if not isinstance(value, str):
        raise ValueError("Stored currency preference must be a string.")
    cleaned = value.strip().upper()
    if not cleaned or not is_verified_iso_currency(cleaned):
        raise ValueError(f"Unsupported ISO-4217 currency code {cleaned!r}.")
    return cleaned


class UserPreferences(BaseModel):
    """Strict schema for cross-session preferences stored under key ``defaults``."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    currency: str | None = Field(default=None)

    @field_validator("currency", mode="before")
    @classmethod
    def _validate_currency(cls, value: object) -> str | None:
        if value is None:
            return None
        if isinstance(value, str) and not value.strip():
            return None
        return normalize_preference_currency(value)


def create_preference_store() -> InMemoryStore:
    """Instantiate a fresh LangGraph ``InMemoryStore`` for cross-thread preferences."""
    return InMemoryStore()


def resolve_preference_user_id(user_id: object) -> str:
    """Validate an explicit, non-empty caller/session identity for Store namespacing.

    Never falls back to a shared default user identifier so separate users cannot
    silently share or leak preferences.
    """
    if not isinstance(user_id, str):
        raise ValueError(
            "Explicit non-empty 'user_id' string is required when preference persistence is enabled."
        )
    cleaned = user_id.strip()
    if not cleaned:
        raise ValueError(
            "Explicit non-empty 'user_id' string is required when preference persistence is enabled."
        )
    if len(cleaned) > _MAX_USER_ID_LENGTH:
        raise ValueError(f"'user_id' cannot exceed {_MAX_USER_ID_LENGTH} characters.")
    if _INVALID_USER_ID_RE.search(cleaned) or any(ch.isspace() for ch in cleaned):
        raise ValueError("'user_id' cannot contain whitespace, control characters, or wildcards.")
    return cleaned


def extract_user_id_from_config(
    config: RunnableConfig | Mapping[str, object] | None,
) -> str | None:
    """Extract and validate ``configurable.user_id`` when provided, or return ``None``."""
    if not isinstance(config, Mapping):
        return None
    configurable = config.get("configurable")
    if not isinstance(configurable, Mapping):
        return None
    raw_user_id = configurable.get("user_id")
    if raw_user_id is None:
        return None
    return resolve_preference_user_id(raw_user_id)


def build_user_preference_namespace(user_id: object) -> tuple[str, str, str]:
    """Build the isolated LangGraph Store namespace tuple for a validated user identity."""
    resolved = resolve_preference_user_id(user_id)
    return (*PREFERENCE_NAMESPACE_ROOT, resolved)


def load_user_preferences(
    *,
    store: BaseStore | None,
    user_id: object,
) -> PreferenceLoadResult:
    """Load and strictly validate stored user preferences without raising on Store errors."""
    if store is None:
        return PreferenceLoadResult()

    try:
        namespace = build_user_preference_namespace(user_id)
    except ValueError:
        return PreferenceLoadResult()

    try:
        item = store.get(namespace, PREFERENCE_RECORD_KEY)
    except Exception as exc:
        return PreferenceLoadResult(
            warnings=(
                redact_secrets(
                    f"Preference Store read failed ({type(exc).__name__}); continuing without stored defaults."
                ),
            )
        )

    if item is None or item.value is None:
        return PreferenceLoadResult()

    raw_value = item.value
    if not isinstance(raw_value, Mapping):
        return PreferenceLoadResult(
            warnings=("Ignored malformed stored user preferences payload; using default behavior.",)
        )

    try:
        validated = UserPreferences.model_validate(dict(raw_value))
    except (ValidationError, ValueError, TypeError):
        return PreferenceLoadResult(
            warnings=("Ignored invalid or corrupted stored currency preference; using default behavior.",)
        )

    return PreferenceLoadResult(currency=validated.currency)


def save_user_preferences(
    *,
    store: BaseStore | None,
    user_id: object,
    currency: object,
) -> PreferenceSaveResult:
    """Persist validated explicit currency preference into LangGraph ``Store`` safely."""
    if store is None:
        return PreferenceSaveResult()

    try:
        namespace = build_user_preference_namespace(user_id)
    except ValueError:
        return PreferenceSaveResult()

    try:
        normalized_currency = normalize_preference_currency(currency)
    except ValueError:
        return PreferenceSaveResult()

    payload = UserPreferences(currency=normalized_currency).model_dump(exclude_none=True)

    try:
        store.put(namespace, PREFERENCE_RECORD_KEY, payload)
    except Exception as exc:
        return PreferenceSaveResult(
            saved=False,
            currency=None,
            warnings=(
                redact_secrets(
                    f"Preference Store write failed ({type(exc).__name__}); brief completed without saving preferences."
                ),
            ),
        )

    return PreferenceSaveResult(saved=True, currency=normalized_currency)
