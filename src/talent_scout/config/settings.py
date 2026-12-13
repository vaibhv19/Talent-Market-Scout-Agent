"""Environment configuration loader for Talent Market Scout (Task 26)."""

from __future__ import annotations

import hmac
import logging
import os
from pathlib import Path
import time
from typing import Any, Mapping

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, field_validator

from talent_scout.config.currencies import ISO_4217_ALLOWLIST_VERSION
from talent_scout.utils.redaction import (
    REDACTED_PLACEHOLDER,
    SecretRedactingFilter,
    redact_secrets,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_ENV_FILE = REPO_ROOT / ".env"

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
DEFAULT_APP_ENV = "development"
DEFAULT_LOG_LEVEL = "INFO"
DEFAULT_ADZUNA_ENABLE_RETRIES = False
DEFAULT_PRODUCTION_MAX_LIVE_RUNS_PER_SESSION = 2
DEFAULT_PRODUCTION_MAX_LIVE_RUNS_TOTAL = 5

_TRUTHY_ENV_VALUES: frozenset[str] = frozenset({"1", "true", "yes", "on"})
_FALSY_ENV_VALUES: frozenset[str] = frozenset({"0", "false", "no", "off"})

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


def _parse_bool_flag(raw_value: object, *, var_name: str, default: bool) -> bool:
    if raw_value is None:
        return default
    if isinstance(raw_value, bool):
        return raw_value
    if isinstance(raw_value, str):
        cleaned = raw_value.strip().lower()
        if not cleaned:
            return default
        if cleaned in _TRUTHY_ENV_VALUES:
            return True
        if cleaned in _FALSY_ENV_VALUES:
            return False
    raise ConfigError(
        f"Invalid boolean value for {var_name}: expected true/false, 1/0, yes/no, or on/off."
    )


def _parse_optional_int(
    raw_value: object,
    *,
    var_name: str,
    min_value: int,
    max_value: int | None = None,
) -> int | None:
    if raw_value is None:
        return None
    if isinstance(raw_value, bool):
        raise ConfigError(f"{var_name} must be an integer, not a boolean.")
    if isinstance(raw_value, int):
        parsed = raw_value
    elif isinstance(raw_value, str):
        cleaned = raw_value.strip()
        if not cleaned:
            return None
        try:
            parsed = int(cleaned)
        except ValueError as exc:
            raise ConfigError(f"{var_name} must be an integer.") from exc
    else:
        raise ConfigError(f"{var_name} must be an integer.")

    if parsed < min_value or (max_value is not None and parsed > max_value):
        upper_label = str(max_value) if max_value is not None else "unbounded"
        raise ConfigError(
            f"{var_name} must be between {min_value} and {upper_label}, got {parsed}."
        )
    return parsed


class Settings(BaseModel):
    """Validated runtime settings loaded from environment configuration."""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True, extra="forbid")

    adzuna_app_id: SecretStr
    adzuna_app_key: SecretStr
    gemini_api_key: SecretStr
    gemini_model: str = Field(default=DEFAULT_GEMINI_MODEL, min_length=1)
    app_env: str = Field(default=DEFAULT_APP_ENV, min_length=1)
    log_level: str = Field(default=DEFAULT_LOG_LEVEL)
    adzuna_enable_retries: bool = Field(default=DEFAULT_ADZUNA_ENABLE_RETRIES)
    adzuna_max_retries: int | None = Field(default=None, ge=0, le=5)
    app_access_code: SecretStr | None = Field(default=None)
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

    @field_validator("adzuna_enable_retries", mode="before")
    @classmethod
    def _validate_adzuna_enable_retries(cls, value: object) -> bool:
        return _parse_bool_flag(
            value,
            var_name="ADZUNA_ENABLE_RETRIES",
            default=DEFAULT_ADZUNA_ENABLE_RETRIES,
        )

    @field_validator("adzuna_max_retries", mode="before")
    @classmethod
    def _validate_adzuna_max_retries(cls, value: object) -> int | None:
        return _parse_optional_int(
            value,
            var_name="ADZUNA_MAX_RETRIES",
            min_value=0,
            max_value=5,
        )

    def secret_values(self) -> tuple[str, ...]:
        """Return explicit raw secret values for downstream redaction filters."""
        values = [
            self.adzuna_app_id.get_secret_value(),
            self.adzuna_app_key.get_secret_value(),
            self.gemini_api_key.get_secret_value(),
        ]
        if self.app_access_code is not None:
            code = self.app_access_code.get_secret_value()
            if code:
                values.append(code)
        return tuple(values)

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
            "adzuna_enable_retries": self.adzuna_enable_retries,
            "adzuna_max_retries": self.adzuna_max_retries,
            "app_access_code": REDACTED_PLACEHOLDER if self.app_access_code is not None else None,
            "iso_4217_allowlist_version": self.iso_4217_allowlist_version,
        }


