"""Unit tests for Task 47 deterministic demand, recency, and top-employer analytics."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

import pytest

from talent_scout.schemas.search import SearchPlan
from talent_scout.services.dedup import deduplicate_postings
from talent_scout.services.demand_analytics import compute_demand_stats, compute_truncation_metrics
from talent_scout.tools.adzuna_client import parse_adzuna_search_response

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ADZUNA_CACHE = PROJECT_ROOT / "tests" / "fixtures" / "adzuna"


def _load_cached_fixture(filename: str, *, country: str, query: str, location: str) -> tuple[int | None, list]:
    payload = json.loads((ADZUNA_CACHE / filename).read_text(encoding="utf-8"))
    plan = SearchPlan(
        primary_query=query,
        country_code=country,
        location_filter=location,
    )
    parsed = parse_adzuna_search_response(payload, plan=plan, retrieval_key=filename)
    return parsed.api_total_count, parsed.postings


def test_demand_stats_with_cached_bangalore_fixture_separates_api_total_from_analysed() -> None:
    api_total, postings = _load_cached_fixture(
        "in_data_analyst_bangalore.json",
        country="in",
        query="Data Analyst",
        location="Bangalore",
    )
    dedup = deduplicate_postings(postings)
    result = compute_demand_stats(
        dedup.deduped_postings,
        api_total_count=api_total,
        raw_retrieved_count=len(dedup.raw_postings),
        duplicates_removed_count=dedup.duplicates_removed_count,
    )

    stats = result.demand_stats
    assert stats.raw_retrieved_count == 50
    assert stats.duplicates_removed_count == 6
    assert stats.analysed_postings_count == 44
    assert stats.api_total_count != stats.analysed_postings_count
    assert stats.oldest_posting_at is not None
    assert stats.newest_posting_at is not None
    assert stats.oldest_posting_at <= stats.newest_posting_at
    assert stats.recent_postings_share_pct is not None
    assert 0.0 <= stats.recent_postings_share_pct <= 100.0
    assert len(stats.top_employers) <= 10
    assert sum(e.posting_count for e in stats.top_employers) <= stats.analysed_postings_count
    assert result.truncated_description_count >= 40
    assert result.truncated_description_pct >= 90.0


def test_demand_stats_with_cached_austin_fixture() -> None:
    api_total, postings = _load_cached_fixture(
        "us_software_engineer_austin.json",
        country="us",
        query="Software Engineer",
        location="Austin",
    )
    dedup = deduplicate_postings(postings)
    result = compute_demand_stats(
        dedup.deduped_postings,
        api_total_count=api_total,
        raw_retrieved_count=len(dedup.raw_postings),
        duplicates_removed_count=dedup.duplicates_removed_count,
    )

    assert result.demand_stats.analysed_postings_count == len(dedup.deduped_postings)
    assert result.demand_stats.top_employers[0].posting_count >= result.demand_stats.top_employers[-1].posting_count


def test_demand_stats_handles_cached_zero_posting_indore_fixture_cleanly() -> None:
    api_total, postings = _load_cached_fixture(
        "in_rust_developer_indore.json",
        country="in",
        query="Rust Developer",
        location="Indore",
    )
    result = compute_demand_stats(
        postings,
        api_total_count=api_total,
        raw_retrieved_count=0,
    )

    stats = result.demand_stats
    assert stats.analysed_postings_count == 0
    assert stats.raw_retrieved_count == 0
    assert stats.oldest_posting_at is None
    assert stats.newest_posting_at is None
    assert stats.recent_postings_share_pct is None
    assert stats.top_employers == []
    assert stats.missing_company_count == 0
    assert result.truncated_description_count == 0
    assert result.truncated_description_pct == 0.0


def test_employer_normalization_tie_breaking_and_missing_placeholders() -> None:
    now = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
    postings = [
        {"posting_id": "1", "company": "Beta Labs", "created_at": now.isoformat(), "description_truncated": False},
        {"posting_id": "2", "company": "  alpha   corp ", "created_at": now.isoformat(), "description_truncated": True},
        {"posting_id": "3", "company": "Alpha Corp", "created_at": (now - timedelta(days=5)).isoformat(), "description_truncated": True},
        {"posting_id": "4", "company": "beta labs", "created_at": (now - timedelta(days=45)).isoformat(), "description_truncated": False},
        {"posting_id": "5", "company": "Unknown", "created_at": None, "description_truncated": False},
        {"posting_id": "6", "company": "  ", "created_at": "bad-date", "description_truncated": False},
    ]

    result = compute_demand_stats(
        postings,
        recency_window_days=30,
        reference_time=now,
        top_n_employers=5,
    )
    stats = result.demand_stats

    assert stats.analysed_postings_count == 6
    assert stats.missing_company_count == 2
    assert [(e.employer, e.posting_count) for e in stats.top_employers] == [
        ("Alpha Corp", 2),
        ("Beta Labs", 2),
    ]
    assert stats.top_employers[0].share_pct == pytest.approx(33.33, abs=0.01)
    assert stats.oldest_posting_at == now - timedelta(days=45)
    assert stats.newest_posting_at == now
    # 3 of 6 analysed postings fall inside 30-day window (posting 1, 2, 3)
    assert stats.recent_postings_share_pct == pytest.approx(50.0, abs=0.01)
    assert compute_truncation_metrics(postings) == (2, 33.33)


def test_missing_dates_yield_none_timestamps_and_recency() -> None:
    postings = [
        {"posting_id": "1", "company": "Acme", "created_at": None},
        {"posting_id": "2", "company": "Acme", "created_at": "invalid"},
    ]
    result = compute_demand_stats(postings)
    assert result.demand_stats.oldest_posting_at is None
    assert result.demand_stats.newest_posting_at is None
    assert result.demand_stats.recent_postings_share_pct is None


def test_demand_stats_rejects_invalid_arguments() -> None:
    with pytest.raises(ValueError, match="top_n_employers"):
        compute_demand_stats([], top_n_employers=0)
    with pytest.raises(ValueError, match="recency_window_days"):
        compute_demand_stats([], recency_window_days=0)
    with pytest.raises(ValueError, match="Removal counts"):
        compute_demand_stats([], duplicates_removed_count=-1)


def test_task64_demand_recency_none_top10_cap_casing_tiebreak_datetimes_and_errors() -> None:
    now = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
    ist = timezone(timedelta(hours=5, minutes=30))

    # 12 employers + majority casing variant tie-break ("Acme Corp" x2 vs "ACME CORP" x1)
    # + naive datetime and non-UTC aware datetime objects
    postings = [
        {"posting_id": "a1", "company": "Acme Corp", "created_at": datetime(2026, 12, 12, 10, 0, 0)},
        {"posting_id": "a2", "company": "Acme Corp", "created_at": datetime(2026, 12, 12, 11, 0, 0, tzinfo=ist)},
        {"posting_id": "a3", "company": "ACME CORP", "created_at": now},
        *[
            {"posting_id": f"e{i:02d}", "company": f"Employer {i:02d}", "created_at": now}
            for i in range(1, 12)
        ],
    ]

    res_none_window = compute_demand_stats(postings, recency_window_days=None)
    stats = res_none_window.demand_stats
    assert stats.recent_postings_share_pct is None
    assert len(stats.top_employers) == 10
    assert stats.top_employers[0].employer == "Acme Corp"
    assert stats.top_employers[0].posting_count == 3
    assert stats.oldest_posting_at == datetime(2026, 12, 12, 5, 30, 0, tzinfo=timezone.utc)
    assert stats.newest_posting_at == now

    with pytest.raises(ValueError, match="api_total_count"):
        compute_demand_stats([], api_total_count=-1)
    with pytest.raises(ValueError, match="raw_retrieved_count"):
        compute_demand_stats([], raw_retrieved_count=-5)

