"""Deterministic location-to-Adzuna country resolution and validation (Task 36).

Resolves normalized user locations to Adzuna country endpoints (``in``, ``us``, ``gb``,
etc.) before any HTTP request or SearchPlan creation so unsupported or unresolvable
markets fail cleanly offline without wasting API quota.
"""

from __future__ import annotations

from dataclasses import dataclass
import re

from talent_scout.schemas.search import SUPPORTED_ADZUNA_COUNTRY_CODES

_PUNCT_SPACE_RE = re.compile(r"[^\w\s-]+")


class LocationResolutionError(ValueError):
    """Raised when a location is blank, unsupported by Adzuna, or unresolvable."""


class UnsupportedCountryError(LocationResolutionError):
    """Raised when a location targets a country outside Adzuna's supported endpoints."""


@dataclass(frozen=True)
class ResolvedLocation:
    """Validated geographic target for Adzuna search planning."""

    country_code: str
    location_filter: str
    inferred_currency: str
    resolution_method: str


COUNTRY_DEFAULT_CURRENCY: dict[str, str] = {
    "at": "EUR",
    "au": "AUD",
    "be": "EUR",
    "br": "BRL",
    "ca": "CAD",
    "ch": "CHF",
    "de": "EUR",
    "es": "EUR",
    "fr": "EUR",
    "gb": "GBP",
    "in": "INR",
    "it": "EUR",
    "mx": "MXN",
    "nl": "EUR",
    "nz": "NZD",
    "pl": "PLN",
    "sg": "SGD",
    "us": "USD",
    "za": "ZAR",
}

_COUNTRY_ALIASES: dict[str, str] = {
    "india": "in",
    "united states": "us",
    "united states of america": "us",
    "usa": "us",
    "u.s.": "us",
    "u.s.a.": "us",
    "us": "us",
    "united kingdom": "gb",
    "uk": "gb",
    "great britain": "gb",
    "britain": "gb",
    "england": "gb",
    "scotland": "gb",
    "wales": "gb",
    "gb": "gb",
    "australia": "au",
    "canada": "ca",
    "germany": "de",
    "france": "fr",
    "netherlands": "nl",
    "the netherlands": "nl",
    "singapore": "sg",
    "new zealand": "nz",
    "south africa": "za",
    "poland": "pl",
    "austria": "at",
    "belgium": "be",
    "brazil": "br",
    "switzerland": "ch",
    "spain": "es",
    "italy": "it",
    "mexico": "mx",
}

_STATE_AND_REGION_MAP: dict[str, str] = {
    # India
    "karnataka": "in",
    "maharashtra": "in",
    "tamil nadu": "in",
    "telangana": "in",
    "uttar pradesh": "in",
    "madhya pradesh": "in",
    "kerala": "in",
    "gujarat": "in",
    "west bengal": "in",
    "rajasthan": "in",
    "haryana": "in",
    "delhi ncr": "in",
    "ncr": "in",
    # United States
    "texas": "us",
    "tx": "us",
    "california": "us",
    "indiana": "us",
    "delaware": "us",
    "new york": "us",
    "new york state": "us",
    "ny": "us",
    "nyc": "us",
    "florida": "us",
    "fl": "us",
    "washington": "us",
    "wa": "us",
    "illinois": "us",
    "il": "us",
    "massachusetts": "us",
    "ma": "us",
    "ga": "us",
    "colorado": "us",
    "co": "us",
    "north carolina": "us",
    "nc": "us",
    "arizona": "us",
    "az": "us",
    "virginia": "us",
    "va": "us",
    # Canada / Australia / Germany
    "ontario": "ca",
    "on": "ca",
    "british columbia": "ca",
    "bc": "ca",
    "quebec": "ca",
    "qc": "ca",
    "alberta": "ca",
    "ab": "ca",
    "new south wales": "au",
    "nsw": "au",
    "victoria": "au",
    "queensland": "au",
    "bavaria": "de",
}