class PublicGuardSettings(BaseModel):
    """Process-local and session-local UI safeguards for hosted deployments.

    ``max_live_runs_per_session`` applies only to one Streamlit browser session
    (resets on refresh/new tab). ``max_live_runs_total`` enforces an ephemeral
    per-process cap inside the active Python process and resets on restart,
    redeployment, or Render Free spin-down (it is not persistent or global).
    """

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True, extra="forbid")

    app_env: str = Field(default=DEFAULT_APP_ENV, min_length=1)
    live_api_enabled: bool = Field(default=True)
    app_access_code: SecretStr | None = Field(default=None)
    allow_unauthenticated_public_runs: bool = Field(default=False)
    max_live_runs_per_session: int | None = Field(default=None, ge=0)
    max_live_runs_total: int | None = Field(default=None, ge=0)

    def is_production(self) -> bool:
        """Return True when running under ``APP_ENV=production``."""
        return self.app_env.strip().lower() == "production"

    def requires_access_code(self) -> bool:
        """Return True when an explicit access passcode is configured."""
        return self.app_access_code is not None and bool(self.app_access_code.get_secret_value())

    def is_production_unprotected(self) -> bool:
        """Fail closed in production if neither ``APP_ACCESS_CODE`` nor explicit override is set."""
        return (
            self.is_production()
            and not self.requires_access_code()
            and not self.allow_unauthenticated_public_runs
        )

    def verify_access_code(self, candidate: str | None) -> bool:
        """Constant-time check for user-provided ``APP_ACCESS_CODE``."""
        if not self.requires_access_code():
            return True
        if not isinstance(candidate, str) or not candidate.strip():
            return False
        assert self.app_access_code is not None
        expected = self.app_access_code.get_secret_value().strip()
        return hmac.compare_digest(candidate.strip().encode("utf-8"), expected.encode("utf-8"))


def _resolve_env_mapping(
    *,
    env_file: Path | str | None = DEFAULT_ENV_FILE,
    environ: Mapping[str, str] | None = None,
    load_dotenv_file: bool = True,
) -> Mapping[str, str]:
    if environ is not None:
        return environ
    if load_dotenv_file and env_file is not None:
        env_path = Path(env_file)
        if env_path.is_file():
            load_dotenv(dotenv_path=env_path, override=False)
    return os.environ


