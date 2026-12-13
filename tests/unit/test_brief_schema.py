"""Comprehensive Pydantic validation tests for Task 49 TalentMarketBrief schemas."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json

from pydantic import ValidationError
import pytest

from talent_scout.schemas.analytics import (
    CompensationStats,
    DemandStats,
    EmployerCount,
    NormalizedSkillFrequency,
)
from talent_scout.schemas.brief import (
    DEFAULT_ADZUNA_ATTRIBUTION,
    INSUFFICIENT_DISCLOSED_SALARY_TEXT,
    ConfidenceFactors,
    EvidenceReference,
    HiringRecommendations,
    MarketInsight,
    RunNotes,
    SearchExpansion,
    TalentMarketBrief,
)
from talent_scout.schemas.posting import PostingRecord


def _valid_brief_payload() -> dict:
    return {
        "role": "Data Analyst",
        "location": "Bangalore",
        "generated_at": "2026-12-13T03:20:00Z",
        "analysis_mode": "normal",
        "overall_confidence": "MEDIUM",
        "summary": (
            "Active demand for Data Analysts in Bangalore spans 42 relevant postings. "
            "Employer-disclosed INR pay centers near 1,000,000 annually with strong SQL demand."
        ),
        "demand_and_volume": DemandStats(
            api_total_count=500,
            raw_retrieved_count=50,
            duplicates_removed_count=5,
            irrelevant_removed_count=3,
            analysed_postings_count=42,
            oldest_posting_at=datetime(2026, 11, 10, 8, 0, tzinfo=timezone.utc),
            newest_posting_at=datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc),
            recent_postings_share_pct=85.7,
            top_employers=[EmployerCount(employer="FinTech Labs", posting_count=4, share_pct=9.52)],
            missing_company_count=1,
        ),
        "compensation": CompensationStats(
            reporting_currency="INR",
            salary_period="annual",
            total_postings_analysed=42,
            salary_available_count=20,
            disclosed_salary_count=20,
            predicted_salary_count=0,
            unknown_classification_salary_count=0,
            unknown_period_excluded_count=0,
            disclosure_pct=47.62,
            predicted_share_pct=0.0,
            median_salary=1000000.0,
            p25_salary=800000.0,
            p75_salary=1350000.0,
            salary_basis_note="Computed strictly from 20 closed-range employer-disclosed INR records.",
        ),
        "skills": [
            NormalizedSkillFrequency(
                skill_name="SQL",
                merged_variants=["sql", "SQL"],
                posting_count=30,
                posting_share_pct=71.43,
            ),
            NormalizedSkillFrequency(
                skill_name="Power BI",
                merged_variants=["PowerBI", "Power BI"],
                posting_count=18,
                posting_share_pct=42.86,
            ),
            NormalizedSkillFrequency(
                skill_name="Python",
                merged_variants=["Python"],
                posting_count=15,
                posting_share_pct=35.71,
            ),
        ],
        "soft_skills": [
            NormalizedSkillFrequency(
                skill_name="Communication",
                merged_variants=["communication skills", "stakeholder comms"],
                posting_count=12,
                posting_share_pct=28.57,
            )
        ],
        "insights": [
            MarketInsight(
                finding="SQL is the dominant technical requirement across analysed postings.",
                confidence="MEDIUM",
                supporting_postings_count=30,
                evidence_references=[
                    EvidenceReference(
                        posting_id="p-1001",
                        title="Data Analyst",
                        company="FinTech Labs",
                        redirect_url="https://www.adzuna.in/details/1001",
                    )
                ],
            )
        ],
        "recommendations": HiringRecommendations(
            suggested_job_title="Data Analyst",
            recommended_salary_band="INR 800,000 - 1,350,000 per year",
            skills_to_emphasize=["SQL", "Power BI", "Python"],
        ),
        "hiring_outlook": "COMPETITIVE",
        "hiring_outlook_justification": (
            "Multiple employers are competing for overlapping SQL and BI capabilities across 42 postings."
        ),
        "run_notes": RunNotes(
            questions_asked=[],
            user_answers={},
            postings_analysed_summary="API total: 500; fetched: 50; dedup removed: 5; filtered removed: 3; analysed: 42.",
            search_expansions=[
                SearchExpansion(
                    attempt=0,
                    query="Data Analyst",
                    location_filter="Bangalore",
                    results_returned=50,
                )
            ],
            assumptions=["Inferred reporting currency INR from country='in'."],
            data_limitations=["Job descriptions frequently truncated at ~500 characters."],
            data_source_attribution=DEFAULT_ADZUNA_ATTRIBUTION,
        ),
    }


def test_valid_brief_round_trips_to_json_with_utc_timestamp() -> None:
    brief = TalentMarketBrief.model_validate(_valid_brief_payload())
    assert brief.generated_at.tzinfo == timezone.utc
    assert len(brief.soft_skills) == 1
    assert brief.soft_skills[0].skill_name == "Communication"

    raw_json = brief.model_dump_json(indent=2)
    decoded = json.loads(raw_json)
    assert decoded["hiring_outlook"] == "COMPETITIVE"
    assert decoded["recommendations"]["skills_to_emphasize"] == ["SQL", "Power BI", "Python"]


def test_extra_keys_forbidden_and_literals_strictly_enforced() -> None:
    payload = _valid_brief_payload()
    payload["unexpected_extra_field"] = "hallucinated"
    with pytest.raises(ValidationError):
        TalentMarketBrief.model_validate(payload)

    payload2 = _valid_brief_payload()
    payload2["hiring_outlook"] = "VERY HARD"
    with pytest.raises(ValidationError):
        TalentMarketBrief.model_validate(payload2)

    payload3 = _valid_brief_payload()
    payload3["overall_confidence"] = "SUPER_HIGH"
    with pytest.raises(ValidationError):
        TalentMarketBrief.model_validate(payload3)


def test_d14_enforces_max_5_skills_and_rejects_soft_or_ungrounded_skills() -> None:
    with pytest.raises(ValidationError, match="at most 5|maximum of 5"):
        HiringRecommendations(
            suggested_job_title="Data Analyst",
            recommended_salary_band="INR 800,000 - 1,350,000 per year",
            skills_to_emphasize=["SQL", "Python", "Power BI", "Tableau", "Excel", "AWS"],
        )

    payload_soft = _valid_brief_payload()
    payload_soft["recommendations"] = HiringRecommendations(
        suggested_job_title="Data Analyst",
        recommended_salary_band="INR 800,000 - 1,350,000 per year",
        skills_to_emphasize=["SQL", "Communication"],
    )
    with pytest.raises(ValidationError, match="D-03"):
        TalentMarketBrief.model_validate(payload_soft)

    payload_invented = _valid_brief_payload()
    payload_invented["recommendations"] = HiringRecommendations(
        suggested_job_title="Data Analyst",
        recommended_salary_band="INR 800,000 - 1,350,000 per year",
        skills_to_emphasize=["Kubernetes"],
    )
    with pytest.raises(ValidationError, match="D-14"):
        TalentMarketBrief.model_validate(payload_invented)


def test_evidence_references_required_when_supporting_count_positive() -> None:
    with pytest.raises(ValidationError, match="evidence_references must be non-empty"):
        MarketInsight(
            finding="SQL appears frequently.",
            confidence="MEDIUM",
            supporting_postings_count=15,
            evidence_references=[],
        )

    payload = _valid_brief_payload()
    payload["insights"] = [
        MarketInsight(
            finding="Claim exceeds analysed sample.",
            confidence="LOW",
            supporting_postings_count=43,  # > 42
            evidence_references=[EvidenceReference(posting_id="p-1", title="Data Analyst")],
        )
    ]
    with pytest.raises(ValidationError, match="exceed analysed_postings_count"):
        TalentMarketBrief.model_validate(payload)


def test_single_line_outlook_justification_and_redirect_url_validation() -> None:
    with pytest.raises(ValidationError, match="Invalid redirect_url"):
        EvidenceReference(posting_id="p-1", title="Data Analyst", redirect_url="ftp://bad-url")

    payload = _valid_brief_payload()
    payload["hiring_outlook_justification"] = "Line 1\nLine 2"
    with pytest.raises(ValidationError, match="single line"):
        TalentMarketBrief.model_validate(payload)


def test_degraded_zero_brief_validates_honestly_without_fabricated_data() -> None:
    zero_brief = TalentMarketBrief(
        role="Rust Developer",
        location="Indore",
        generated_at=datetime(2026, 12, 13, 3, 20, tzinfo=timezone.utc),
        analysis_mode="degraded_zero",
        overall_confidence="LOW",
        summary=(
            "Zero relevant postings were retrieved for Rust Developer in Indore after maximum "
            "search broadening attempts. Quantitative benchmarks cannot be established."
        ),
        demand_and_volume=DemandStats(
            api_total_count=0,
            raw_retrieved_count=0,
            analysed_postings_count=0,
        ),
        compensation=CompensationStats(
            total_postings_analysed=0,
            salary_period="unknown",
            salary_basis_note=INSUFFICIENT_DISCLOSED_SALARY_TEXT,
        ),
        skills=[],
        soft_skills=[],
        insights=[
            MarketInsight(
                finding="No active relevant Rust Developer listings were returned after 2 broadening retries.",
                confidence="LOW",
                supporting_postings_count=0,
                evidence_references=[],
            )
        ],
        recommendations=HiringRecommendations(
            suggested_job_title="Rust Developer",
            recommended_salary_band=INSUFFICIENT_DISCLOSED_SALARY_TEXT,
            skills_to_emphasize=[],
        ),
        hiring_outlook="COMPETITIVE",
        hiring_outlook_justification=(
            "Zero relevant postings retrieved after broadening retries; insufficient evidence to assess market supply (LOW confidence)."
        ),
        run_notes=RunNotes(
            questions_asked=[],
            user_answers={},
            postings_analysed_summary="API total: 0; fetched: 0; analysed: 0.",
            search_expansions=[
                SearchExpansion(attempt=0, query="Rust Developer", location_filter="Indore", results_returned=0),
                SearchExpansion(attempt=1, query="Rust", location_filter="Indore", strategy="title_relax", reason="zero_results", results_returned=0),
            ],
            assumptions=[],
            data_limitations=["Zero relevant postings returned in Indore after broadening retries."],
            data_source_attribution=DEFAULT_ADZUNA_ATTRIBUTION,
        ),
    )
    assert zero_brief.overall_confidence == "LOW"
    assert zero_brief.insights[0].evidence_references == []

    # degraded_sparse with HIGH confidence must be rejected
    sparse = _valid_brief_payload()
    sparse["analysis_mode"] = "degraded_sparse"
    sparse["overall_confidence"] = "HIGH"
    with pytest.raises(ValidationError, match="overall_confidence must be 'LOW'"):
        TalentMarketBrief.model_validate(sparse)


def test_confidence_factors_contract() -> None:
    cf = ConfidenceFactors(
        evidence_quantity=42,
        salary_disclosure_pct=47.62,
        description_truncated_pct=94.0,
        consistency_note="Compensation IQR/median=0.55 (moderate); >=90% snippet truncation.",
        recommended_baseline_confidence="LOW",
    )
    assert cf.evidence_quantity == 42
    with pytest.raises(ValidationError):
        ConfidenceFactors(
            evidence_quantity=10,
            salary_disclosure_pct=0.0,
            description_truncated_pct=0.0,
            consistency_note="   ",
        )


def test_task64_analytics_run_notes_search_expansion_and_posting_datetime_contracts() -> None:
    # CompensationStats quartile order and available > total invariants
    with pytest.raises(ValidationError, match="p25_salary cannot exceed median_salary"):
        CompensationStats(
            total_postings_analysed=10,
            p25_salary=150000.0,
            median_salary=100000.0,
            p75_salary=200000.0,
            salary_basis_note="Invalid order",
        )
    with pytest.raises(ValidationError, match="median_salary cannot exceed p75_salary"):
        CompensationStats(
            total_postings_analysed=10,
            p25_salary=80000.0,
            median_salary=220000.0,
            p75_salary=200000.0,
            salary_basis_note="Invalid order",
        )
    with pytest.raises(ValidationError, match="salary_available_count cannot exceed"):
        CompensationStats(
            total_postings_analysed=5,
            salary_available_count=6,
            salary_basis_note="Invalid count",
        )

    # NormalizedSkillFrequency blank name & variant deduplication
    freq = NormalizedSkillFrequency(
        skill_name="  Python ",
        merged_variants=[" Python ", "python3", "Python", "   "],
        posting_count=3,
        posting_share_pct=30.0,
    )
    assert freq.skill_name == "Python"
    assert freq.merged_variants == ["Python", "python3"]
    with pytest.raises(ValidationError):
        NormalizedSkillFrequency(skill_name="   ", posting_count=1, posting_share_pct=10.0)

    # EmployerCount blank employer
    with pytest.raises(ValidationError):
        EmployerCount(employer="   ", posting_count=1, share_pct=10.0)

    # RunNotes empty attribution / summary
    notes = RunNotes(
        postings_analysed_summary="Analysed: 10.",
        data_source_attribution=DEFAULT_ADZUNA_ATTRIBUTION,
    )
    assert "Adzuna" in notes.data_source_attribution
    with pytest.raises(ValidationError):
        RunNotes(postings_analysed_summary="Analysed: 10.", data_source_attribution="   ")

    # SearchExpansion attempt bounds (0..2) and non-negative results_returned
    with pytest.raises(ValidationError):
        SearchExpansion(attempt=-1, query="data analyst", location_filter="Bengaluru", results_returned=0)
    with pytest.raises(ValidationError):
        SearchExpansion(attempt=3, query="data analyst", location_filter="Bengaluru", results_returned=0)
    with pytest.raises(ValidationError):
        SearchExpansion(attempt=0, query="data analyst", location_filter="Bengaluru", results_returned=-1)

    # PostingRecord naive and non-UTC timezone-aware datetimes normalize to UTC
    naive_rec = PostingRecord(
        posting_id="p-naive",
        title="Data Analyst",
        created_at=datetime(2026, 12, 13, 10, 30, 0),
    )
    assert naive_rec.created_at == datetime(2026, 12, 13, 10, 30, 0, tzinfo=timezone.utc)

    ist = timezone(timedelta(hours=5, minutes=30))
    aware_rec = PostingRecord(
        posting_id="p-ist",
        title="Data Analyst",
        created_at=datetime(2026, 12, 13, 10, 30, 0, tzinfo=ist),
    )
    assert aware_rec.created_at == datetime(2026, 12, 13, 5, 0, 0, tzinfo=timezone.utc)

