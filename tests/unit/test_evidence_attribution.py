"""Unit tests for Task 56 evidence traceability and Adzuna attribution enforcement."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from talent_scout.schemas.analytics import CompensationStats, DemandStats, NormalizedSkillFrequency
from talent_scout.schemas.brief import (
    DEFAULT_ADZUNA_ATTRIBUTION,
    INSUFFICIENT_DISCLOSED_SALARY_TEXT,
    EvidenceReference,
    HiringRecommendations,
    MarketInsight,
    RunNotes,
    TalentMarketBrief,
)
from talent_scout.services.evidence import (
    assert_brief_evidence_integrity,
    audit_and_enforce_brief_evidence,
    ensure_adzuna_attribution,
    sanitize_insight_evidence_references,
)


def _sample_filtered_postings() -> list[dict]:
    return [
        {
            "posting_id": "p-1",
            "title": "Data Analyst",
            "company": "FinTech Labs",
            "redirect_url": "https://www.adzuna.in/details/p-1",
        },
        {
            "posting_id": "p-2",
            "title": "BI Analyst",
            "company": "Retail Corp",
            "redirect_url": "https://www.adzuna.in/details/p-2",
        },
    ]


def test_sanitizes_fabricated_posting_ids_and_corrects_redirect_urls() -> None:
    filtered = _sample_filtered_postings()
    insights = [
        MarketInsight(
            finding="SQL demand observed across postings.",
            confidence="LOW",
            supporting_postings_count=10,  # exceeds len(filtered) == 2
            evidence_references=[
                EvidenceReference(
                    posting_id="hallucinated-999",
                    title="Fake Role",
                    redirect_url="https://example.com/fake",
                ),
                EvidenceReference(
                    posting_id="p-1",
                    title="Modified Title",
                    redirect_url="https://wrong-domain.example/p-1",
                ),
            ],
        )
    ]

    clean_insights, warnings, removed = sanitize_insight_evidence_references(insights, filtered)
    assert removed == 1
    assert len(clean_insights) == 1
    assert clean_insights[0].supporting_postings_count == 2
    assert len(clean_insights[0].evidence_references) == 1
    assert clean_insights[0].evidence_references[0].posting_id == "p-1"
    assert clean_insights[0].evidence_references[0].title == "Data Analyst"
    assert (
        clean_insights[0].evidence_references[0].redirect_url
        == "https://www.adzuna.in/details/p-1"
    )
    assert any("hallucinated-999" in w for w in warnings)
    assert any("mismatched redirect_url" in w for w in warnings)
    assert any("Clamped supporting_postings_count" in w for w in warnings)


def test_enforces_adzuna_attribution_and_recovers_missing_valid_references() -> None:
    filtered = _sample_filtered_postings()
    insights = [
        MarketInsight(
            finding="Hiring spans FinTech and Retail.",
            confidence="LOW",
            supporting_postings_count=2,
            evidence_references=[
                EvidenceReference(posting_id="ghost-id", title="Ghost")
            ],
        )
    ]
    bad_notes = RunNotes(
        postings_analysed_summary="Analysed: 2",
        data_source_attribution="Generic job board scraper",
    )

    fixed_notes, attr_warnings = ensure_adzuna_attribution(bad_notes)
    assert "Adzuna" in fixed_notes.data_source_attribution
    assert len(attr_warnings) == 1

    audit = audit_and_enforce_brief_evidence(
        insights=insights,
        run_notes=bad_notes,
        filtered_postings=filtered,
    )
    assert audit.insights[0].evidence_references[0].posting_id == "p-1"
    assert audit.run_notes.data_source_attribution == DEFAULT_ADZUNA_ATTRIBUTION
    assert any("fallback reference" in w for w in audit.warnings)


def test_assert_brief_evidence_integrity_blocks_fabricated_references_and_predicted_salary_leak() -> None:
    filtered = _sample_filtered_postings()
    good_brief = TalentMarketBrief(
        role="Data Analyst",
        location="Bengaluru",
        generated_at=datetime(2026, 12, 13, tzinfo=timezone.utc),
        analysis_mode="degraded_sparse",
        overall_confidence="LOW",
        summary="Sparse 2 posting sample in Bengaluru. Salary disclosure is insufficient.",
        demand_and_volume=DemandStats(analysed_postings_count=2),
        compensation=CompensationStats(
            total_postings_analysed=2,
            salary_available_count=2,
            disclosed_salary_count=0,
            predicted_salary_count=2,
            salary_basis_note="Excluded 2 predicted.",
        ),
        skills=[
            NormalizedSkillFrequency(skill_name="SQL", posting_count=2, posting_share_pct=100.0)
        ],
        insights=[
            MarketInsight(
                finding="SQL present.",
                confidence="LOW",
                supporting_postings_count=2,
                evidence_references=[
                    EvidenceReference(
                        posting_id="p-1",
                        title="Data Analyst",
                        company="FinTech Labs",
                        redirect_url="https://www.adzuna.in/details/p-1",
                    )
                ],
            )
        ],
        recommendations=HiringRecommendations(
            suggested_job_title="Data Analyst",
            recommended_salary_band=INSUFFICIENT_DISCLOSED_SALARY_TEXT,
            skills_to_emphasize=["SQL"],
        ),
        hiring_outlook="COMPETITIVE",
        hiring_outlook_justification="Directional (LOW confidence): sparse 2-posting sample.",
        run_notes=RunNotes(
            postings_analysed_summary="Analysed: 2.",
            data_source_attribution=DEFAULT_ADZUNA_ATTRIBUTION,
        ),
    )
    assert_brief_evidence_integrity(good_brief, filtered)

    # Bad redirect_url rejected
    tampered_brief = good_brief.model_copy(
        update={
            "insights": [
                MarketInsight(
                    finding="SQL present.",
                    confidence="LOW",
                    supporting_postings_count=2,
                    evidence_references=[
                        EvidenceReference(
                            posting_id="p-1",
                            title="Data Analyst",
                            redirect_url="https://evil.example.com/p-1",
                        )
                    ],
                )
            ]
        }
    )
    with pytest.raises(ValueError, match="redirect_url mismatch"):
        assert_brief_evidence_integrity(tampered_brief, filtered)

    # Predicted-only salary band fabrication rejected
    leaked_band = good_brief.model_copy(
        update={
            "recommendations": HiringRecommendations(
                suggested_job_title="Data Analyst",
                recommended_salary_band="INR 900,000 - 1,200,000 per year",
                skills_to_emphasize=["SQL"],
            )
        }
    )
    with pytest.raises(ValueError, match="D-14 violation"):
        assert_brief_evidence_integrity(leaked_band, filtered, verified_disclosed_salary_count=0)
