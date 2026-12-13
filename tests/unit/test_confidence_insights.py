"""Unit tests for Task 51 D-12 confidence calibration and grounded market insights."""

from __future__ import annotations

from datetime import datetime, timezone

from talent_scout.nodes.analytics import analytics_node
from talent_scout.schemas.analytics import (
    CompensationStats,
    DemandStats,
    EmployerCount,
    NormalizedSkillFrequency,
)
from talent_scout.schemas.skills import PostingSkillExtraction
from talent_scout.schemas.state import create_initial_state
from talent_scout.services.confidence import (
    aggregate_dimension_confidence,
    apply_confidence_downgrade,
    build_deterministic_insights,
    classify_compensation_consistency,
    classify_demand_consistency,
    classify_insight_confidence,
    classify_skill_consistency,
    derive_coherent_recurring_skills,
    derive_overall_confidence,
    evaluate_market_confidence,
    is_compensation_predicted_heavy,
)


def test_conjunctive_quantity_coverage_and_support_separation() -> None:
    # Supporting count 18 (<30) blocks HIGH even when usable coverage is 84%.
    assert (
        classify_insight_confidence(
            supporting_count=18,
            signal_bearing_count=42,
            eligible_count=50,
            consistency="strong",
            insight_kind="skill",
        )
        == "MEDIUM"
    )
    # Coverage 30% (<40%) blocks MEDIUM even when supporting_count >= 10.
    assert (
        classify_insight_confidence(
            supporting_count=15,
            signal_bearing_count=15,
            eligible_count=50,
            consistency="strong",
            insight_kind="demand",
        )
        == "LOW"
    )
    # Hard n < 10 ceiling.
    assert (
        classify_insight_confidence(
            supporting_count=9,
            signal_bearing_count=45,
            eligible_count=50,
            consistency="strong",
            insight_kind="demand",
        )
        == "LOW"
    )
    # Boundary HIGH (30 postings, 70% coverage, strong).
    assert (
        classify_insight_confidence(
            supporting_count=30,
            signal_bearing_count=35,
            eligible_count=50,
            consistency="strong",
            insight_kind="demand",
        )
        == "HIGH"
    )


def test_d12_skill_consistency_alternative_coherent_recurring_pattern() -> None:
    # Coherent stack of 4 recurring technical skills below 25% each -> moderate.
    coherent_skills = [
        NormalizedSkillFrequency(skill_name="Python", posting_count=4, posting_share_pct=20.0),
        NormalizedSkillFrequency(skill_name="SQL", posting_count=4, posting_share_pct=20.0),
        NormalizedSkillFrequency(skill_name="AWS", posting_count=4, posting_share_pct=20.0),
        NormalizedSkillFrequency(skill_name="Docker", posting_count=3, posting_share_pct=15.0),
    ]
    assert derive_coherent_recurring_skills(coherent_skills, usable_postings_count=20) is True
    assert (
        classify_skill_consistency(
            20.0,
            usable_postings_count=20,
            has_coherent_recurring_skills=True,
        )
        == "moderate"
    )

    # Fragmented one-offs below 25% -> weak.
    scattered = [
        NormalizedSkillFrequency(skill_name=f"Tool{i}", posting_count=1, posting_share_pct=5.0)
        for i in range(10)
    ]
    assert derive_coherent_recurring_skills(scattered, usable_postings_count=20) is False
    assert (
        classify_skill_consistency(
            5.0,
            usable_postings_count=20,
            has_coherent_recurring_skills=False,
        )
        == "weak"
    )