_CITY_TO_COUNTRY: dict[str, str] = {
    # India
    "bangalore": "in",
    "bengaluru": "in",
    "mumbai": "in",
    "delhi": "in",
    "new delhi": "in",
    "hyderabad": "in",
    "pune": "in",
    "chennai": "in",
    "kolkata": "in",
    "indore": "in",
    "bhopal": "in",
    "ahmedabad": "in",
    "jaipur": "in",
    "kochi": "in",
    "gurgaon": "in",
    "gurugram": "in",
    "noida": "in",
    "chandigarh": "in",
    # United States
    "austin": "us",
    "dallas": "us",
    "houston": "us",
    "san francisco": "us",
    "san jose": "us",
    "san diego": "us",
    "seattle": "us",
    "chicago": "us",
    "boston": "us",
    "los angeles": "us",
    "atlanta": "us",
    "denver": "us",
    "miami": "us",
    "phoenix": "us",
    "raleigh": "us",
    "charlotte": "us",
    "manhattan": "us",
    "brooklyn": "us",
    "sacramento": "us",
    "indianapolis": "us",
    "wilmington": "us",
    # United Kingdom
    "london": "gb",
    "manchester": "gb",
    "birmingham": "gb",
    "edinburgh": "gb",
    "glasgow": "gb",
    "bristol": "gb",
    "leeds": "gb",
    "oxford": "gb",
    "cambridge": "gb",
    # Canada
    "toronto": "ca",
    "vancouver": "ca",
    "montreal": "ca",
    "ottawa": "ca",
    "calgary": "ca",
    "waterloo": "ca",
    # Australia
    "sydney": "au",
    "melbourne": "au",
    "brisbane": "au",
    "perth": "au",
    "adelaide": "au",
    # Continental Europe / APAC / LATAM / ZA
    "singapore": "sg",
    "berlin": "de",
    "munich": "de",
    "frankfurt": "de",
    "hamburg": "de",
    "paris": "fr",
    "lyon": "fr",
    "amsterdam": "nl",
    "rotterdam": "nl",
    "madrid": "es",
    "barcelona": "es",
    "milan": "it",
    "rome": "it",
    "zurich": "ch",
    "geneva": "ch",
    "vienna": "at",
    "brussels": "be",
    "warsaw": "pl",
    "krakow": "pl",
    "auckland": "nz",
    "wellington": "nz",
    "johannesburg": "za",
    "cape town": "za",
    "sao paulo": "br",
    "rio de janeiro": "br",
    "mexico city": "mx",
    "monterrey": "mx",
}

_UNSUPPORTED_COUNTRY_MARKERS: dict[str, str] = {
    "japan": "Japan",
    "tokyo": "Japan",
    "osaka": "Japan",
    "china": "China",
    "beijing": "China",
    "shanghai": "China",
    "shenzhen": "China",
    "south korea": "South Korea",
    "korea": "South Korea",
    "seoul": "South Korea",
    "uae": "United Arab Emirates",
    "united arab emirates": "United Arab Emirates",
    "dubai": "United Arab Emirates",
    "abu dhabi": "United Arab Emirates",
    "saudi arabia": "Saudi Arabia",
    "riyadh": "Saudi Arabia",
    "ireland": "Ireland",
    "dublin": "Ireland",
    "sweden": "Sweden",
    "stockholm": "Sweden",
    "norway": "Norway",
    "oslo": "Norway",
    "denmark": "Denmark",
    "copenhagen": "Denmark",
    "finland": "Finland",
    "helsinki": "Finland",
    "portugal": "Portugal",
    "lisbon": "Portugal",
    "israel": "Israel",
    "tel aviv": "Israel",
    "indonesia": "Indonesia",
    "jakarta": "Indonesia",
    "thailand": "Thailand",
    "bangkok": "Thailand",
    "vietnam": "Vietnam",
    "philippines": "Philippines",
    "manila": "Philippines",
    "malaysia": "Malaysia",
    "kuala lumpur": "Malaysia",
    "pakistan": "Pakistan",
    "karachi": "Pakistan",
    "lahore": "Pakistan",
    "bangladesh": "Bangladesh",
    "dhaka": "Bangladesh",
    "nigeria": "Nigeria",
    "lagos": "Nigeria",
    "kenya": "Kenya",
    "nairobi": "Kenya",
    "argentina": "Argentina",
    "chile": "Chile",
    "colombia": "Colombia",
    "russia": "Russia",
}

_TRAILING_AMBIGUOUS_US_STATE_CODES: dict[str, str] = {
    "ca": "us",
    "de": "us",
    "in": "us",
}

_CURRENCY_TO_UNIQUE_COUNTRY: dict[str, str] = {
    "INR": "in",
    "GBP": "gb",
    "AUD": "au",
    "CAD": "ca",
    "SGD": "sg",
    "NZD": "nz",
    "PLN": "pl",
    "ZAR": "za",
    "BRL": "br",
    "MXN": "mx",
    "CHF": "ch",
}


