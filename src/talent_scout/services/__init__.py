"""Deterministic domain and integration services for Talent Market Scout."""

from talent_scout.services.llm import (
    DEFAULT_GEMINI_MAX_RETRIES,
    DEFAULT_GEMINI_TIMEOUT_SECONDS,
    LLMConfigurationError,
    bind_adzuna_tool_to_model,
    create_bound_adzuna_model,
    create_gemini_chat_model,
)
from talent_scout.services.location_resolver import (
    COUNTRY_DEFAULT_CURRENCY,
    LocationResolutionError,
    ResolvedLocation,
    UnsupportedCountryError,
    resolve_location_and_country,
)

__all__ = [
    "COUNTRY_DEFAULT_CURRENCY",
    "DEFAULT_GEMINI_MAX_RETRIES",
    "DEFAULT_GEMINI_TIMEOUT_SECONDS",
    "LLMConfigurationError",
    "LocationResolutionError",
    "ResolvedLocation",
    "UnsupportedCountryError",
    "bind_adzuna_tool_to_model",
    "create_bound_adzuna_model",
    "create_gemini_chat_model",
    "resolve_location_and_country",
]