def load_public_guard_settings(
    *,
    env_file: Path | str | None = DEFAULT_ENV_FILE,
    environ: Mapping[str, str] | None = None,
    load_dotenv_file: bool = True,
) -> PublicGuardSettings:
    """Load non-credential public deployment safeguard settings safely at UI startup."""
    source_env = _resolve_env_mapping(
        env_file=env_file,
        environ=environ,
        load_dotenv_file=load_dotenv_file,
    )
    app_env = (source_env.get("APP_ENV") or "").strip() or DEFAULT_APP_ENV
    is_prod = app_env.lower() == "production"

    live_api_enabled = _parse_bool_flag(
        source_env.get("LIVE_API_ENABLED"),
        var_name="LIVE_API_ENABLED",
        default=True,
    )
    allow_unauth = _parse_bool_flag(
        source_env.get("ALLOW_UNAUTHENTICATED_PUBLIC_RUNS"),
        var_name="ALLOW_UNAUTHENTICATED_PUBLIC_RUNS",
        default=False,
    )
    raw_access = (source_env.get("APP_ACCESS_CODE") or "").strip()
    access_secret = SecretStr(raw_access) if raw_access else None

    max_session = _parse_optional_int(
        source_env.get("MAX_LIVE_RUNS_PER_SESSION"),
        var_name="MAX_LIVE_RUNS_PER_SESSION",
        min_value=0,
    )
    if max_session is None and is_prod:
        max_session = DEFAULT_PRODUCTION_MAX_LIVE_RUNS_PER_SESSION

    max_total = _parse_optional_int(
        source_env.get("MAX_LIVE_RUNS_TOTAL"),
        var_name="MAX_LIVE_RUNS_TOTAL",
        min_value=0,
    )
    if max_total is None and is_prod:
        max_total = DEFAULT_PRODUCTION_MAX_LIVE_RUNS_TOTAL

    return PublicGuardSettings(
        app_env=app_env,
        live_api_enabled=live_api_enabled,
        app_access_code=access_secret,
        allow_unauthenticated_public_runs=allow_unauth,
        max_live_runs_per_session=max_session,
        max_live_runs_total=max_total,
    )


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
    source_env = _resolve_env_mapping(
        env_file=env_file,
        environ=environ,
        load_dotenv_file=load_dotenv_file,
    )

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
    raw_access_code = (source_env.get("APP_ACCESS_CODE") or "").strip()
    raw_secrets = tuple(
        v for v in (raw_app_id, raw_app_key, raw_gemini_key, raw_access_code) if v
    )

    gemini_model = (source_env.get("GEMINI_MODEL") or "").strip() or DEFAULT_GEMINI_MODEL
    app_env = (source_env.get("APP_ENV") or "").strip() or DEFAULT_APP_ENV
    log_level = (source_env.get("LOG_LEVEL") or "").strip() or DEFAULT_LOG_LEVEL

    try:
        adzuna_enable_retries = _parse_bool_flag(
            source_env.get("ADZUNA_ENABLE_RETRIES"),
            var_name="ADZUNA_ENABLE_RETRIES",
            default=DEFAULT_ADZUNA_ENABLE_RETRIES,
        )
        adzuna_max_retries = _parse_optional_int(
            source_env.get("ADZUNA_MAX_RETRIES"),
            var_name="ADZUNA_MAX_RETRIES",
            min_value=0,
            max_value=5,
        )
        return Settings(
            adzuna_app_id=SecretStr(raw_app_id),
            adzuna_app_key=SecretStr(raw_app_key),
            gemini_api_key=SecretStr(raw_gemini_key),
            gemini_model=gemini_model,
            app_env=app_env,
            log_level=log_level,
            adzuna_enable_retries=adzuna_enable_retries,
            adzuna_max_retries=adzuna_max_retries,
            app_access_code=SecretStr(raw_access_code) if raw_access_code else None,
        )
    except ConfigError as exc:
        safe_msg = redact_secrets(str(exc), raw_secrets)
        raise ConfigError(f"Invalid configuration: {safe_msg}") from exc
    except ValidationError as exc:
        safe_msg = redact_secrets(str(exc), raw_secrets)
        raise ConfigError(f"Invalid configuration: {safe_msg}") from exc


class _UTCFormatter(logging.Formatter):
    """Structured UTC log formatter matching cloud stdout conventions."""

    converter = time.gmtime


def configure_logging(
    settings: Settings | None = None,
    *,
    level: str | None = None,
    stream: Any | None = None,
) -> logging.Logger:
    """Configure idempotent root logging with ``SecretRedactingFilter`` attached."""
    raw_level = (
        settings.log_level
        if settings is not None
        else (level or os.environ.get("LOG_LEVEL") or DEFAULT_LOG_LEVEL)
    )
    resolved_level_name = str(raw_level).strip().upper()
    if resolved_level_name not in VALID_LOG_LEVELS:
        resolved_level_name = DEFAULT_LOG_LEVEL
    numeric_level = getattr(logging, resolved_level_name, logging.INFO)

    secrets = settings.secret_values() if settings is not None else ()
    root_logger = logging.getLogger()
    root_logger.setLevel(numeric_level)

    if not root_logger.handlers:
        handler = logging.StreamHandler(stream)
        handler.setFormatter(
            _UTCFormatter(
                fmt="%(asctime)sZ | %(levelname)s | %(name)s | %(message)s",
                datefmt="%Y-%m-%dT%H:%M:%S",
            )
        )
        root_logger.addHandler(handler)

    existing_root_filter = next(
        (f for f in root_logger.filters if isinstance(f, SecretRedactingFilter)),
        None,
    )
    if existing_root_filter is None:
        root_logger.addFilter(SecretRedactingFilter(secrets))
    elif secrets:
        existing_root_filter.update_secrets(secrets)

    for handler in root_logger.handlers:
        handler_filter = next(
            (f for f in handler.filters if isinstance(f, SecretRedactingFilter)),
            None,
        )
        if handler_filter is None:
            handler.addFilter(SecretRedactingFilter(secrets))
        elif secrets:
            handler_filter.update_secrets(secrets)

    return root_logger