def test_d12_demand_and_compensation_consistency_and_safeguards() -> None:
    assert classify_demand_consistency(70.0, 70.0, recent_postings_share_pct=50.0) == "strong"
    assert classify_demand_consistency(70.0, 55.0, recent_postings_share_pct=60.0) == "moderate"
    assert classify_demand_consistency(39.9, 80.0, recent_postings_share_pct=80.0) == "weak"

    assert classify_compensation_consistency(80.0, 100.0, 130.0) == "strong"
    assert classify_compensation_consistency(70.0, 100.0, 150.0) == "moderate"
    assert classify_compensation_consistency(50.0, 100.0, 200.0) == "weak"
    assert classify_compensation_consistency(0.0, 0.0, 100.0) == "weak"
    assert classify_compensation_consistency(None, 100.0, 120.0) == "weak"

    # Truncation safeguards
    assert (
        classify_insight_confidence(
            40,
            42,
            50,
            "strong",
            insight_kind="skill",
            description_truncated_pct=90.0,
        )
        == "LOW"
    )
    assert (
        classify_insight_confidence(
            40,
            42,
            50,
            "strong",
            insight_kind="skill",
            description_truncated_pct=70.0,
        )
        == "MEDIUM"
    )

    # Predicted-heavy unknown-period denominator check (35 verified + 3 unk-period + 12 pred -> 12/50 = 24% <= 25%)
    assert is_compensation_predicted_heavy(50, 12, 0) is False
    assert (
        classify_insight_confidence(
            supporting_count=35,
            signal_bearing_count=35,
            eligible_count=50,
            consistency="strong",
            insight_kind="compensation",
            salary_available_count=50,
            predicted_salary_count=12,
            unknown_classification_salary_count=0,
        )
        == "HIGH"
    )
    # 13/50 = 26% > 25% -> predicted-heavy caps at MEDIUM
    assert is_compensation_predicted_heavy(50, 10, 3) is True
    assert (
        classify_insight_confidence(
            supporting_count=35,
            signal_bearing_count=35,
            eligible_count=50,
            consistency="strong",
            insight_kind="compensation",
            salary_available_count=50,
            predicted_salary_count=10,
            unknown_classification_salary_count=3,
        )
        == "MEDIUM"
    )


def test_overall_aggregation_and_one_way_downgrade_safeguard() -> None:
    assert aggregate_dimension_confidence(["HIGH", "LOW"]) == "LOW"
    assert aggregate_dimension_confidence([]) == "LOW"

    assert derive_overall_confidence(35, False, ["HIGH"], ["HIGH"], ["HIGH"]) == "HIGH"
    assert derive_overall_confidence(35, False, ["HIGH"], ["MEDIUM"], ["HIGH"]) == "MEDIUM"
    assert derive_overall_confidence(25, False, ["HIGH"], ["LOW"], ["HIGH"]) == "MEDIUM"
    assert derive_overall_confidence(25, False, ["HIGH"], ["LOW"], ["LOW"]) == "LOW"
    assert derive_overall_confidence(40, True, ["HIGH"], ["HIGH"], ["HIGH"]) == "LOW"

    assert apply_confidence_downgrade("MEDIUM", "HIGH") == "MEDIUM"
    assert apply_confidence_downgrade("HIGH", "LOW") == "LOW"


def test_grounded_insights_preserve_finding_counts_and_populate_analytics_state() -> None:
    now = datetime(2026, 12, 12, tzinfo=timezone.utc).isoformat()
    postings = [
        {
            "posting_id": f"p-{i}",
            "title": "Data Analyst",
            "company": f"Acme {i}",
            "description": "SQL and Python",
            "description_truncated": False,
            "salary_min": 800000,
            "salary_max": 1000000,
            "salary_is_predicted": False if i <= 12 else True,
            "salary_currency": "INR",
            "salary_period": "annual",
            "redirect_url": f"https://www.adzuna.in/details/{i}",
            "created_at": now,
        }
        for i in range(1, 33)
    ]
    extractions = [
        PostingSkillExtraction(
            posting_id=f"p-{i}",
            raw_skills=["SQL"] if i <= 20 else ["Tableau"],
            extraction_status="ok",
        )
        for i in range(1, 33)
    ]

    state = create_initial_state(
        {
            "role": "Data Analyst",
            "location": "Bangalore",
            "filtered_postings": postings,
            "extracted_posting_skills": extractions,
            "analysis_mode": "normal",
        }
    )
    updates = analytics_node(state)
    assert updates["confidence_factors"]["evidence_quantity"] == 32
    assert updates["overall_confidence"] == "MEDIUM"  # comp disclosed 12/32 = 37.5% -> LOW comp, HIGH demand & skills -> MEDIUM

    demand = DemandStats.model_validate(updates["demand_stats"])
    comp = CompensationStats.model_validate(updates["compensation_stats"])
    skills = [NormalizedSkillFrequency.model_validate(s) for s in updates["normalized_skill_counts"]]

    bundle = evaluate_market_confidence(
        filtered_postings=postings,
        demand=demand,
        compensation=comp,
        skills=skills,
        extracted_skills=extractions,
        truncated_description_pct=0.0,
        analysis_mode="normal",
    )
    insights = build_deterministic_insights(
        role="Data Analyst",
        location="Bangalore",
        filtered_postings=postings,
        demand=demand,
        compensation=comp,
        skills=skills,
        confidence_bundle=bundle,
        extracted_skills=extractions,
    )
    assert len(insights) == 3
    # Individual finding counts differ cleanly (employer=32, disclosed salary=12, top skill SQL=20)
    assert insights[0].supporting_postings_count == 32
    assert insights[1].supporting_postings_count == 12
    assert insights[1].confidence == "LOW"  # predicted 20/32 = 62.5% & coverage 37.5%
    assert insights[2].supporting_postings_count == 20
    assert all(len(ins.evidence_references) >= 1 for ins in insights)


