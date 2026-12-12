"""Configuration package for Talent Market Scout."""

from talent_scout.config.currencies import (
    ISO_4217_ALLOWLIST_VERSION,
    ISO_4217_CIRCULATING_CODES,
    ISO_4217_FUND_CODES,
    ISO_4217_LIST_ONE_CODES,
    ISO_4217_PRECIOUS_METAL_CODES,
    ISO_4217_PUBLISHED_DATE,
    ISO_4217_SOURCE_SHA256,
    ISO_4217_SOURCE_URL,
    ISO_4217_SPECIAL_CODES,
    ISO_4217_SUPRANATIONAL_AND_UNIT_CODES,
    VERIFIED_ISO_CURRENCY_CODES,
    classify_iso_currency,
    is_verified_iso_currency,
)
from talent_scout.config.settings import (
    DEFAULT_APP_ENV,
    DEFAULT_GEMINI_MODEL,
    DEFAULT_LOG_LEVEL,
    REQUIRED_ENV_VARS,
    ConfigError,
    Settings,
    load_settings,
)

__all__ = [
    "ConfigError",
    "DEFAULT_APP_ENV",
    "DEFAULT_GEMINI_MODEL",
    "DEFAULT_LOG_LEVEL",
    "ISO_4217_ALLOWLIST_VERSION",
    "ISO_4217_CIRCULATING_CODES",
    "ISO_4217_FUND_CODES",
    "ISO_4217_LIST_ONE_CODES",
    "ISO_4217_PRECIOUS_METAL_CODES",
    "ISO_4217_PUBLISHED_DATE",
    "ISO_4217_SOURCE_SHA256",
    "ISO_4217_SOURCE_URL",
    "ISO_4217_SPECIAL_CODES",
    "ISO_4217_SUPRANATIONAL_AND_UNIT_CODES",
    "REQUIRED_ENV_VARS",
    "Settings",
    "VERIFIED_ISO_CURRENCY_CODES",
    "classify_iso_currency",
    "is_verified_iso_currency",
    "load_settings",
]
