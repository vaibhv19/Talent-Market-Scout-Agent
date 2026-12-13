"""Static offline ISO-4217 alphabetic currency allowlist for Talent Market Scout.

Derived directly from the official SIX Group ISO-4217 List One XML snapshot stored
under ``data/reference/list-one.xml`` (Decision D-02). No runtime HTTP requests or
external currency packages are required.
"""

from __future__ import annotations

import re
from typing import Literal

ISO_4217_ALLOWLIST_VERSION: str = "six-list-one-2026-09-17"
ISO_4217_PUBLISHED_DATE: str = "2026-09-17"
ISO_4217_SOURCE_URL: str = "https://www.six-group.com/dam/download/financial-information/data-center/iso-currrency/lists/list-one.xml"
ISO_4217_SOURCE_SHA256: str = "33139b438657d1cee116ba737807ea71d19d6de4b90f799a09c56f0cc6a1b0ff"

_ISO_CURRENCY_FORMAT_RE = re.compile(r"^[A-Z]{3}$")

CurrencyCategory = Literal[
    "circulating",
    "fund",
    "precious_metal",
    "supranational_unit",
    "special_testing",
    "special_no_currency",
    "invalid",
]

# Official List One special entries: never misclassified as circulating salary currencies.
ISO_4217_SPECIAL_CODES: dict[str, Literal["special_testing", "special_no_currency"]] = {
    "XTS": "special_testing",
    "XXX": "special_no_currency",
}

ISO_4217_CIRCULATING_CODES: frozenset[str] = frozenset(
    {
        "AED", "AFN", "ALL", "AMD", "AOA", "ARS", "AUD", "AWG", "AZN", "BAM",
        "BBD", "BDT", "BHD", "BIF", "BMD", "BND", "BOB", "BRL", "BSD", "BTN",
        "BWP", "BYN", "BZD", "CAD", "CDF", "CHF", "CLP", "CNY", "COP", "CRC",
        "CUP", "CVE", "CZK", "DJF", "DKK", "DOP", "DZD", "EGP", "ERN", "ETB",
        "EUR", "FJD", "FKP", "GBP", "GEL", "GHS", "GIP", "GMD", "GNF", "GTQ",
        "GYD", "HKD", "HNL", "HTG", "HUF", "IDR", "ILS", "INR", "IQD", "IRR",
        "ISK", "JMD", "JOD", "JPY", "KES", "KGS", "KHR", "KMF", "KPW", "KRW",
        "KWD", "KYD", "KZT", "LAK", "LBP", "LKR", "LRD", "LSL", "LYD", "MAD",
        "MDL", "MGA", "MKD", "MMK", "MNT", "MOP", "MRU", "MUR", "MVR", "MWK",
        "MXN", "MYR", "MZN", "NAD", "NGN", "NIO", "NOK", "NPR", "NZD", "OMR",
        "PAB", "PEN", "PGK", "PHP", "PKR", "PLN", "PYG", "QAR", "RON", "RSD",
        "RUB", "RWF", "SAR", "SBD", "SCR", "SDG", "SEK", "SGD", "SHP", "SLE",
        "SOS", "SRD", "SSP", "STN", "SVC", "SYP", "SZL", "THB", "TJS", "TMT",
        "TND", "TOP", "TRY", "TTD", "TWD", "TZS", "UAH", "UGX", "USD", "UYU",
        "UZS", "VED", "VES", "VND", "VUV", "WST", "XAF", "XCD", "XCG", "XOF",
        "XPF", "YER", "ZAR", "ZMW", "ZWG",
    }
)

ISO_4217_FUND_CODES: frozenset[str] = frozenset(
    {
        "BOV", "CHE", "CHW", "CLF", "COU", "MXV", "USN", "UYI", "UYW", "XAD",
    }
)

ISO_4217_PRECIOUS_METAL_CODES: frozenset[str] = frozenset(
    {
        "XAG", "XAU", "XPD", "XPT",
    }
)

ISO_4217_SUPRANATIONAL_AND_UNIT_CODES: frozenset[str] = frozenset(
    {
        "XBA", "XBB", "XBC", "XBD", "XDR", "XSU", "XUA",
    }
)

# Valid active ISO-4217 transactional, fund, precious-metal, and accounting-unit codes.
# Excludes XTS (testing code) and XXX (no currency involved) so placeholders cannot enter analytics.
VERIFIED_ISO_CURRENCY_CODES: frozenset[str] = (
    ISO_4217_CIRCULATING_CODES
    | ISO_4217_FUND_CODES
    | ISO_4217_PRECIOUS_METAL_CODES
    | ISO_4217_SUPRANATIONAL_AND_UNIT_CODES
)

# Complete set of every alphabetic code appearing in the official List One snapshot.
ISO_4217_LIST_ONE_CODES: frozenset[str] = VERIFIED_ISO_CURRENCY_CODES | frozenset(ISO_4217_SPECIAL_CODES)

# Load-time structural invariants guaranteeing zero overlaps or malformed tokens.
_ALL_BUCKETS = (
    ISO_4217_CIRCULATING_CODES,
    ISO_4217_FUND_CODES,
    ISO_4217_PRECIOUS_METAL_CODES,
    ISO_4217_SUPRANATIONAL_AND_UNIT_CODES,
    frozenset(ISO_4217_SPECIAL_CODES),
)
assert sum(len(b) for b in _ALL_BUCKETS) == len(ISO_4217_LIST_ONE_CODES)
assert all(_ISO_CURRENCY_FORMAT_RE.match(code) for code in ISO_4217_LIST_ONE_CODES)


def classify_iso_currency(code: str | None) -> CurrencyCategory:
    """Classify a candidate currency string against the offline List One registry."""
    if not isinstance(code, str):
        return "invalid"
    normalized = code.strip().upper()
    if not _ISO_CURRENCY_FORMAT_RE.match(normalized):
        return "invalid"
    if normalized in ISO_4217_SPECIAL_CODES:
        return ISO_4217_SPECIAL_CODES[normalized]
    if normalized in ISO_4217_CIRCULATING_CODES:
        return "circulating"
    if normalized in ISO_4217_FUND_CODES:
        return "fund"
    if normalized in ISO_4217_PRECIOUS_METAL_CODES:
        return "precious_metal"
    if normalized in ISO_4217_SUPRANATIONAL_AND_UNIT_CODES:
        return "supranational_unit"
    return "invalid"


def is_verified_iso_currency(code: str | None, *, include_special: bool = False) -> bool:
    """Return True if *code* belongs to the offline verified ISO-4217 allowlist.

    By default, special List One entries (``XTS`` testing and ``XXX`` no-currency)
    return ``False`` so placeholder entries cannot pose as salary currencies.
    """
    if not isinstance(code, str):
        return False
    normalized = code.strip().upper()
    if not _ISO_CURRENCY_FORMAT_RE.match(normalized):
        return False
    target = ISO_4217_LIST_ONE_CODES if include_special else VERIFIED_ISO_CURRENCY_CODES
    return normalized in target


# Default circulating currency per supported Adzuna country endpoint (Task 36/66).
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
assert all(code in ISO_4217_CIRCULATING_CODES for code in COUNTRY_DEFAULT_CURRENCY.values())
