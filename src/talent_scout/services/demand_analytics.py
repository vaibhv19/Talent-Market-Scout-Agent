"""Deterministic job-demand, recency, and top-employer analytics (Task 47, NFR-02).

Aligned with ``docs/DATA_CONTRACTS.md`` §2E.1–§2E.2 and ``docs/PRD.md`` §9.3:
- Keeps ``api_total_count`` (raw Adzuna ``count``) strictly separate from
  ``analysed_postings_count`` (``len(filtered_postings)``).
- Computes retrieval-funnel metrics, oldest/newest posting timestamps, deterministic
  recency window share, normalized top-employer ranking, and description-truncation rates.
- Pure Python with zero LLM arithmetic and full zero-posting safety.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import re

from pydantic import BaseModel

from talent_scout.schemas.analytics import DemandStats, EmployerCount
from talent_scout.schemas.state import PostingRecordState

DEFAULT_TOP_EMPLOYERS_LIMIT: int = 10
DEFAULT_RECENCY_WINDOW_DAYS: int = 30

_MISSING_COMPANY_PLACEHOLDERS: frozenset[str] = frozenset(
    {
        "",
        "-",
        "n/a",
        "na",
        "none",
        "null",
        "unknown",
        "not specified",
        "undisclosed",
        "confidential",
    }
)


@dataclass(frozen=True)
class DemandAnalysisResult:
    """Complete deterministic demand analytics bundle including truncation coverage."""

    demand_stats: DemandStats
    truncated_description_count: int
    truncated_description_pct: float


def _get_field(posting: PostingRecordState, name: str, default: object = None) -> object:
    if isinstance(posting, BaseModel):
        return getattr(posting, name, default)
    if isinstance(posting, Mapping):
        return posting.get(name, default)
    return getattr(posting, name, default)


def _normalize_company_name(raw_company: object) -> str | None:
    if not isinstance(raw_company, str):
        return None
    collapsed = re.sub(r"\s+", " ", raw_company.strip())
    if collapsed.lower() in _MISSING_COMPANY_PLACEHOLDERS:
        return None
    return collapsed


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _parse_created_at(raw_value: object) -> datetime | None:
    if raw_value is None:
        return None
    if isinstance(raw_value, datetime):
        return _ensure_utc(raw_value)
    if isinstance(raw_value, str):
        text = raw_value.strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = f"{text[:-1]}+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
        return _ensure_utc(parsed)
    return None


def compute_truncation_metrics(postings: Sequence[PostingRecordState]) -> tuple[int, float]:
    """Compute ``(truncated_description_count, truncated_description_pct)`` over analysed postings."""
    total = len(postings)
    if total == 0:
        return 0, 0.0
    truncated_count = sum(
        1 for p in postings if bool(_get_field(p, "description_truncated", False))
    )
    truncated_pct = round((truncated_count / total) * 100.0, 2)
    return truncated_count, truncated_pct


def compute_demand_stats(
    filtered_postings: Sequence[PostingRecordState],
    *,
    api_total_count: int | None = None,
    raw_retrieved_count: int | None = None,
    duplicates_removed_count: int = 0,
    irrelevant_removed_count: int = 0,
    top_n_employers: int = DEFAULT_TOP_EMPLOYERS_LIMIT,
    recency_window_days: int | None = DEFAULT_RECENCY_WINDOW_DAYS,
    reference_time: datetime | None = None,
) -> DemandAnalysisResult:
    """Compute deterministic ``DemandStats`` and description-truncation coverage metrics."""
    if top_n_employers < 1:
        raise ValueError("top_n_employers must be >= 1.")
    if recency_window_days is not None and recency_window_days < 1:
        raise ValueError("recency_window_days must be >= 1 when specified.")
    if duplicates_removed_count < 0 or irrelevant_removed_count < 0:
        raise ValueError("Removal counts must be non-negative.")
    if api_total_count is not None and api_total_count < 0:
        raise ValueError("api_total_count must be >= 0 when specified.")

    analysed_count = len(filtered_postings)
    effective_raw_count = (
        raw_retrieved_count
        if raw_retrieved_count is not None
        else analysed_count + duplicates_removed_count + irrelevant_removed_count
    )
    if effective_raw_count < 0:
        raise ValueError("raw_retrieved_count must be >= 0.")

    truncated_count, truncated_pct = compute_truncation_metrics(filtered_postings)

    if analysed_count == 0:
        stats = DemandStats(
            api_total_count=api_total_count,
            raw_retrieved_count=effective_raw_count,
            duplicates_removed_count=duplicates_removed_count,
            irrelevant_removed_count=irrelevant_removed_count,
            analysed_postings_count=0,
            oldest_posting_at=None,
            newest_posting_at=None,
            recent_postings_share_pct=None,
            top_employers=[],
            missing_company_count=0,
        )
        return DemandAnalysisResult(
            demand_stats=stats,
            truncated_description_count=0,
            truncated_description_pct=0.0,
        )

    employer_counts_by_key: Counter[str] = Counter()
    employer_display_variants: dict[str, Counter[str]] = {}
    missing_company_count = 0
    parsed_dates: list[datetime] = []

    for posting in filtered_postings:
        company_name = _normalize_company_name(_get_field(posting, "company", None))
        if company_name is None:
            missing_company_count += 1
        else:
            key = company_name.lower()
            employer_counts_by_key[key] += 1
            employer_display_variants.setdefault(key, Counter())[company_name] += 1

        parsed_dt = _parse_created_at(_get_field(posting, "created_at", None))
        if parsed_dt is not None:
            parsed_dates.append(parsed_dt)

    ranked_employers: list[EmployerCount] = []
    # Break frequency ties deterministically by case-insensitive display name.
    canonical_items: list[tuple[str, int]] = []
    for key, count in employer_counts_by_key.items():
        best_display = sorted(
            employer_display_variants[key].items(),
            key=lambda pair: (-pair[1], pair[0]),
        )[0][0]
        canonical_items.append((best_display, count))

    canonical_items.sort(key=lambda pair: (-pair[1], pair[0].lower()))
    for employer_name, count in canonical_items[:top_n_employers]:
        ranked_employers.append(
            EmployerCount(
                employer=employer_name,
                posting_count=count,
                share_pct=round((count / analysed_count) * 100.0, 2),
            )
        )

    oldest_at = min(parsed_dates) if parsed_dates else None
    newest_at = max(parsed_dates) if parsed_dates else None

    recent_share_pct: float | None = None
    if parsed_dates and recency_window_days is not None:
        anchor = _ensure_utc(reference_time) if reference_time is not None else newest_at
        assert anchor is not None
        cutoff = anchor - timedelta(days=recency_window_days)
        recent_count = sum(1 for dt in parsed_dates if dt >= cutoff)
        recent_share_pct = round((recent_count / analysed_count) * 100.0, 2)

    stats = DemandStats(
        api_total_count=api_total_count,
        raw_retrieved_count=effective_raw_count,
        duplicates_removed_count=duplicates_removed_count,
        irrelevant_removed_count=irrelevant_removed_count,
        analysed_postings_count=analysed_count,
        oldest_posting_at=oldest_at,
        newest_posting_at=newest_at,
        recent_postings_share_pct=recent_share_pct,
        top_employers=ranked_employers,
        missing_company_count=missing_company_count,
    )
    return DemandAnalysisResult(
        demand_stats=stats,
        truncated_description_count=truncated_count,
        truncated_description_pct=truncated_pct,
    )
