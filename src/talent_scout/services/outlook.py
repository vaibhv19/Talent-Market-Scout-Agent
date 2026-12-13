"""Deterministic Hiring Outlook signal derivation and classification (Task 53, D-13).

Implements ``docs/HIRING_OUTLOOK_RULES.md`` (``Decision D-13 — RESOLVED: User approved``):
- Assigns strictly ``FAVOURABLE``, ``COMPETITIVE``, or ``HARD TO FILL``.
- Derives ``OutlookSignals`` deterministically from observed Phase 5 posting analytics
  (never consulting external salary benchmarks or treating posting demand as direct
  candidate availability / candidate competition).
- Enforces strict top-down classification precedence and route-accurate single-line
  justifications.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import re
from typing import Literal

from talent_scout.schemas.analytics import (
    CompensationStats,
    DemandStats,
    NormalizedSkillFrequency,
)
from talent_scout.schemas.state import (
    AnalysisMode,
    ConfidenceTag,
    HiringOutlookLabel,
)
from talent_scout.services.confidence import ConfidenceAssessmentBundle
from talent_scout.services.recommendations import MIN_DISCLOSED_RECORDS_FOR_BAND

QualitativeLevel = Literal["low", "moderate", "high", "unknown"]
PayPressureLevel = Literal["standard", "competitive_spread", "premium_or_wide", "unknown"]


@dataclass(frozen=True)
class OutlookSignals:
    """Observed-sample evidence profile derived deterministically under Decision D-13.

    Signals characterize the observed job-posting sample only—never the broader
    labour market or actual candidate availability.
    """

    analysis_mode: AnalysisMode
    overall_confidence: ConfidenceTag
    demand_pressure: QualitativeLevel
    employer_competition: QualitativeLevel
    skill_specialization_signal: QualitativeLevel
    compensation_pressure: PayPressureLevel
    has_verified_disclosed_pay: bool
    has_positive_evidence_of_abundance: bool


@dataclass(frozen=True)
class OutlookAssessment:
    """Complete deterministic Section G verdict and traceable single-line justification."""

    hiring_outlook: HiringOutlookLabel
    hiring_outlook_justification: str
    signals: OutlookSignals


def derive_outlook_signals(
    *,
    analysis_mode: AnalysisMode,
    overall_confidence: ConfidenceTag,
    analysed_postings_count: int,
    recent_postings_share_pct: float | None,
    identifiable_employers_count: int,
    top_employer_share_pct: float | None,
    employer_coverage_pct: float,
    technical_skill_shares_pct: Sequence[float],
    usable_skill_coverage_pct: float,
    usable_skill_postings_count: int,
    p25_salary: float | None,
    median_salary: float | None,
    p75_salary: float | None,
    verified_disclosed_salary_count: int,
    min_disclosed_for_pressure: int = MIN_DISCLOSED_RECORDS_FOR_BAND,
) -> OutlookSignals:
    """Deterministically map Phase 5 observed-sample analytics to ``OutlookSignals`` (D-13)."""
    # 1. Demand pressure (observed posting sample volume & recency)
    if (
        analysed_postings_count >= 30
        and recent_postings_share_pct is not None
        and recent_postings_share_pct >= 70.0
    ):
        demand_pressure: QualitativeLevel = "high"
    elif (
        analysed_postings_count >= 10
        and recent_postings_share_pct is not None
        and recent_postings_share_pct >= 40.0
    ):
        demand_pressure = "moderate"
    else:
        demand_pressure = "low"

    # 2. Employer competition (employer dispersion in observed sample; NOT candidate competition)
    if (
        identifiable_employers_count >= 5
        and top_employer_share_pct is not None
        and top_employer_share_pct <= 20.0
    ):
        employer_competition: QualitativeLevel = "high"
    elif (
        identifiable_employers_count >= 3
        and top_employer_share_pct is not None
        and top_employer_share_pct <= 40.0
    ):
        employer_competition = "moderate"
    else:
        employer_competition = "low"

    # 3. Skill specialization (normalized technical skills only; D-03)
    sufficient_skill_evidence = (
        analysed_postings_count > 0
        and usable_skill_postings_count >= 10
        and usable_skill_coverage_pct >= 40.0
    )
    if not sufficient_skill_evidence:
        skill_specialization: QualitativeLevel = "low"
    else:
        skills_at_20pct = sum(1 for share in technical_skill_shares_pct if share >= 20.0)
        if skills_at_20pct >= 2:
            skill_specialization = "high"
        elif skills_at_20pct >= 1:
            skill_specialization = "moderate"
        else:
            skill_specialization = "low"

    # 4. Compensation pressure (disclosed-only closed ranges per D-05/D-10; never predicted)
    has_valid_disclosed_quartiles = (
        verified_disclosed_salary_count >= min_disclosed_for_pressure
        and median_salary is not None
        and p25_salary is not None
        and p75_salary is not None
        and median_salary > 0.0
        and p75_salary >= p25_salary
    )
    if not has_valid_disclosed_quartiles:
        compensation_pressure: PayPressureLevel = "unknown"
    else:
        assert median_salary is not None and p25_salary is not None and p75_salary is not None
        iqr_ratio = (p75_salary - p25_salary) / median_salary
        if iqr_ratio > 1.00:
            compensation_pressure = "premium_or_wide"
        elif iqr_ratio > 0.50:
            compensation_pressure = "competitive_spread"
        else:
            compensation_pressure = "standard"

    # 5. Affirmative positive evidence of abundance (all 6 conditions required for FAVOURABLE)
    sufficient_completeness = (
        employer_coverage_pct >= 40.0 and usable_skill_coverage_pct >= 40.0
    )
    positive_abundance = (
        analysis_mode != "degraded_zero"
        and analysed_postings_count >= 30
        and identifiable_employers_count >= 5
        and employer_competition == "low"
        and demand_pressure == "low"
        and skill_specialization == "low"
        and sufficient_completeness
    )

    return OutlookSignals(
        analysis_mode=analysis_mode,
        overall_confidence=overall_confidence,
        demand_pressure=demand_pressure,
        employer_competition=employer_competition,
        skill_specialization_signal=skill_specialization,
        compensation_pressure=compensation_pressure,
        has_verified_disclosed_pay=has_valid_disclosed_quartiles,
        has_positive_evidence_of_abundance=positive_abundance,
    )


def classify_hiring_outlook(signals: OutlookSignals) -> HiringOutlookLabel:
    """Deterministically assign one Joveo Hiring Outlook classification (D-13)."""
    if signals.analysis_mode == "degraded_zero":
        return "COMPETITIVE"

    has_corroborated_specialized_demand = (
        signals.skill_specialization_signal == "high"
        and (
            signals.demand_pressure == "high"
            or (
                signals.compensation_pressure == "premium_or_wide"
                and signals.has_verified_disclosed_pay
            )
        )
    )
    has_high_demand_pay_pressure = (
        signals.demand_pressure == "high"
        and signals.compensation_pressure == "premium_or_wide"
        and signals.has_verified_disclosed_pay
    )
    if has_corroborated_specialized_demand or has_high_demand_pay_pressure:
        return "HARD TO FILL"

    if (
        signals.employer_competition in ("moderate", "high")
        or signals.compensation_pressure == "competitive_spread"
        or not signals.has_verified_disclosed_pay
        or signals.analysis_mode == "degraded_sparse"
    ):
        return "COMPETITIVE"

    if (
        signals.has_positive_evidence_of_abundance
        and signals.demand_pressure == "low"
        and signals.employer_competition == "low"
        and signals.skill_specialization_signal == "low"
        and signals.compensation_pressure == "standard"
        and signals.has_verified_disclosed_pay
    ):
        return "FAVOURABLE"

    return "COMPETITIVE"


def build_outlook_justification(
    outlook: HiringOutlookLabel,
    signals: OutlookSignals,
    analysed_count: int,
) -> str:
    """Build a concise single-line justification traceable strictly to observed signals."""
    if signals.analysis_mode == "degraded_zero" or analysed_count == 0:
        return (
            "Zero relevant postings were retrieved after broadening retries, leaving insufficient "
            "observed posting evidence to confirm market demand or pay (LOW confidence)."
        )

    caveat = (
        "Directional assessment (LOW confidence): "
        if signals.overall_confidence == "LOW"
        else ""
    )
    pay_note = (
        "with verified disclosed pay dispersion"
        if signals.has_verified_disclosed_pay
        else "with insufficient verified disclosed pay"
    )

    if outlook == "HARD TO FILL":
        spec_plus_demand = (
            signals.skill_specialization_signal == "high" and signals.demand_pressure == "high"
        )
        spec_plus_pay = (
            signals.skill_specialization_signal == "high"
            and signals.compensation_pressure == "premium_or_wide"
            and signals.has_verified_disclosed_pay
        )
        demand_plus_pay = (
            signals.demand_pressure == "high"
            and signals.compensation_pressure == "premium_or_wide"
            and signals.has_verified_disclosed_pay
        )

        if spec_plus_demand and spec_plus_pay:
            reason = (
                f"{caveat}Observed posting data across {analysed_count} postings combines "
                "specialized skill demand, elevated hiring volume/recency, and wide verified "
                "disclosed pay dispersion, indicating potential hiring friction."
            )
        elif spec_plus_demand:
            reason = (
                f"{caveat}Observed posting data across {analysed_count} postings combines "
                "specialized skill requirements and elevated hiring demand ({pay_note}), "
                "indicating potential hiring friction."
            ).replace("{pay_note}", pay_note)
        elif spec_plus_pay:
            reason = (
                f"{caveat}Observed posting data across {analysed_count} postings combines "
                "specialized skill requirements and wide verified disclosed pay dispersion, "
                "indicating potential upward pay pressure."
            )
        elif demand_plus_pay:
            reason = (
                f"{caveat}Observed posting data across {analysed_count} postings shows elevated "
                "hiring demand alongside wide verified disclosed pay dispersion, indicating "
                "potential upward pay pressure."
            )
        else:
            reason = (
                f"{caveat}Observed posting evidence across {analysed_count} postings ({pay_note}) "
                "is limited for HARD TO FILL corroboration and should be treated cautiously."
            )
        return re.sub(r"[\r\n]+", " ", reason).strip()

    if outlook == "FAVOURABLE":
        reason = (
            f"{caveat}Observed sample metrics across {analysed_count} postings show manageable "
            "employer demand, standard disclosed pay dispersion, and non-specialized requirements."
        )
        return re.sub(r"[\r\n]+", " ", reason).strip()

    reason = (
        f"{caveat}Observed employer demand ({signals.employer_competition} employer competition) "
        f"across {analysed_count} postings ({pay_note}) makes clear positioning and "
        "competitive job-ad quality important."
    )
    return re.sub(r"[\r\n]+", " ", reason).strip()


def assess_hiring_outlook(
    *,
    analysis_mode: AnalysisMode,
    overall_confidence: ConfidenceTag,
    demand: DemandStats,
    compensation: CompensationStats,
    skills: Sequence[NormalizedSkillFrequency],
    confidence_bundle: ConfidenceAssessmentBundle,
) -> OutlookAssessment:
    """Derive ``OutlookSignals``, assign Joveo Hiring Outlook, and generate 1-line reason."""
    analysed = demand.analysed_postings_count
    employer_identifiable = max(
        len(demand.top_employers),
        confidence_bundle.employer_identifiable_count,
    )
    employer_cov_pct = (
        (confidence_bundle.employer_identifiable_count / analysed) * 100.0
        if analysed > 0
        else 0.0
    )
    usable_cov_pct = (
        (confidence_bundle.usable_skill_postings_count / analysed) * 100.0
        if analysed > 0
        else 0.0
    )
    top_emp_share = demand.top_employers[0].share_pct if demand.top_employers else None

    signals = derive_outlook_signals(
        analysis_mode=analysis_mode,
        overall_confidence=overall_confidence,
        analysed_postings_count=analysed,
        recent_postings_share_pct=demand.recent_postings_share_pct,
        identifiable_employers_count=employer_identifiable,
        top_employer_share_pct=top_emp_share,
        employer_coverage_pct=employer_cov_pct,
        technical_skill_shares_pct=[s.posting_share_pct for s in skills],
        usable_skill_coverage_pct=usable_cov_pct,
        usable_skill_postings_count=confidence_bundle.usable_skill_postings_count,
        p25_salary=compensation.p25_salary,
        median_salary=compensation.median_salary,
        p75_salary=compensation.p75_salary,
        verified_disclosed_salary_count=confidence_bundle.verified_disclosed_salary_count,
    )
    label = classify_hiring_outlook(signals)
    justification = build_outlook_justification(label, signals, analysed)
    return OutlookAssessment(
        hiring_outlook=label,
        hiring_outlook_justification=justification,
        signals=signals,
    )
