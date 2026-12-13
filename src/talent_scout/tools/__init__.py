"""External tool clients and normalization boundaries for Talent Market Scout."""

from talent_scout.tools.adzuna_client import (
    ADZUNA_API_BASE_URL,
    DEFAULT_ADZUNA_TIMEOUT_SECONDS,
    AdzunaAuthError,
    AdzunaClient,
    AdzunaClientError,
    AdzunaHTTPError,
    AdzunaNetworkError,
    AdzunaRateLimitError,
    AdzunaRequestValidationError,
    AdzunaResponseFormatError,
    is_description_truncated,
    normalize_adzuna_posting,
    normalize_salary_period,
    parse_adzuna_datetime,
    parse_adzuna_search_response,
)

__all__ = [
    "ADZUNA_API_BASE_URL",
    "DEFAULT_ADZUNA_TIMEOUT_SECONDS",
    "AdzunaAuthError",
    "AdzunaClient",
    "AdzunaClientError",
    "AdzunaHTTPError",
    "AdzunaNetworkError",
    "AdzunaRateLimitError",
    "AdzunaRequestValidationError",
    "AdzunaResponseFormatError",
    "is_description_truncated",
    "normalize_adzuna_posting",
    "normalize_salary_period",
    "parse_adzuna_datetime",
    "parse_adzuna_search_response",
]