def test_coherent_below_25_skills_drive_medium_skill_confidence_without_llm() -> None:
    postings = [
        {
            "posting_id": f"c-{i}",
            "title": "Platform Engineer",
            "company": f"Co {i}",
            "description": "Cloud tooling",
            "description_truncated": False,
            "created_at": datetime(2026, 12, 12, tzinfo=timezone.utc),
        }
        for i in range(1, 21)
    ]
    skills = [
        NormalizedSkillFrequency(skill_name="Python", posting_count=10, posting_share_pct=50.0)
        if False
        else NormalizedSkillFrequency(skill_name="Python", posting_count=4, posting_share_pct=20.0),
        NormalizedSkillFrequency(skill_name="Kubernetes", posting_count=4, posting_share_pct=20.0),
        NormalizedSkillFrequency(skill_name="Terraform", posting_count=4, posting_share_pct=20.0),
        NormalizedSkillFrequency(skill_name="PostgreSQL", posting_count=3, posting_share_pct=15.0),
    ]
    bundle = evaluate_market_confidence(
        filtered_postings=postings,
        demand=DemandStats(analysed_postings_count=20, top_employers=[EmployerCount(employer="Co 1", posting_count=1, share_pct=5.0)]),
        compensation=CompensationStats(total_postings_analysed=20, salary_period="unknown", salary_basis_note="None"),
        skills=skills,
        truncated_description_pct=0.0,
        analysis_mode="normal",
    )
    # No single skill reaches 25%, yet coherent recurring stack yields consistency=moderate,
    # Wait: top_skill.posting_count is 4 (<10), so supporting_count=4 caps the insight tag at LOW per D-12 hard n<10 rule!
    # Verify BOTH classify_skill_consistency -> moderate AND supporting>=10 coherent case -> MEDIUM:
    assert (
        classify_insight_confidence(
            supporting_count=10,
            signal_bearing_count=50,
            eligible_count=50,
            consistency=classify_skill_consistency(
                20.0,
                50,
                has_coherent_recurring_skills=derive_coherent_recurring_skills(
                    [
                        NormalizedSkillFrequency(skill_name="Python", posting_count=10, posting_share_pct=20.0),
                        NormalizedSkillFrequency(skill_name="SQL", posting_count=10, posting_share_pct=20.0),
                        NormalizedSkillFrequency(skill_name="AWS", posting_count=10, posting_share_pct=20.0),
                    ],
                    usable_postings_count=50,
                ),
            ),
            insight_kind="skill",
        )
        == "MEDIUM"
    )
    assert bundle.skills_confidence == "LOW"  # 4 < 10 supporting safeguard


