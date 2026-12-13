"""Deterministic salary normalization and compensation analytics (Task 48, NFR-02).

Implements ``docs/NORMALIZATION_RULES.md`` §2 & §5 and ``docs/DATA_CONTRACTS.md`` §2E.3:
- Decision D-01: Supports all six ``PostingRecord.salary_period`` values
  (``hourly``, ``daily``, ``weekly``, ``monthly``, ``annual``, ``unknown``) and only
  converts records with a verified known period.
- Decision D-02: Validates currencies strictly offline against
  :data:`talent_scout.config.currencies.VERIFIED_ISO_CURRENCY_CODES` with explicit
  source currency precedence over endpoint-inferred currency and zero FX conversion.
- Decision D-05: Primary compensation statistics (``median_salary``, ``p25_salary``,
  ``p75_salary``, and IQR) include closed salary ranges only (``salary_min`` and
  ``salary_max`` both present and valid), preserving incomplete records in state.
- Decision D-06: Computes P25, median, and P75 using pure-Python R-7 linear
  interpolation without NumPy or Pandas.
- Decision D-10: Strict employer-disclosed-only primary compensation distribution;
  predicted and unknown-classification salaries remain separated and tracked cleanly.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
import math
import re
from typing import Literal

from pydantic import BaseModel

from talent_scout.config.currencies import is_verified_iso_currency
from talent_scout.schemas.analytics import CompensationStats
from talent_scout.schemas.posting import SalaryPeriod
from talent_scout.schemas.state import PostingRecordState

TargetPeriod = Literal["annual", "monthly", "hourly"]
SalaryProvenance = Literal["disclosed", "predicted", "unknown", "none"]
CurrencyProvenance = Literal["explicit", "inferred", "unknown"]

ANNUALIZATION_MULTIPLIERS: dict[str, float] = {
    "annual": 1.0,
    "monthly": 12.0,
    "weekly": 52.0,
    "daily": 260.0,
    "hourly": 2080.0,
}

TARGET_PERIOD_DIVISORS: dict[str, float] = {
    "annual": 1.0,
    "monthly": 12.0,
    "hourly": 2080.0,
}

_ISO_CURRENCY_FORMAT_RE = re.compile(r"^[A-Z]{3}$")


@dataclass(frozen=True)
class NormalizedPostingSalary:
    """Normalized salary provenance, currency resolution, and exclusion status per posting."""

    posting_id: str
    salary_available: bool
    provenance: SalaryProvenance
    effective_currency: str | None
    currency_provenance: CurrencyProvenance
    original_period: SalaryPeriod
    normalized_value: float | None
    single_bound_used: bool
    exclusion_reason: str | None
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class CompensationAnalysisResult:
    """Complete deterministic compensation bundle for analytics and confidence scoring."""

    compensation_stats: CompensationStats
    verified_signal_bearing_count: int
    currency_mismatch_excluded_count: int
    single_bound_excluded_count: int
    warnings: list[str]
    assumptions: list[str]


def _normalize_iso_currency(raw_code: object) -> tuple[str | None, bool]:
    """Validate 3-letter uppercase format and offline ISO-4217 allowlist membership.

    ``None`` or blank strings return ``(None, True)``. Non-strings or unknown codes return
    ``(None, False)``.
    """
    if raw_code is None:
        return None, True
    if not isinstance(raw_code, str):
        return None, False
    cleaned = raw_code.strip().upper()
    if not cleaned:
        return None, True
    if _ISO_CURRENCY_FORMAT_RE.match(cleaned) and is_verified_iso_currency(cleaned):
        return cleaned, True
    return None, False


def _validate_positive_finite_bound(raw_val: object) -> tuple[float | None, str | None]:
    """Strictly validate one salary bound, rejecting bool, non-numeric, NaN, inf, and <= 0."""
    if raw_val is None:
        return None, None
    if isinstance(raw_val, bool) or not isinstance(raw_val, (int, float)):
        return None, "non_numeric_salary"
    num = float(raw_val)
    if not math.isfinite(num):
        return None, "non_finite_salary"
    if num <= 0.0:
        return None, "non_positive_salary"
    return num, None


def normalize_posting_salary(
    posting_id: str,
    salary_min: object,
    salary_max: object,
    salary_is_predicted: bool | None,
    salary_currency: str | None,
    inferred_currency: str | None,
    salary_period: SalaryPeriod = "unknown",
    target_period: TargetPeriod = "annual",
) -> NormalizedPostingSalary:
    """Deterministically validate, resolve currency, classify, and normalize one salary record."""
    if target_period not in TARGET_PERIOD_DIVISORS:
        raise ValueError(f"Unsupported target_period: {target_period!r}")

    warnings: list[str] = []
    exp_cur, exp_valid = _normalize_iso_currency(salary_currency)
    inf_cur, inf_valid = _normalize_iso_currency(inferred_currency)

    if not exp_valid:
        warnings.append(
            f"{posting_id}: Invalid explicit salary_currency {salary_currency!r}; "
            "currency treated as unresolved."
        )
    if not inf_valid:
        warnings.append(
            f"{posting_id}: Invalid inferred_currency {inferred_currency!r}; fallback ignored."
        )

    if not exp_valid:
        eff_currency: str | None = None
        currency_prov: CurrencyProvenance = "unknown"
    elif exp_cur is not None:
        eff_currency = exp_cur
        currency_prov = "explicit"
        if inf_cur is not None and inf_cur != exp_cur:
            warnings.append(
                f"{posting_id}: Currency metadata conflict "
                f"(explicit={exp_cur}, inferred={inf_cur}); using explicit {exp_cur}."
            )
    elif inf_cur is not None:
        eff_currency = inf_cur
        currency_prov = "inferred"
    else:
        eff_currency = None
        currency_prov = "unknown"

    if salary_min is None and salary_max is None:
        return NormalizedPostingSalary(
            posting_id=posting_id,
            salary_available=False,
            provenance="none",
            effective_currency=eff_currency,
            currency_provenance=currency_prov,
            original_period="unknown",
            normalized_value=None,
            single_bound_used=False,
            exclusion_reason="missing_salary",
            warnings=warnings,
        )

    min_val, min_err = _validate_positive_finite_bound(salary_min)
    max_val, max_err = _validate_positive_finite_bound(salary_max)
    if min_err or max_err:
        err = min_err or max_err
        warnings.append(f"{posting_id}: Excluded invalid salary bound ({err}).")
        return NormalizedPostingSalary(
            posting_id=posting_id,
            salary_available=False,
            provenance="none",
            effective_currency=eff_currency,
            currency_provenance=currency_prov,
            original_period="unknown",
            normalized_value=None,
            single_bound_used=False,
            exclusion_reason=err,
            warnings=warnings,
        )

    if min_val is not None and max_val is not None and max_val < min_val:
        warnings.append(
            f"{posting_id}: Excluded inverted salary range ({min_val} > {max_val})."
        )
        return NormalizedPostingSalary(
            posting_id=posting_id,
            salary_available=False,
            provenance="none",
            effective_currency=eff_currency,
            currency_provenance=currency_prov,
            original_period="unknown",
            normalized_value=None,
            single_bound_used=False,
            exclusion_reason="inverted_salary_range",
            warnings=warnings,
        )

    if salary_is_predicted is False:
        provenance: SalaryProvenance = "disclosed"
    elif salary_is_predicted is True:
        provenance = "predicted"
    else:
        provenance = "unknown"

    normalized_orig_period: SalaryPeriod = (
        salary_period if salary_period in ANNUALIZATION_MULTIPLIERS else "unknown"
    )

    # Decision D-05: closed salary ranges only for primary percentiles/median/IQR.
    if min_val is None or max_val is None:
        warnings.append(
            f"{posting_id}: Single-bound salary record preserved in dataset but excluded from "
            "primary compensation stats (D-05 requires closed salary range)."
        )
        return NormalizedPostingSalary(
            posting_id=posting_id,
            salary_available=True,
            provenance=provenance,
            effective_currency=eff_currency,
            currency_provenance=currency_prov,
            original_period=normalized_orig_period,
            normalized_value=None,
            single_bound_used=True,
            exclusion_reason="single_bound_excluded",
            warnings=warnings,
        )

    midpoint = (min_val + max_val) / 2.0

    if eff_currency is None:
        warnings.append(
            f"{posting_id}: Salary present without resolved currency; excluded from "
            "currency-specific stats."
        )

    if normalized_orig_period == "unknown":
        return NormalizedPostingSalary(
            posting_id=posting_id,
            salary_available=True,
            provenance=provenance,
            effective_currency=eff_currency,
            currency_provenance=currency_prov,
            original_period="unknown",
            normalized_value=None,
            single_bound_used=False,
            exclusion_reason="unknown_salary_period",
            warnings=warnings,
        )

    annual_value = midpoint * ANNUALIZATION_MULTIPLIERS[normalized_orig_period]
    converted_value = annual_value / TARGET_PERIOD_DIVISORS[target_period]
    if not math.isfinite(converted_value):
        warnings.append(
            f"{posting_id}: Normalized salary overflowed finiteness check; excluded."
        )
        return NormalizedPostingSalary(
            posting_id=posting_id,
            salary_available=False,
            provenance="none",
            effective_currency=eff_currency,
            currency_provenance=currency_prov,
            original_period=normalized_orig_period,
            normalized_value=None,
            single_bound_used=False,
            exclusion_reason="non_finite_salary",
            warnings=warnings,
        )

    return NormalizedPostingSalary(
        posting_id=posting_id,
        salary_available=True,
        provenance=provenance,
        effective_currency=eff_currency,
        currency_provenance=currency_prov,
        original_period=normalized_orig_period,
        normalized_value=round(converted_value, 2),
        single_bound_used=False,
        exclusion_reason=None,
        warnings=warnings,
    )


def linear_percentile(values: Sequence[float], pct: float) -> float | None:
    """Compute pure-Python R-7 linear-interpolation percentile (Decision D-06).

    Sorts a shallow copy of finite positive values in ascending order before indexing at
    ``pos = (n - 1) * (pct / 100.0)`` without NumPy or Pandas.
    """
    if pct < 0.0 or pct > 100.0:
        raise ValueError(f"Percentile must be between 0.0 and 100.0, got {pct!r}.")
    n = len(values)
    if n == 0:
        return None
    ordered = sorted(float(v) for v in values)
    if n == 1:
        return round(ordered[0], 2)
    pos = (n - 1) * (pct / 100.0)
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return round(ordered[lo], 2)
    weight = pos - lo
    interpolated = ordered[lo] + weight * (ordered[hi] - ordered[lo])
    return round(interpolated, 2)


def aggregate_compensation(
    normalized_records: Sequence[NormalizedPostingSalary],
    total_postings_analysed: int,
    *,
    reporting_currency: str | None = None,
    target_period: TargetPeriod = "annual",
) -> CompensationAnalysisResult:
    """Compute deterministic ``CompensationStats`` under D-01, D-02, D-05, D-06, and D-10.

    Strict disclosed-only baseline: predicted and unknown-classification salaries NEVER
    enter ``median_salary``, ``p25_salary``, ``p75_salary``, or IQR calculations.
    """
    if total_postings_analysed < 0:
        raise ValueError("total_postings_analysed must be >= 0")
    if target_period not in TARGET_PERIOD_DIVISORS:
        raise ValueError(f"Unsupported target_period: {target_period!r}")

    norm_report_currency: str | None = None
    if reporting_currency is not None:
        norm_report_currency, rep_valid = _normalize_iso_currency(reporting_currency)
        if not rep_valid:
            raise ValueError(f"Invalid reporting_currency: {reporting_currency!r}")

    salary_available_count = sum(1 for r in normalized_records if r.salary_available)
    disclosed_salary_count = sum(
        1 for r in normalized_records if r.salary_available and r.provenance == "disclosed"
    )
    predicted_salary_count = sum(
        1 for r in normalized_records if r.salary_available and r.provenance == "predicted"
    )
    unknown_cls_count = sum(
        1 for r in normalized_records if r.salary_available and r.provenance == "unknown"
    )
    unknown_period_excluded_count = sum(
        1
        for r in normalized_records
        if r.salary_available
        and not r.single_bound_used
        and r.original_period == "unknown"
    )

    disclosure_pct = (
        round((disclosed_salary_count / total_postings_analysed) * 100.0, 2)
        if total_postings_analysed > 0
        else 0.0
    )
    predicted_share_pct = (
        round((predicted_salary_count / total_postings_analysed) * 100.0, 2)
        if total_postings_analysed > 0
        else 0.0
    )

    eligible_disclosed_records = [
        r
        for r in normalized_records
        if r.salary_available
        and not r.single_bound_used
        and r.provenance == "disclosed"
        and r.normalized_value is not None
        and math.isfinite(r.normalized_value)
        and r.normalized_value > 0.0
        and r.effective_currency is not None
        and (norm_report_currency is None or r.effective_currency == norm_report_currency)
    ]

    distinct_currencies = sorted(
        {r.effective_currency for r in eligible_disclosed_records if r.effective_currency}
    )
    warnings = [w for r in normalized_records for w in r.warnings]
    assumptions: list[str] = []

    if norm_report_currency is None and len(distinct_currencies) > 1:
        warnings.append(
            f"Multiple disclosed currencies found ({', '.join(distinct_currencies)}) with no "
            "reporting_currency; median/IQR withheld to avoid invalid cross-currency pooling."
        )
        eligible_disclosed_records = []

    resolved_currency = (
        norm_report_currency
        if norm_report_currency is not None
        else (distinct_currencies[0] if len(distinct_currencies) == 1 else None)
    )

    if norm_report_currency is None and len(distinct_currencies) > 1:
        currency_mismatch_records = [
            r
            for r in normalized_records
            if r.salary_available and r.provenance == "disclosed" and r.normalized_value is not None
        ]
    else:
        currency_mismatch_records = [
            r
            for r in normalized_records
            if r.salary_available
            and not r.single_bound_used
            and r.provenance == "disclosed"
            and r.normalized_value is not None
            and (
                r.effective_currency is None
                or (resolved_currency is not None and r.effective_currency != resolved_currency)
            )
        ]

    currency_mismatch_excluded = len(currency_mismatch_records)
    mismatch_currency_labels = sorted(
        {r.effective_currency or "unresolved" for r in currency_mismatch_records}
    )
    mismatch_detail = ", ".join(mismatch_currency_labels)

    inferred_used_count = sum(
        1 for r in eligible_disclosed_records if r.currency_provenance == "inferred"
    )
    single_bound_excluded_count = sum(
        1 for r in normalized_records if r.salary_available and r.single_bound_used
    )

    if inferred_used_count > 0 and resolved_currency is not None:
        assumptions.append(
            f"Currency inferred as {resolved_currency} from endpoint metadata on "
            f"{inferred_used_count} disclosed posting(s)."
        )
    if single_bound_excluded_count > 0:
        assumptions.append(
            f"Excluded {single_bound_excluded_count} single-bound salary posting(s) from primary "
            "median/P25/P75/IQR per D-05 closed-range policy while preserving original postings."
        )
    if currency_mismatch_excluded > 0:
        warnings.append(
            f"Excluded {currency_mismatch_excluded} disclosed posting(s) due to missing or "
            f"incompatible currency ({mismatch_detail})."
        )

    eligible_values = sorted(
        float(r.normalized_value)
        for r in eligible_disclosed_records
        if r.normalized_value is not None
    )
    verified_signal_bearing_count = len(eligible_values)

    median_salary = linear_percentile(eligible_values, 50.0)
    p25_salary = linear_percentile(eligible_values, 25.0)
    p75_salary = linear_percentile(eligible_values, 75.0)

    mismatch_note_fragment = (
        f", currency_mismatch_excluded={currency_mismatch_excluded} [{mismatch_detail}]"
        if currency_mismatch_excluded > 0
        else ", currency_mismatch_excluded=0"
    )

    if verified_signal_bearing_count == 0:
        salary_basis_note = (
            "No verified closed-range employer-disclosed salaries with known period for primary "
            f"median/IQR (single_bound_excluded={single_bound_excluded_count}, "
            f"predicted={predicted_salary_count}, unknown_classification={unknown_cls_count}, "
            f"unknown_period_excluded={unknown_period_excluded_count}{mismatch_note_fragment})."
        )
    else:
        salary_basis_note = (
            f"Computed strictly from {verified_signal_bearing_count} closed-range verified "
            f"employer-disclosed posting(s) in {resolved_currency} ({target_period} basis) via "
            f"pure-Python linear interpolation; excluded {single_bound_excluded_count} "
            f"single-bound, {predicted_salary_count} predicted, {unknown_cls_count} "
            f"unknown-classification, {unknown_period_excluded_count} unknown-period"
            f"{mismatch_note_fragment} record(s)."
        )

    stats = CompensationStats(
        reporting_currency=resolved_currency,
        salary_period=target_period if eligible_values else "unknown",
        total_postings_analysed=total_postings_analysed,
        salary_available_count=salary_available_count,
        disclosed_salary_count=disclosed_salary_count,
        predicted_salary_count=predicted_salary_count,
        unknown_classification_salary_count=unknown_cls_count,
        unknown_period_excluded_count=unknown_period_excluded_count,
        disclosure_pct=disclosure_pct,
        predicted_share_pct=predicted_share_pct,
        median_salary=median_salary,
        p25_salary=p25_salary,
        p75_salary=p75_salary,
        salary_basis_note=salary_basis_note,
    )

    return CompensationAnalysisResult(
        compensation_stats=stats,
        verified_signal_bearing_count=verified_signal_bearing_count,
        currency_mismatch_excluded_count=currency_mismatch_excluded,
        single_bound_excluded_count=single_bound_excluded_count,
        warnings=warnings,
        assumptions=assumptions,
    )


def _get_posting_attr(posting: PostingRecordState, name: str, default: object = None) -> object:
    if isinstance(posting, BaseModel):
        return getattr(posting, name, default)
    if isinstance(posting, Mapping):
        return posting.get(name, default)
    return getattr(posting, name, default)


def analyze_compensation(
    filtered_postings: Sequence[PostingRecordState],
    *,
    reporting_currency: str | None = None,
    target_period: TargetPeriod = "annual",
) -> CompensationAnalysisResult:
    """Normalize and aggregate compensation over ``filtered_postings``."""
    normalized_records: list[NormalizedPostingSalary] = []

    for posting in filtered_postings:
        posting_id = str(_get_posting_attr(posting, "posting_id", "") or "").strip() or "unknown"
        salary_min = _get_posting_attr(posting, "salary_min", None)
        salary_max = _get_posting_attr(posting, "salary_max", None)
        salary_is_predicted = _get_posting_attr(posting, "salary_is_predicted", None)
        if not isinstance(salary_is_predicted, bool):
            salary_is_predicted = None

        raw_salary_cur = _get_posting_attr(posting, "salary_currency", None)
        raw_inferred_cur = _get_posting_attr(posting, "inferred_currency", None)
        if raw_salary_cur is None and raw_inferred_cur is None and isinstance(posting, Mapping):
            legacy_cur = posting.get("currency")
            if posting.get("currency_inferred"):
                raw_inferred_cur = legacy_cur
            elif legacy_cur is not None:
                raw_salary_cur = legacy_cur

        raw_period = str(_get_posting_attr(posting, "salary_period", "unknown") or "unknown").strip().lower()
        salary_period: SalaryPeriod = (
            raw_period  # type: ignore[assignment]
            if raw_period in ("hourly", "daily", "weekly", "monthly", "annual", "unknown")
            else "unknown"
        )

        normalized_records.append(
            normalize_posting_salary(
                posting_id=posting_id,
                salary_min=salary_min,
                salary_max=salary_max,
                salary_is_predicted=salary_is_predicted,
                salary_currency=raw_salary_cur if raw_salary_cur is None or isinstance(raw_salary_cur, str) else str(raw_salary_cur),
                inferred_currency=raw_inferred_cur if raw_inferred_cur is None or isinstance(raw_inferred_cur, str) else str(raw_inferred_cur),
                salary_period=salary_period,
                target_period=target_period,
            )
        )

    return aggregate_compensation(
        normalized_records,
        total_postings_analysed=len(filtered_postings),
        reporting_currency=reporting_currency,
        target_period=target_period,
    )
