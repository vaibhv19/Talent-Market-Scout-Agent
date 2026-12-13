"""Deterministic domain and integration services for Talent Market Scout."""

from talent_scout.services.dedup import (
    DeduplicationResult,
    deduplicate_postings,
    flatten_retrieval_batches,
)
from talent_scout.services.filtering import (
    EssentialConstraints,
    FilteredOutPosting,
    FilteringResult,
    extract_essential_constraints,
    filter_postings,
    filter_state_postings,
)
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
    "DeduplicationResult",
    "EssentialConstraints",
    "FilteredOutPosting",
    "FilteringResult",
    "LLMConfigurationError",
    "LocationResolutionError",
    "ResolvedLocation",
    "UnsupportedCountryError",
    "bind_adzuna_tool_to_model",
    "create_bound_adzuna_model",
    "create_gemini_chat_model",
    "deduplicate_postings",
    "extract_essential_constraints",
    "filter_postings",
    "filter_state_postings",
    "flatten_retrieval_batches",
    "resolve_location_and_country",
]
