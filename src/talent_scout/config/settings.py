"""Environment configuration loader for Talent Market Scout (Task 26)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Mapping

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, field_validator

from talent_scout.config.currencies import ISO_4217_ALLOWLIST_VERSION
from talent_scout.utils.redaction import REDACTED_PLACEHOLDER, redact_secrets

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_ENV_FILE = REPO_ROOT / ".env"

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
DEFAULT_APP_ENV = "development"
DEFAULT_LOG_LEVEL = "INFO"

REQUIRED_ENV_VARS: tuple[str, ...] = (
    "ADZUNA_APP_ID",
    "ADZUNA_APP_KEY",
    "GEMINI_API_KEY",
)
VALID_LOG_LEVELS: frozenset[str] = frozenset(
    {"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG", "NOTSET"}
)


class ConfigError(ValueError):
    """Raised when required configuration is missing or invalid without leaking secrets."""


class Settings(BaseModel):
    """Validated runtime settings loaded from environment configuration."""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True, extra="forbid")

    adzuna_app_id: SecretStr
    adzuna_app_key: SecretStr
    gemini_api_key: SecretStr
    gemini_model: str = Field(default=DEFAULT_GEMINI_MODEL, min_length=1)
    app_env: str = Field(default=DEFAULT_APP_ENV, min_length=1)
    log_level: str = Field(default=DEFAULT_LOG_LEVEL)
    iso_4217_allowlist_version: str = Field(default=ISO_4217_ALLOWLIST_VERSION, min_length=1)

    @field_validator("log_level")
    @classmethod
    def _validate_log_level(cls, value: str) -> str:
        upper = value.strip().upper()
        if upper not in VALID_LOG_LEVELS:
            raise ValueError(
                f"LOG_LEVEL must be one of {sorted(VALID_LOG_LEVELS)}, got {upper!r}."
            )
        return upper

    def secret_values(self) -> tuple[str, ...]:
        """Return explicit raw secret values for downstream redaction filters."""
        return (
            self.adzuna_app_id.get_secret_value(),
            self.adzuna_app_key.get_secret_value(),
            self.gemini_api_key.get_secret_value(),
        )

    def redact(self, text: str) -> str:
        """Mask all configured secrets inside *text*."""
        return redact_secrets(text, self.secret_values())

    def model_dump_redacted(self) -> dict[str, Any]:
        """Return a serializable configuration dictionary with all secrets masked."""
        return {
            "adzuna_app_id": REDACTED_PLACEHOLDER,
            "adzuna_app_key": REDACTED_PLACEHOLDER,
            "gemini_api_key": REDACTED_PLACEHOLDER,
            "gemini_model": self.gemini_model,
            "app_env": self.app_env,
            "log_level": self.log_level,
            "iso_4217_allowlist_version": self.iso_4217_allowlist_version,
        }


def load_settings(
    *,
    env_file: Path | str | None = DEFAULT_ENV_FILE,
    environ: Mapping[str, str] | None = None,
    load_dotenv_file: bool = True,
) -> Settings:
    """Load and validate application configuration from environment variables.

    Args:
        env_file: Optional ``.env`` file path loaded when ``environ`` is None and
            ``load_dotenv_file`` is True. Pass ``env_file=None`` or
            ``load_dotenv_file=False`` in isolated tests.
        environ: Optional explicit mapping to read instead of ``os.environ``.
        load_dotenv_file: Controls whether ``python-dotenv`` reads ``env_file``.

    Raises:
        ConfigError: If any required variable is missing/empty or a setting is invalid.
            Secret values are never exposed in raised messages.
    """
    if environ is not None:
        source_env: Mapping[str, str] = environ
    else:
        if load_dotenv_file and env_file is not None:
            env_path = Path(env_file)
            if env_path.is_file():
                load_dotenv(dotenv_path=env_path, override=False)
        source_env = os.environ

    missing_vars = [
        name for name in REQUIRED_ENV_VARS if not (source_env.get(name) or "").strip()
    ]
    if missing_vars:
        raise ConfigError(
            "Missing required environment variable(s): " + ", ".join(missing_vars)
        )

    raw_app_id = source_env["ADZUNA_APP_ID"].strip()
    raw_app_key = source_env["ADZUNA_APP_KEY"].strip()
    raw_gemini_key = source_env["GEMINI_API_KEY"].strip()

    gemini_model = (source_env.get("GEMINI_MODEL") or "").strip() or DEFAULT_GEMINI_MODEL
    app_env = (source_env.get("APP_ENV") or "").strip() or DEFAULT_APP_ENV
    log_level = (source_env.get("LOG_LEVEL") or "").strip() or DEFAULT_LOG_LEVEL

    try:
        return Settings(
            adzuna_app_id=SecretStr(raw_app_id),
            adzuna_app_key=SecretStr(raw_app_key),
            gemini_api_key=SecretStr(raw_gemini_key),
            gemini_model=gemini_model,
            app_env=app_env,
            log_level=log_level,
        )
    except ValidationError as exc:
        safe_msg = redact_secrets(str(exc), (raw_app_id, raw_app_key, raw_gemini_key))
        raise ConfigError(f"Invalid configuration: {safe_msg}") from exc
