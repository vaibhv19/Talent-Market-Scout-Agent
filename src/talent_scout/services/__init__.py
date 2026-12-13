"""Deterministic domain and integration services for Talent Market Scout."""

from talent_scout.services.location_resolver import (
    COUNTRY_DEFAULT_CURRENCY,
    LocationResolutionError,
    ResolvedLocation,
    UnsupportedCountryError,
    resolve_location_and_country,
)

__all__ = [
    "COUNTRY_DEFAULT_CURRENCY",
    "LocationResolutionError",
    "ResolvedLocation",
    "UnsupportedCountryError",
    "resolve_location_and_country",
]