def _normalize_segment(text: str) -> str:
    return " ".join(_PUNCT_SPACE_RE.sub(" ", text.strip().lower()).split())


def resolve_location_and_country(
    location: str,
    *,
    currency: str | None = None,
) -> ResolvedLocation:
    """Deterministically resolve *location* to a validated Adzuna ``country_code``.

    Raises ``UnsupportedCountryError`` for explicitly unsupported countries/markets and
    ``LocationResolutionError`` when *location* is blank or cannot be resolved safely.
    """
    if not isinstance(location, str) or not location.strip():
        raise LocationResolutionError("Location is empty and cannot be resolved to an Adzuna country.")

    cleaned_location = " ".join(location.strip().split())
    segments = [seg.strip() for seg in cleaned_location.split(",") if seg.strip()]
    normalized_full = _normalize_segment(cleaned_location)
    normalized_segments = [_normalize_segment(seg) for seg in segments]

    # 1. Fail immediately on explicit unsupported countries/cities (before any heuristic match).
    for token in (normalized_full, *reversed(normalized_segments)):
        if token in _UNSUPPORTED_COUNTRY_MARKERS:
            country_label = _UNSUPPORTED_COUNTRY_MARKERS[token]
            raise UnsupportedCountryError(
                f"Location '{cleaned_location}' maps to {country_label}, which is not an Adzuna-supported country endpoint."
            )

    # 2. Check explicit country aliases (prefer trailing segments like "Austin, TX, USA").
    for token in (*reversed(normalized_segments), normalized_full):
        if token in _COUNTRY_ALIASES:
            code = _COUNTRY_ALIASES[token]
            if code in SUPPORTED_ADZUNA_COUNTRY_CODES:
                return ResolvedLocation(
                    country_code=code,
                    location_filter=cleaned_location,
                    inferred_currency=COUNTRY_DEFAULT_CURRENCY[code],
                    resolution_method="country_match",
                )

    # 3. Check supported state/province names & abbreviations (e.g., "Austin, TX", "Texas").
    for token in (*reversed(normalized_segments), normalized_full):
        if token in _STATE_AND_REGION_MAP:
            code = _STATE_AND_REGION_MAP[token]
            return ResolvedLocation(
                country_code=code,
                location_filter=cleaned_location,
                inferred_currency=COUNTRY_DEFAULT_CURRENCY[code],
                resolution_method="state_region_match",
            )

    # 4. Check known metro/city lookup within supported countries.
    for token in (*normalized_segments, normalized_full):
        if token in _CITY_TO_COUNTRY:
            code = _CITY_TO_COUNTRY[token]
            return ResolvedLocation(
                country_code=code,
                location_filter=cleaned_location,
                inferred_currency=COUNTRY_DEFAULT_CURRENCY[code],
                resolution_method="city_match",
            )

    # 4b. Disambiguate trailing 2-letter US postal codes that collide with ISO country codes
    # ("CA", "DE", "IN") only after checking known city names in Step 4 (e.g., "Indianapolis, IN").
    if len(normalized_segments) >= 2 and normalized_segments[-1] in _TRAILING_AMBIGUOUS_US_STATE_CODES:
        code = _TRAILING_AMBIGUOUS_US_STATE_CODES[normalized_segments[-1]]
        return ResolvedLocation(
            country_code=code,
            location_filter=cleaned_location,
            inferred_currency=COUNTRY_DEFAULT_CURRENCY[code],
            resolution_method="state_region_match",
        )

    # 5. Disambiguate ambiguous/smaller supported cities using unique local currency if supplied.
    if isinstance(currency, str) and currency.strip():
        upper_currency = currency.strip().upper()
        if upper_currency in _CURRENCY_TO_UNIQUE_COUNTRY:
            code = _CURRENCY_TO_UNIQUE_COUNTRY[upper_currency]
            return ResolvedLocation(
                country_code=code,
                location_filter=cleaned_location,
                inferred_currency=COUNTRY_DEFAULT_CURRENCY[code],
                resolution_method="currency_disambiguated",
            )

    raise LocationResolutionError(
        f"Unable to reliably resolve location '{cleaned_location}' to a supported Adzuna country endpoint "
        f"({sorted(SUPPORTED_ADZUNA_COUNTRY_CODES)}). Please specify a city and country."
    )
