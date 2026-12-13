"""Unit and Phase-5 graph tests for Task 48 compensation analytics and analytics_node."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from talent_scout.graph import build_thread_config, compile_graph
from talent_scout.nodes.analytics import analytics_node
from talent_scout.schemas.analytics import CompensationStats
from talent_scout.schemas.search import SearchPlan
from talent_scout.schemas.skills import BatchSkillExtraction, PostingSkillExtraction
from talent_scout.schemas.state import create_initial_state
from talent_scout.services.compensation import (
    aggregate_compensation,
    analyze_compensation,
    linear_percentile,
    normalize_posting_salary,
)
from talent_scout.services.dedup import deduplicate_postings
from talent_scout.tools.adzuna_client import parse_adzuna_search_response

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ADZUNA_CACHE = PROJECT_ROOT / "tests" / "fixtures" / "adzuna"


def _load_fixture_deduped(filename: str, *, country: str, query: str, location: str) -> list:
    payload = json.loads((ADZUNA_CACHE / filename).read_text(encoding="utf-8"))
    plan = SearchPlan(primary_query=query, country_code=country, location_filter=location)
    parsed = parse_adzuna_search_response(payload, plan=plan, retrieval_key=filename)
    return deduplicate_postings(parsed.postings).deduped_postings


def test_d06_linear_percentile_handles_empty_single_odd_even_duplicates_and_bounds() -> None:
    assert linear_percentile([], 50.0) is None
    assert linear_percentile([42000.0], 25.0) == 42000.0
    assert linear_percentile([42000.0], 50.0) == 42000.0
    assert linear_percentile([42000.0], 75.0) == 42000.0

    # Even n=2
    assert linear_percentile([10.0, 20.0], 0.0) == 10.0
    assert linear_percentile([10.0, 20.0], 25.0) == 12.5
    assert linear_percentile([10.0, 20.0], 50.0) == 15.0
    assert linear_percentile([10.0, 20.0], 75.0) == 17.5
    assert linear_percentile([10.0, 20.0], 100.0) == 20.0

    # Odd n=5 (unsorted input verifies safe copy-sort)
    sample_odd = [50.0, 10.0, 40.0, 20.0, 30.0]
    assert linear_percentile(sample_odd, 25.0) == 20.0
    assert linear_percentile(sample_odd, 50.0) == 30.0
    assert linear_percentile(sample_odd, 75.0) == 40.0

    # Duplicate values
    dups = [100.0, 100.0, 100.0, 200.0]
    assert linear_percentile(dups, 25.0) == 100.0
    assert linear_percentile(dups, 50.0) == 100.0
    assert linear_percentile(dups, 75.0) == 125.0

    with pytest.raises(ValueError, match="Percentile"):
        linear_percentile([10.0], -1.0)
    with pytest.raises(ValueError, match="Percentile"):
        linear_percentile([10.0], 101.0)


def test_d05_excludes_single_bound_salaries_from_percentiles_while_counting_availability() -> None:
    postings = [
        {
            "posting_id": "p-closed-1",
            "salary_min": 600000,
            "salary_max": 800000,
            "salary_is_predicted": False,
            "salary_currency": "INR",
            "salary_period": "annual",
        },
        {
            "posting_id": "p-closed-2",
            "salary_min": 1000000,
            "salary_max": 1200000,
            "salary_is_predicted": False,
            "salary_currency": "INR",
            "salary_period": "annual",
        },
        {
            "posting_id": "p-min-only",
            "salary_min": 900000,
            "salary_max": None,
            "salary_is_predicted": False,
            "salary_currency": "INR",
            "salary_period": "annual",
        },
        {
            "posting_id": "p-max-only",
            "salary_min": None,
            "salary_max": 2000000,
            "salary_is_predicted": False,
            "salary_currency": "INR",
            "salary_period": "annual",
        },
    ]

    result = analyze_compensation(postings, reporting_currency="INR")
    stats = result.compensation_stats

    assert stats.total_postings_analysed == 4
    assert stats.salary_available_count == 4
    assert stats.disclosed_salary_count == 4
    assert result.single_bound_excluded_count == 2
    assert result.verified_signal_bearing_count == 2
    # Midpoints of closed ranges ONLY: 700,000 and 1,100,000
    assert stats.median_salary == 900000.0
    assert stats.p25_salary == 800000.0
    assert stats.p75_salary == 1000000.0
    assert "2 single-bound" in stats.salary_basis_note


def test_d10_excludes_predicted_and_unknown_classification_from_primary_stats() -> None:
    postings = [
        {
            "posting_id": "disclosed-1",
            "salary_min": 100000,
            "salary_max": 120000,
            "salary_is_predicted": False,
            "inferred_currency": "USD",
            "salary_period": "annual",
        },
        {
            "posting_id": "predicted-1",
            "salary_min": 300000,
            "salary_max": 400000,
            "salary_is_predicted": True,
            "inferred_currency": "USD",
            "salary_period": "annual",
        },
        {
            "posting_id": "unknown-cls-1",
            "salary_min": 500000,
            "salary_max": 600000,
            "salary_is_predicted": None,
            "inferred_currency": "USD",
            "salary_period": "annual",
        },
        {
            "posting_id": "no-sal-1",
            "salary_min": None,
            "salary_max": None,
            "salary_is_predicted": None,
            "inferred_currency": "USD",
            "salary_period": "unknown",
        },
    ]

    result = analyze_compensation(postings)
    stats = result.compensation_stats

    assert stats.reporting_currency == "USD"
    assert stats.salary_period == "annual"
    assert stats.total_postings_analysed == 4
    assert stats.salary_available_count == 3
    assert stats.disclosed_salary_count == 1
    assert stats.predicted_salary_count == 1
    assert stats.unknown_classification_salary_count == 1
    assert stats.disclosure_pct == 25.0
    assert stats.predicted_share_pct == 25.0
    # Strict disclosed-only midpoint (110,000), unaffected by 350k predicted or 550k unknown
    assert stats.median_salary == 110000.0
    assert stats.p25_salary == 110000.0
    assert stats.p75_salary == 110000.0


def test_d01_period_conversions_and_unknown_period_exclusion() -> None:
    postings = [
        {
            "posting_id": "hr",
            "salary_min": 50,
            "salary_max": 50,
            "salary_is_predicted": False,
            "salary_currency": "USD",
            "salary_period": "hourly",  # 50 * 2080 = 104,000
        },
        {
            "posting_id": "day",
            "salary_min": 400,
            "salary_max": 400,
            "salary_is_predicted": False,
            "salary_currency": "USD",
            "salary_period": "daily",  # 400 * 260 = 104,000
        },
        {
            "posting_id": "wk",
            "salary_min": 2000,
            "salary_max": 2000,
            "salary_is_predicted": False,
            "salary_currency": "USD",
            "salary_period": "weekly",  # 2000 * 52 = 104,000
        },
        {
            "posting_id": "mo",
            "salary_min": 10000,
            "salary_max": 10000,
            "salary_is_predicted": False,
            "salary_currency": "USD",
            "salary_period": "monthly",  # 10000 * 12 = 120,000
        },
        {
            "posting_id": "yr",
            "salary_min": 120000,
            "salary_max": 120000,
            "salary_is_predicted": False,
            "salary_currency": "USD",
            "salary_period": "annual",  # 120,000
        },
        {
            "posting_id": "unk",
            "salary_min": 90000,
            "salary_max": 100000,
            "salary_is_predicted": False,
            "salary_currency": "USD",
            "salary_period": "unknown",
        },
    ]

    annual_res = analyze_compensation(postings, reporting_currency="USD", target_period="annual")
    assert annual_res.verified_signal_bearing_count == 5
    assert annual_res.compensation_stats.unknown_period_excluded_count == 1
    assert annual_res.compensation_stats.median_salary == 104000.0
    assert annual_res.compensation_stats.p25_salary == 104000.0
    assert annual_res.compensation_stats.p75_salary == 120000.0

    monthly_res = analyze_compensation(postings, reporting_currency="USD", target_period="monthly")
    assert monthly_res.compensation_stats.salary_period == "monthly"
    assert monthly_res.compensation_stats.median_salary == pytest.approx(104000.0 / 12.0, abs=0.02)

    hourly_res = analyze_compensation(postings, reporting_currency="USD", target_period="hourly")
    assert hourly_res.compensation_stats.salary_period == "hourly"
    assert hourly_res.compensation_stats.median_salary == 50.0


def test_d02_currency_precedence_conflict_warning_and_mismatch_disclosure() -> None:
    conflict = normalize_posting_salary(
        posting_id="p-conflict",
        salary_min=100000,
        salary_max=120000,
        salary_is_predicted=False,
        salary_currency="GBP",
        inferred_currency="USD",
        salary_period="annual",
    )
    assert conflict.effective_currency == "GBP"
    assert conflict.currency_provenance == "explicit"
    assert any("Currency metadata conflict" in w for w in conflict.warnings)

    bad_iso = normalize_posting_salary(
        posting_id="p-bad-iso",
        salary_min=100000,
        salary_max=120000,
        salary_is_predicted=False,
        salary_currency="XYZ",
        inferred_currency="USD",
        salary_period="annual",
    )
    assert bad_iso.effective_currency is None
    assert any("Invalid explicit salary_currency" in w for w in bad_iso.warnings)

    usd = normalize_posting_salary("p-usd", 100000, 100000, False, "USD", None, "annual")
    gbp = normalize_posting_salary("p-gbp", 80000, 80000, False, "GBP", None, "annual")

    # Without reporting_currency: multiple distinct currencies must NOT be pooled.
    pooled_guard = aggregate_compensation([usd, gbp], total_postings_analysed=2)
    assert pooled_guard.compensation_stats.median_salary is None
    assert pooled_guard.currency_mismatch_excluded_count == 2
    assert "currency_mismatch_excluded=2" in pooled_guard.compensation_stats.salary_basis_note

    # With reporting_currency="USD": GBP excluded and disclosed cleanly.
    scoped = aggregate_compensation([usd, gbp], total_postings_analysed=2, reporting_currency="USD")
    assert scoped.compensation_stats.reporting_currency == "USD"
    assert scoped.compensation_stats.median_salary == 100000.0
    assert scoped.currency_mismatch_excluded_count == 1
    assert "currency_mismatch_excluded=1 [GBP]" in scoped.compensation_stats.salary_basis_note


def test_rejects_bool_nan_inf_non_positive_and_inverted_bounds() -> None:
    invalid_cases = [
        normalize_posting_salary("b-bool", True, 100, False, "USD", None, "annual"),
        normalize_posting_salary("b-nan", float("nan"), 100, False, "USD", None, "annual"),
        normalize_posting_salary("b-inf", 100, float("inf"), False, "USD", None, "annual"),
        normalize_posting_salary("b-zero", 0, 100, False, "USD", None, "annual"),
        normalize_posting_salary("b-neg", -50, 100, False, "USD", None, "annual"),
        normalize_posting_salary("b-inv", 200000, 100000, False, "USD", None, "annual"),
    ]
    for rec in invalid_cases:
        assert rec.salary_available is False
        assert rec.normalized_value is None

    agg = aggregate_compensation(invalid_cases, total_postings_analysed=len(invalid_cases))
    assert agg.compensation_stats.salary_available_count == 0
    assert agg.compensation_stats.median_salary is None


def test_cached_bangalore_and_austin_fixtures_produce_verified_compensation_stats() -> None:
    bangalore = _load_fixture_deduped(
        "in_data_analyst_bangalore.json",
        country="in",
        query="Data Analyst",
        location="Bangalore",
    )
    blore_comp = analyze_compensation(bangalore).compensation_stats
    assert blore_comp.total_postings_analysed == 44
    # Raw Adzuna India listings omit salary_period, so all 18 disclosed salaries are
    # faithfully preserved in disclosed_salary_count/disclosure_pct and excluded via unknown_period.
    assert blore_comp.disclosed_salary_count == 18
    assert blore_comp.unknown_period_excluded_count == 18
    assert blore_comp.disclosure_pct == pytest.approx(40.91, abs=0.01)
    assert blore_comp.salary_period == "unknown"
    assert blore_comp.median_salary is None
    assert "unknown_period_excluded=18" in blore_comp.salary_basis_note

    austin = _load_fixture_deduped(
        "us_software_engineer_austin.json",
        country="us",
        query="Software Engineer",
        location="Austin",
    )
    austin_comp = analyze_compensation(austin).compensation_stats
    assert austin_comp.total_postings_analysed == len(austin)
    assert austin_comp.predicted_salary_count > 0
    assert austin_comp.predicted_share_pct > 50.0
    assert austin_comp.unknown_period_excluded_count == austin_comp.salary_available_count


def test_analytics_node_handles_zero_postings_and_empty_safely() -> None:
    zero_state = create_initial_state({"analysis_mode": "degraded_zero", "filtered_postings": []})
    updates = analytics_node(zero_state)

    comp = CompensationStats.model_validate(updates["compensation_stats"])
    assert comp.total_postings_analysed == 0
    assert comp.disclosure_pct == 0.0
    assert comp.predicted_share_pct == 0.0
    assert comp.median_salary is None
    assert updates["normalized_skill_counts"] == []
    assert updates["normalized_soft_skill_counts"] == []


def test_full_phase5_graph_executes_skill_extraction_normalization_demand_and_compensation() -> None:
    def _mock_job_fetcher(_state: Any) -> dict[str, object]:
        postings = [
            {
                "posting_id": f"ph5-{idx}",
                "source": "adzuna",
                "title": "Data Analyst",
                "company": f"Analytics Corp {idx}",
                "location_display": "Bengaluru",
                "description": f"Requires Python, PowerBI, SQL, and Communication ({idx})",
                "description_truncated": idx % 2 == 0,
                "salary_min": 800000 + (idx * 25000),
                "salary_max": 1000000 + (idx * 25000),
                "salary_is_predicted": idx % 4 == 0,
                "inferred_currency": "INR",
                "salary_period": "annual",
                "created_at": "2026-12-10T10:00:00+00:00",
            }
            for idx in range(1, 13)
        ]
        return {
            "current_stage": "job_fetcher",
            "api_total_count": 250,
            "api_requests_made": 1,
            "raw_retrieval_batches": {"r0_data_analyst_bengaluru": postings},
        }

    class _FakeLLM:
        def with_structured_output(self, schema: Any, *, include_raw: bool = False) -> Any:
            assert schema is BatchSkillExtraction
            assert include_raw is True

            class _Runner:
                def invoke(self, messages: list[Any]) -> dict[str, Any]:
                    rows = json.loads(messages[1].content.split(":\n", 1)[1])
                    items = [
                        PostingSkillExtraction(
                            posting_id=r["posting_id"],
                            raw_skills=["Python", "python3", "PowerBI", "SQL", "Communication", "TF"],
                            extraction_status="ok",
                        )
                        for r in rows
                    ]
                    return {"raw": None, "parsed": BatchSkillExtraction(items=items), "parsing_error": None}

            return _Runner()

    graph = compile_graph(
        job_fetcher=_mock_job_fetcher,
        skill_extractor_llm=_FakeLLM(),
    )
    config = build_thread_config("phase5-e2e-thread")
    initial = create_initial_state(
        {"raw_request": {"role": "Data Analyst", "location": "Bengaluru"}}
    )
    final_state = graph.invoke(initial, config=config)

    # Skills (Task 46)
    tech_by_name = {s["skill_name"]: s for s in final_state["normalized_skill_counts"]}
    soft_by_name = {s["skill_name"]: s for s in final_state["normalized_soft_skill_counts"]}
    assert set(tech_by_name) == {"Python", "Power BI", "SQL"}
    assert set(soft_by_name) == {"Communication"}
    assert tech_by_name["Python"]["posting_count"] == 12
    assert tech_by_name["Python"]["merged_variants"] == ["Python", "python3"]

    # Demand (Task 47)
    demand = final_state["demand_stats"]
    assert demand["api_total_count"] == 250
    assert demand["analysed_postings_count"] == 12
    assert final_state["truncated_description_count"] == 6
    assert final_state["truncated_description_pct"] == 50.0

    # Compensation (Task 48 - excludes 3 predicted postings out of 12)
    comp = CompensationStats.model_validate(final_state["compensation_stats"])
    assert comp.total_postings_analysed == 12
    assert comp.disclosed_salary_count == 9
    assert comp.predicted_salary_count == 3
    assert comp.reporting_currency == "INR"
    assert comp.median_salary is not None


def test_task61_all_periods_invalid_bounds_invalid_fx_and_mixed_currency_isolation() -> None:
    import math

    # Period conversions to annual: hourly (*2080), daily (*260), weekly (*52), monthly (*12), annual (*1)
    assert normalize_posting_salary("h", 40, 60, False, "USD", None, "hourly").normalized_value == 104000.0
    assert normalize_posting_salary("d", 300, 500, False, "USD", None, "daily").normalized_value == 104000.0
    assert normalize_posting_salary("w", 1500, 2500, False, "USD", None, "weekly").normalized_value == 104000.0
    assert normalize_posting_salary("m", 8000, 10000, False, "USD", None, "monthly").normalized_value == 108000.0
    assert normalize_posting_salary("a", 100000, 120000, False, "USD", None, "annual").normalized_value == 110000.0

    # Unknown period preserved in dataset but excluded from normalized benchmark
    unk_period = normalize_posting_salary("u", 100000, 120000, False, "USD", None, "unknown")
    assert unk_period.salary_available is True
    assert unk_period.normalized_value is None
    assert unk_period.exclusion_reason == "unknown_salary_period"

    # Zero, negative, NaN, inf, inverted bounds, and invalid FX codes rejected cleanly
    for bad_id, s_min, s_max in (
        ("zero", 0, 100000),
        ("neg", -5000, 100000),
        ("nan", float("nan"), 100000),
        ("inf", 80000, float("inf")),
        ("inv", 150000, 90000),
    ):
        res_bad = normalize_posting_salary(bad_id, s_min, s_max, False, "USD", None, "annual")
        assert res_bad.salary_available is False
        assert res_bad.normalized_value is None
        assert res_bad.warnings

    bad_fx = normalize_posting_salary("fx", 100000, 120000, False, "ZZZ", "USD", "annual")
    assert bad_fx.effective_currency is None
    assert bad_fx.currency_provenance == "unknown"
    assert any("Invalid explicit salary_currency" in w for w in bad_fx.warnings)

    # Mixed currencies with no explicit reporting_currency refuse cross-currency pooling
    mixed = analyze_compensation(
        [
            {"posting_id": "usd-1", "salary_min": 100000, "salary_max": 120000, "salary_is_predicted": False, "salary_currency": "USD", "salary_period": "annual"},
            {"posting_id": "inr-1", "salary_min": 1000000, "salary_max": 1200000, "salary_is_predicted": False, "salary_currency": "INR", "salary_period": "annual"},
        ],
        reporting_currency=None,
    )
    assert mixed.compensation_stats.median_salary is None
    assert mixed.currency_mismatch_excluded_count == 2
    assert any("cross-currency pooling" in w for w in mixed.warnings)
    assert math.isclose(mixed.compensation_stats.disclosure_pct, 100.0)


def test_task64_target_period_monthly_hourly_missing_currency_and_validation_errors() -> None:
    # Target periods: monthly & hourly conversion from annual disclosed closed ranges
    # Midpoint $124,800/yr -> $10,400/mo, $60/hr
    annual_posting = [
        {
            "posting_id": "t-1",
            "salary_min": 104000,
            "salary_max": 145600,
            "salary_is_predicted": False,
            "salary_currency": "USD",
            "salary_period": "annual",
        }
    ]
    monthly = analyze_compensation(annual_posting, reporting_currency="USD", target_period="monthly")
    assert monthly.compensation_stats.salary_period == "monthly"
    assert monthly.compensation_stats.median_salary == 10400.0

    hourly = analyze_compensation(annual_posting, reporting_currency="USD", target_period="hourly")
    assert hourly.compensation_stats.salary_period == "hourly"
    assert hourly.compensation_stats.median_salary == 60.0

    # Disclosed closed-range record missing both salary_currency and inferred_currency
    missing_cur = analyze_compensation(
        [
            {
                "posting_id": "no-fx",
                "salary_min": 100000,
                "salary_max": 120000,
                "salary_is_predicted": False,
                "salary_period": "annual",
            }
        ]
    )
    assert missing_cur.compensation_stats.median_salary is None
    assert missing_cur.currency_mismatch_excluded_count == 1
    assert any("without resolved currency" in w for w in missing_cur.warnings)

    # Validation guards
    with pytest.raises(ValueError, match="Unsupported target_period"):
        normalize_posting_salary("x", 10, 20, False, "USD", None, "annual", target_period="weekly")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="Invalid reporting_currency"):
        aggregate_compensation([], total_postings_analysed=0, reporting_currency="XYZ")
    with pytest.raises(ValueError, match="total_postings_analysed"):
        aggregate_compensation([], total_postings_analysed=-1)