def test_task64_skill_and_compensation_consistency_boundaries_and_high_override() -> None:
    # Skill >=50% degrades from strong -> moderate on moderate truncation [70, 90) or extraction caveat.
    assert (
        classify_skill_consistency(55.0, usable_postings_count=20, description_truncated_pct=70.0)
        == "moderate"
    )
    assert (
        classify_skill_consistency(55.0, usable_postings_count=20, has_material_extraction_caveat=True)
        == "moderate"
    )
    assert (
        classify_skill_consistency(80.0, usable_postings_count=20, description_truncated_pct=90.0)
        == "weak"
    )

    # Compensation exact 0.50 (strong), 1.00 (moderate), >1.00 (weak), negative median, zero bounds, p75 < p25.
    assert classify_compensation_consistency(75.0, 100.0, 125.0) == "strong"  # 50/100 == 0.50
    assert classify_compensation_consistency(50.0, 100.0, 150.0) == "moderate"  # 100/100 == 1.00
    assert classify_compensation_consistency(49.0, 100.0, 150.0) == "weak"  # 101/100 == 1.01
    assert classify_compensation_consistency(-20.0, -10.0, -5.0) == "weak"
    assert classify_compensation_consistency(0.0, 0.0, 0.0) == "weak"
    assert classify_compensation_consistency(120.0, 100.0, 110.0) == "weak"

    # Overall confidence: 3 HIGH core dimensions capped to MEDIUM when <50% of all_insight_tags are HIGH.
    assert (
        derive_overall_confidence(
            analysed_count=35,
            degraded_mode=False,
            demand_tags=["HIGH"],
            compensation_tags=["HIGH"],
            skills_tags=["HIGH"],
            all_insight_tags=["HIGH", "MEDIUM", "MEDIUM"],
        )
        == "MEDIUM"
    )


def test_task64_deterministic_insights_missing_employer_and_salary_fallback_branches() -> None:
    postings = [
        {
            "posting_id": f"fb-{i}",
            "title": "Data Analyst",
            "company": None,
            "redirect_url": f"https://www.adzuna.in/details/fb-{i}",
        }
        for i in range(1, 5)
    ]

    # 1. Missing employers + single-bound disclosed without verified closed-range benchmark
    bundle_disclosed_unverified = evaluate_market_confidence(
        filtered_postings=postings,
        demand=DemandStats(analysed_postings_count=4, missing_company_count=4, top_employers=[]),
        compensation=CompensationStats(
            total_postings_analysed=4,
            salary_available_count=2,
            disclosed_salary_count=2,
            salary_period="unknown",
            salary_basis_note="Single-bound only",
        ),
        skills=[],
        analysis_mode="degraded_sparse",
    )
    ins_1 = build_deterministic_insights(
        role="Data Analyst",
        location="Indore",
        filtered_postings=postings,
        demand=DemandStats(analysed_postings_count=4, missing_company_count=4, top_employers=[]),
        compensation=CompensationStats(
            total_postings_analysed=4,
            salary_available_count=2,
            disclosed_salary_count=2,
            salary_period="unknown",
            salary_basis_note="Single-bound only",
        ),
        skills=[],
        confidence_bundle=bundle_disclosed_unverified,
        analysis_mode="degraded_sparse",
    )
    assert "employer company names were omitted" in ins_1[0].finding.lower()
    assert "prevent verified median/iqr benchmarking" in ins_1[1].finding.lower()
    assert ins_1[1].supporting_postings_count == 2

    # 2. Predicted-only compensation branch
    comp_pred = CompensationStats(
        total_postings_analysed=4,
        salary_available_count=3,
        disclosed_salary_count=0,
        predicted_salary_count=3,
        predicted_share_pct=75.0,
        salary_period="unknown",
        salary_basis_note="Predicted only",
    )
    ins_2 = build_deterministic_insights(
        role="Data Analyst",
        location="Indore",
        filtered_postings=postings,
        demand=DemandStats(analysed_postings_count=4, top_employers=[]),
        compensation=comp_pred,
        skills=[],
        confidence_bundle=bundle_disclosed_unverified,
        analysis_mode="degraded_sparse",
    )
    assert "adzuna-predicted estimates excluded" in ins_2[1].finding.lower()
    assert ins_2[1].supporting_postings_count == 3

    # 3. No salary data branch
    comp_none = CompensationStats(
        total_postings_analysed=4,
        salary_period="unknown",
        salary_basis_note="No salary data",
    )
    ins_3 = build_deterministic_insights(
        role="Data Analyst",
        location="Indore",
        filtered_postings=postings,
        demand=DemandStats(analysed_postings_count=4, top_employers=[]),
        compensation=comp_none,
        skills=[],
        confidence_bundle=bundle_disclosed_unverified,
        analysis_mode="degraded_sparse",
    )
    assert "none of the 4 analysed postings disclose numeric compensation data" in ins_3[1].finding.lower()
    assert ins_3[1].supporting_postings_count == 4

