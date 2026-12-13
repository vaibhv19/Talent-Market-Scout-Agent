"""Unit tests for Task 53 D-13 deterministic Hiring Outlook derivation and classification."""

from __future__ import annotations

from talent_scout.services.outlook import (
    OutlookSignals,
    build_outlook_justification,
    classify_hiring_outlook,
    derive_outlook_signals,
)


def _derive(**overrides) -> OutlookSignals:
    defaults = {
        "analysis_mode": "normal",
        "overall_confidence": "MEDIUM",
        "analysed_postings_count": 35,
        "recent_postings_share_pct": 80.0,
        "identifiable_employers_count": 8,
        "top_employer_share_pct": 12.0,
        "employer_coverage_pct": 90.0,
        "technical_skill_shares_pct": [25.0, 22.0, 10.0],
        "usable_skill_coverage_pct": 90.0,
        "usable_skill_postings_count": 32,
        "p25_salary": 800000.0,
        "median_salary": 1000000.0,
        "p75_salary": 1200000.0,
        "verified_disclosed_salary_count": 12,
    }
    defaults.update(overrides)
    return derive_outlook_signals(**defaults)


def test_d13_signal_derivation_thresholds() -> None:
    sig_high = _derive()
    assert sig_high.demand_pressure == "high"
    assert sig_high.employer_competition == "high"
    assert sig_high.skill_specialization_signal == "high"
    assert sig_high.compensation_pressure == "standard"  # 0.40 <= 0.50

    sig_mod = _derive(
        analysed_postings_count=15,
        recent_postings_share_pct=50.0,
        identifiable_employers_count=4,
        top_employer_share_pct=30.0,
        technical_skill_shares_pct=[22.0, 10.0],
        p25_salary=700000.0,
        median_salary=1000000.0,
        p75_salary=1500000.0,  # 0.80 -> competitive_spread
    )
    assert sig_mod.demand_pressure == "moderate"
    assert sig_mod.employer_competition == "moderate"
    assert sig_mod.skill_specialization_signal == "moderate"
    assert sig_mod.compensation_pressure == "competitive_spread"

    sig_wide = _derive(
        p25_salary=400000.0,
        median_salary=1000000.0,
        p75_salary=1600000.0,  # 1.20 > 1.00 -> premium_or_wide
    )
    assert sig_wide.compensation_pressure == "premium_or_wide"

    # Below-3 verified disclosed records -> unknown compensation_pressure (never predicted fallback)
    sig_unk_pay = _derive(verified_disclosed_salary_count=2)
    assert sig_unk_pay.compensation_pressure == "unknown"
    assert sig_unk_pay.has_verified_disclosed_pay is False


def test_d13_hard_to_fill_requires_corroboration_and_routes_justification() -> None:
    # Specialized skills ALONE without high demand or verified premium pay -> COMPETITIVE
    uncorroborated = _derive(
        analysed_postings_count=15,
        recent_postings_share_pct=30.0,  # low demand
        identifiable_employers_count=2,
        top_employer_share_pct=50.0,
        technical_skill_shares_pct=[30.0, 25.0],
        p25_salary=800000.0,
        median_salary=1000000.0,
        p75_salary=1200000.0,  # standard pay
    )
    assert uncorroborated.skill_specialization_signal == "high"
    assert classify_hiring_outlook(uncorroborated) == "COMPETITIVE"

    # Route 1: specialized + high demand (without premium pay)
    spec_demand = _derive(
        p25_salary=800000.0,
        median_salary=1000000.0,
        p75_salary=1200000.0,
        verified_disclosed_salary_count=0,  # no disclosed pay -> never claims upward pay pressure
    )
    assert classify_hiring_outlook(spec_demand) == "HARD TO FILL"
    just1 = build_outlook_justification("HARD TO FILL", spec_demand, 35)
    assert "\n" not in just1
    assert "specialized skill requirements" in just1
    assert "upward pay pressure" not in just1

    # Route 2: high demand + verified premium/wide pay without specialized skills
    demand_pay = _derive(
        technical_skill_shares_pct=[22.0, 10.0],  # moderate skill specialization
        p25_salary=400000.0,
        median_salary=1000000.0,
        p75_salary=1700000.0,
        verified_disclosed_salary_count=12,
    )
    assert classify_hiring_outlook(demand_pay) == "HARD TO FILL"
    just2 = build_outlook_justification("HARD TO FILL", demand_pay, 35)
    assert "specialized skill" not in just2.lower()
    assert "verified disclosed pay dispersion" in just2


def test_d13_favourable_requires_all_6_abundance_conditions_and_standard_pay() -> None:
    favourable_sig = _derive(
        analysed_postings_count=35,
        recent_postings_share_pct=20.0,  # low demand
        identifiable_employers_count=6,  # >=5 employers
        top_employer_share_pct=55.0,  # >40% -> low employer competition
        technical_skill_shares_pct=[15.0, 10.0],  # all <20% -> low specialization
        employer_coverage_pct=85.0,
        usable_skill_coverage_pct=85.0,
        p25_salary=850000.0,
        median_salary=1000000.0,
        p75_salary=1150000.0,  # 0.30 <= 0.50 -> standard
        verified_disclosed_salary_count=15,
    )
    assert favourable_sig.has_positive_evidence_of_abundance is True
    assert classify_hiring_outlook(favourable_sig) == "FAVOURABLE"
    just = build_outlook_justification("FAVOURABLE", favourable_sig, 35)
    assert "\n" not in just
    assert "Observed sample metrics" in just
    assert "candidate availability" not in just.lower()

    # Missing disclosed pay blocks FAVOURABLE even if abundance signals hold -> COMPETITIVE
    no_pay_sig = _derive(
        analysed_postings_count=35,
        recent_postings_share_pct=20.0,
        identifiable_employers_count=6,
        top_employer_share_pct=55.0,
        technical_skill_shares_pct=[15.0],
        verified_disclosed_salary_count=0,
    )
    assert classify_hiring_outlook(no_pay_sig) == "COMPETITIVE"


def test_degraded_zero_defaults_to_competitive_with_insufficient_evidence_reason() -> None:
    zero_sig = _derive(
        analysis_mode="degraded_zero",
        overall_confidence="LOW",
        analysed_postings_count=0,
        recent_postings_share_pct=None,
        identifiable_employers_count=0,
        top_employer_share_pct=None,
        employer_coverage_pct=0.0,
        technical_skill_shares_pct=[],
        usable_skill_coverage_pct=0.0,
        usable_skill_postings_count=0,
        verified_disclosed_salary_count=0,
    )
    assert zero_sig.has_positive_evidence_of_abundance is False
    assert classify_hiring_outlook(zero_sig) == "COMPETITIVE"
    just = build_outlook_justification("COMPETITIVE", zero_sig, 0)
    assert "\n" not in just
    assert "Zero relevant postings" in just
    assert "LOW confidence" in just
