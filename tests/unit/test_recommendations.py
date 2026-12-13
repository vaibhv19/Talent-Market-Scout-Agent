"""Unit tests for Task 52 D-14 hiring recommendations service."""

from __future__ import annotations

from talent_scout.schemas.analytics import CompensationStats, NormalizedSkillFrequency
from talent_scout.schemas.brief import INSUFFICIENT_DISCLOSED_SALARY_TEXT
from talent_scout.services.recommendations import (
    MIN_DISCLOSED_RECORDS_FOR_BAND,
    build_hiring_recommendations,
    build_recommended_salary_band,
    build_suggested_job_title,
    select_skills_to_emphasize,
)


def _comp_stats(
    *,
    disclosed: int = 10,
    predicted: int = 0,
    unknown_period: int = 0,
    currency: str | None = "INR",
    period: str = "annual",
    p25: float | None = 800000.0,
    median: float | None = 1000000.0,
    p75: float | None = 1350000.0,
    total: int = 20,
) -> CompensationStats:
    return CompensationStats(
        reporting_currency=currency,
        salary_period=period,  # type: ignore[arg-type]
        total_postings_analysed=total,
        salary_available_count=disclosed + predicted,
        disclosed_salary_count=disclosed,
        predicted_salary_count=predicted,
        unknown_period_excluded_count=unknown_period,
        disclosure_pct=round((disclosed / total) * 100.0, 2) if total > 0 else 0.0,
        predicted_share_pct=round((predicted / total) * 100.0, 2) if total > 0 else 0.0,
        p25_salary=p25,
        median_salary=median,
        p75_salary=p75,
        salary_basis_note="Deterministic compensation basis.",
    )


def test_d14_enforces_minimum_3_disclosed_closed_range_salaries() -> None:
    assert MIN_DISCLOSED_RECORDS_FOR_BAND == 3

    # Exactly 2 eligible disclosed records -> exact Insufficient disclosed salary data
    assert (
        build_recommended_salary_band(
            _comp_stats(disclosed=2),
            verified_disclosed_salary_count=2,
        )
        == INSUFFICIENT_DISCLOSED_SALARY_TEXT
    )
    # 0 disclosed + 18 predicted -> never fall back to predicted salaries
    assert (
        build_recommended_salary_band(
            _comp_stats(disclosed=0, predicted=18, p25=None, median=None, p75=None),
            verified_disclosed_salary_count=0,
        )
        == INSUFFICIENT_DISCLOSED_SALARY_TEXT
    )
    # Disclosed records with unknown period excluded -> below 3
    assert (
        build_recommended_salary_band(
            _comp_stats(disclosed=5, unknown_period=3),
        )
        == INSUFFICIENT_DISCLOSED_SALARY_TEXT
    )
    # Valid 3+ eligible records -> P25-P75 formatted band
    band = build_recommended_salary_band(
        _comp_stats(disclosed=5, p25=800000.0, median=1000000.0, p75=1350000.0),
        verified_disclosed_salary_count=5,
    )
    assert "INR 800,000 - 1,350,000 per year" in band


def test_equal_p25_and_p75_bounds_preserved_transparently() -> None:
    band = build_recommended_salary_band(
        _comp_stats(disclosed=3, p25=900000.0, median=900000.0, p75=900000.0),
        verified_disclosed_salary_count=3,
    )
    assert "INR 900,000 - 900,000 per year" in band
    assert "equal P25/P75" in band


def test_suggested_job_title_anchors_on_effective_role_without_seniority_drift() -> None:
    postings = [
        {"title": "Senior Data Analyst"},
        {"title": "Senior Data Analyst"},
        {"title": "Data Analyst II"},
        {"title": "Data Analyst II"},
        {"title": "Lead Data Analyst"},
    ]
    title = build_suggested_job_title(
        "Data Analyst",
        filtered_postings=postings,
    )
    assert title.startswith("Data Analyst")
    assert "Senior" not in title
    assert "Lead" not in title
    assert "Data Analyst II" in title


def test_skills_to_emphasize_caps_at_5_ranks_descending_and_excludes_soft_skills() -> None:
    tech = [
        NormalizedSkillFrequency(skill_name="Docker", posting_count=5, posting_share_pct=25.0),
        NormalizedSkillFrequency(skill_name="SQL", posting_count=18, posting_share_pct=90.0),
        NormalizedSkillFrequency(skill_name="Python", posting_count=15, posting_share_pct=75.0),
        NormalizedSkillFrequency(skill_name="Power BI", posting_count=12, posting_share_pct=60.0),
        NormalizedSkillFrequency(skill_name="Tableau", posting_count=10, posting_share_pct=50.0),
        NormalizedSkillFrequency(skill_name="AWS", posting_count=8, posting_share_pct=40.0),
        NormalizedSkillFrequency(skill_name="Communication", posting_count=19, posting_share_pct=95.0),
    ]
    soft = [
        NormalizedSkillFrequency(skill_name="Teamwork", posting_count=10, posting_share_pct=50.0),
    ]

    picked = select_skills_to_emphasize(tech, soft_skills=soft)
    assert picked == ["SQL", "Python", "Power BI", "Tableau", "AWS"]
    assert len(picked) == 5
    assert "Communication" not in picked
    assert "Teamwork" not in picked
    assert "Docker" not in picked

    assert select_skills_to_emphasize(tech, analysis_mode="degraded_zero") == []


def test_build_hiring_recommendations_validates_complete_section_f() -> None:
    recs = build_hiring_recommendations(
        effective_role="Backend Software Engineer",
        compensation=_comp_stats(total=0, disclosed=0, p25=None, median=None, p75=None, period="unknown", currency=None),
        skills=[],
        analysis_mode="degraded_zero",
    )
    assert recs.suggested_job_title == "Backend Software Engineer"
    assert recs.recommended_salary_band == INSUFFICIENT_DISCLOSED_SALARY_TEXT
    assert recs.skills_to_emphasize == []
