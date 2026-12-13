"""Deterministic confidence calibration and grounded MarketInsight synthesis (Task 51, D-12).

Implements ``docs/CONFIDENCE_THRESHOLDS.md`` (``Decision D-12 — RESOLVED: User approved``):
- Conjunctive (AND) gates across finding-specific evidence quantity, insight-specific
  coverage, and dimension consistency (never averaged, never LLM-upgraded).
- Deterministic consistency classifiers for Compensation (IQR/median ``0.50`` / ``1.00``
  with zero-median fallback), Demand/Employer (employer & timestamp coverage + recency),
  and Skills (including the D-12 alternative moderate path when multiple recurring
  technical skills form a coherent pattern below 25%).
- Mandatory safeguards: ``<10`` supporting LOW ceiling, ``>=90%`` / ``70-89.9%`` skill
  truncation caps, ``>25%`` predicted+unknown compensation cap, missing-dimension ``LOW``,
  degraded-mode ``LOW`` enforcement, and one-way downgrade-only narrative safeguard.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel

from talent_scout.schemas.analytics import (
    CompensationStats,
    DemandStats,
    NormalizedSkillFrequency,
)
from talent_scout.schemas.brief import ConfidenceFactors, EvidenceReference, MarketInsight
from talent_scout.schemas.state import (
    AnalysisMode,
    ConfidenceTag,
    PostingRecordState,
    PostingSkillExtractionState,
)

ConsistencyLevel = Literal["strong", "moderate", "weak"]
InsightKind = Literal["skill", "compensation", "demand"]

_CONFIDENCE_RANK: dict[ConfidenceTag, int] = {"LOW": 0, "MEDIUM": 1, "HIGH": 2}


@dataclass(frozen=True)
class ConfidenceAssessmentBundle:
    """Complete deterministic confidence outputs across insights, dimensions, and brief."""

    confidence_factors: ConfidenceFactors
    overall_confidence: ConfidenceTag
    demand_confidence: ConfidenceTag
    compensation_confidence: ConfidenceTag
    skills_confidence: ConfidenceTag
    usable_skill_postings_count: int
    verified_disclosed_salary_count: int
    employer_identifiable_count: int
    dated_postings_count: int


def _get_field(obj: object, name: str, default: object = None) -> object:
    if isinstance(obj, BaseModel):
        return getattr(obj, name, default)
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def classify_compensation_consistency(
    p25_salary: float | None,
    median_salary: float | None,
    p75_salary: float | None,
) -> ConsistencyLevel:
    """Deterministically evaluate salary dispersion consistency with zero/None fallback."""
    if (
        median_salary is None
        or p25_salary is None
        or p75_salary is None
        or median_salary <= 0.0
        or p75_salary < p25_salary
    ):
        return "weak"

    iqr_ratio = (p75_salary - p25_salary) / median_salary
    if iqr_ratio <= 0.50:
        return "strong"
    if iqr_ratio <= 1.00:
        return "moderate"
    return "weak"


def derive_coherent_recurring_skills(
    skills: Sequence[NormalizedSkillFrequency],
    usable_postings_count: int,
) -> bool:
    """Derive deterministically whether recurring technical skills form a coherent pattern.

    Returns ``True`` strictly from normalized skill-frequency evidence when multiple
    distinct technical skills recur meaningfully across usable postings (at least 3
    technical skills each occurring in ``>= 2`` postings and ``>= 10.0%`` of usable
    postings, with combined recurring mentions covering ``>= 50.0%`` of usable postings),
    distinguishing genuine multi-stack consensus from scattered one-off mentions.
    """
    if usable_postings_count <= 0 or not skills:
        return False
    min_postings = max(2, int(-(-usable_postings_count * 0.10 // 1)))  # ceil(10%)
    recurring = [s for s in skills if s.posting_count >= min_postings]
    if len(recurring) < 3:
        return False
    combined_mentions = sum(min(s.posting_count, usable_postings_count) for s in recurring)
    return combined_mentions >= (usable_postings_count * 0.50)


def classify_skill_consistency(
    top_technical_skill_share_of_usable_pct: float | None,
    usable_postings_count: int,
    *,
    description_truncated_pct: float = 0.0,
    has_material_extraction_caveat: bool = False,
    has_coherent_recurring_skills: bool = False,
) -> ConsistencyLevel:
    """Deterministically evaluate technical skill consensus across usable postings (D-12).

    Moderate consistency applies when either:
    1. At least one technical skill appears in >=25.0% but <50.0% of usable postings
       (or >=50.0% under moderate truncation/extraction caveats); OR
    2. Multiple recurring technical skills form a reasonably coherent pattern
       (``has_coherent_recurring_skills=True``), even if no individual skill reaches 25.0%.
    """
    if (
        usable_postings_count <= 0
        or top_technical_skill_share_of_usable_pct is None
        or description_truncated_pct >= 90.0
    ):
        return "weak"
    if top_technical_skill_share_of_usable_pct >= 50.0:
        if description_truncated_pct < 70.0 and not has_material_extraction_caveat:
            return "strong"
        return "moderate"
    if top_technical_skill_share_of_usable_pct >= 25.0 or has_coherent_recurring_skills:
        return "moderate"
    return "weak"


def classify_demand_consistency(
    employer_coverage_pct: float,
    timestamp_coverage_pct: float,
    *,
    recent_postings_share_pct: float | None = None,
    has_material_contradiction: bool = False,
) -> ConsistencyLevel:
    """Deterministically evaluate employer/timestamp coverage and posting-age coherence (D-12)."""
    if (
        has_material_contradiction
        or employer_coverage_pct < 40.0
        or timestamp_coverage_pct < 40.0
    ):
        return "weak"
    coherent_recency = (
        recent_postings_share_pct is not None and recent_postings_share_pct >= 50.0
    )
    if employer_coverage_pct >= 70.0 and timestamp_coverage_pct >= 70.0 and coherent_recency:
        return "strong"
    return "moderate"


def is_compensation_predicted_heavy(
    salary_available_count: int,
    predicted_count: int,
    unknown_classification_count: int,
) -> bool:
    """True when ``(predicted + unknown_classification) / salary_available_count > 0.25``."""
    if salary_available_count <= 0:
        return False
    return (predicted_count + unknown_classification_count) / salary_available_count > 0.25


def classify_insight_confidence(
    supporting_count: int,
    signal_bearing_count: int,
    eligible_count: int,
    consistency: ConsistencyLevel,
    *,
    degraded_mode: bool = False,
    insight_kind: InsightKind = "demand",
    description_truncated_pct: float = 0.0,
    salary_available_count: int = 0,
    predicted_salary_count: int = 0,
    unknown_classification_salary_count: int = 0,
) -> ConfidenceTag:
    """Deterministically assign HIGH / MEDIUM / LOW using conjunctive D-12 rules."""
    if (
        degraded_mode
        or eligible_count <= 0
        or supporting_count < 10
        or signal_bearing_count <= 0
        or consistency == "weak"
    ):
        return "LOW"

    coverage_pct = (signal_bearing_count / eligible_count) * 100.0

    max_allowed: ConfidenceTag = "HIGH"
    if insight_kind == "skill":
        if description_truncated_pct >= 90.0:
            return "LOW"
        if description_truncated_pct >= 70.0:
            max_allowed = "MEDIUM"

    if insight_kind == "compensation" and is_compensation_predicted_heavy(
        salary_available_count=salary_available_count,
        predicted_count=predicted_salary_count,
        unknown_classification_count=unknown_classification_salary_count,
    ):
        max_allowed = "MEDIUM"

    if (
        supporting_count >= 30
        and coverage_pct >= 70.0
        and consistency == "strong"
        and max_allowed == "HIGH"
    ):
        return "HIGH"

    if (
        supporting_count >= 10
        and coverage_pct >= 40.0
        and consistency in ("strong", "moderate")
    ):
        return "MEDIUM"

    return "LOW"


def aggregate_dimension_confidence(dimension_tags: Sequence[ConfidenceTag]) -> ConfidenceTag:
    """Conservatively aggregate findings inside one core dimension (missing -> LOW)."""
    if not dimension_tags:
        return "LOW"
    return min(dimension_tags, key=lambda tag: _CONFIDENCE_RANK[tag])


def derive_overall_confidence(
    analysed_count: int,
    degraded_mode: bool,
    demand_tags: Sequence[ConfidenceTag],
    compensation_tags: Sequence[ConfidenceTag],
    skills_tags: Sequence[ConfidenceTag],
    all_insight_tags: Sequence[ConfidenceTag] = (),
) -> ConfidenceTag:
    """Conservatively derive ``overall_confidence`` without masking weak dimensions (D-12)."""
    if degraded_mode or analysed_count < 10:
        return "LOW"

    core_dimension_tags = [
        aggregate_dimension_confidence(demand_tags),
        aggregate_dimension_confidence(compensation_tags),
        aggregate_dimension_confidence(skills_tags),
    ]

    low_core_count = sum(1 for tag in core_dimension_tags if tag == "LOW")
    if low_core_count > 1:
        return "LOW"
    if low_core_count > 0:
        return "MEDIUM"

    if (
        analysed_count >= 30
        and all(tag == "HIGH" for tag in core_dimension_tags)
        and (
            not all_insight_tags
            or sum(1 for tag in all_insight_tags if tag == "HIGH") >= (len(all_insight_tags) / 2.0)
        )
    ):
        return "HIGH"

    return "MEDIUM"


def apply_confidence_downgrade(
    deterministic_tag: ConfidenceTag,
    candidate_narrative_tag: ConfidenceTag | None,
) -> ConfidenceTag:
    """Enforce one-way safeguard: LLM narrative may downgrade, never upgrade confidence."""
    if candidate_narrative_tag is None:
        return deterministic_tag
    if _CONFIDENCE_RANK[candidate_narrative_tag] < _CONFIDENCE_RANK[deterministic_tag]:
        return candidate_narrative_tag
    return deterministic_tag


def _count_usable_skill_postings(
    filtered_postings: Sequence[PostingRecordState],
    extracted_skills: Sequence[PostingSkillExtractionState],
) -> tuple[int, bool]:
    if not filtered_postings:
        return 0, False
    if extracted_skills:
        usable = sum(
            1
            for item in extracted_skills
            if str(_get_field(item, "extraction_status", "")) in ("ok", "partial")
        )
        failed = sum(
            1
            for item in extracted_skills
            if str(_get_field(item, "extraction_status", "")) == "failed"
        )
        return min(usable, len(filtered_postings)), failed > (len(filtered_postings) * 0.25)

    usable_from_text = sum(
        1
        for posting in filtered_postings
        if str(_get_field(posting, "description", "") or "").strip()
    )
    return usable_from_text, False


def _count_dated_postings(filtered_postings: Sequence[PostingRecordState]) -> int:
    return sum(1 for p in filtered_postings if _get_field(p, "created_at", None) is not None)


def _compute_verified_closed_disclosed_count(
    filtered_postings: Sequence[PostingRecordState],
    compensation: CompensationStats,
) -> int:
    if not filtered_postings:
        return 0
    # Use exact posting attributes when available to align verified closed-range + known period.
    count = 0
    for p in filtered_postings:
        smin = _get_field(p, "salary_min", None)
        smax = _get_field(p, "salary_max", None)
        pred = _get_field(p, "salary_is_predicted", None)
        period = str(_get_field(p, "salary_period", "unknown") or "unknown")
        if (
            pred is False
            and period != "unknown"
            and isinstance(smin, (int, float))
            and not isinstance(smin, bool)
            and isinstance(smax, (int, float))
            and not isinstance(smax, bool)
            and smin > 0
            and smax >= smin
        ):
            count += 1
    if count > 0 or compensation.median_salary is None:
        return count
    # Fallback if caller provided synthetic CompensationStats without detailed posting salary fields
    return max(0, compensation.disclosed_salary_count - compensation.unknown_period_excluded_count)


def evaluate_market_confidence(
    *,
    filtered_postings: Sequence[PostingRecordState],
    demand: DemandStats,
    compensation: CompensationStats,
    skills: Sequence[NormalizedSkillFrequency],
    extracted_skills: Sequence[PostingSkillExtractionState] = (),
    truncated_description_pct: float = 0.0,
    analysis_mode: AnalysisMode = "normal",
    degraded_mode: bool = False,
) -> ConfidenceAssessmentBundle:
    """Evaluate per-dimension and overall D-12 confidence factors deterministically."""
    analysed = demand.analysed_postings_count
    is_degraded = degraded_mode or analysis_mode != "normal" or analysed < 10

    employer_identifiable = max(0, analysed - demand.missing_company_count)
    dated_count = _count_dated_postings(filtered_postings)
    employer_cov_pct = (employer_identifiable / analysed) * 100.0 if analysed > 0 else 0.0
    date_cov_pct = (dated_count / analysed) * 100.0 if analysed > 0 else 0.0

    demand_consistency = classify_demand_consistency(
        employer_coverage_pct=employer_cov_pct,
        timestamp_coverage_pct=date_cov_pct,
        recent_postings_share_pct=demand.recent_postings_share_pct,
    )
    demand_supporting = min(employer_identifiable, dated_count) if analysed > 0 else 0
    demand_signal = min(employer_identifiable, dated_count) if analysed > 0 else 0
    demand_tag = classify_insight_confidence(
        supporting_count=demand_supporting,
        signal_bearing_count=demand_signal,
        eligible_count=analysed,
        consistency=demand_consistency,
        degraded_mode=is_degraded,
        insight_kind="demand",
    )

    verified_disclosed = _compute_verified_closed_disclosed_count(filtered_postings, compensation)
    comp_consistency = classify_compensation_consistency(
        compensation.p25_salary,
        compensation.median_salary,
        compensation.p75_salary,
    )
    comp_tag = classify_insight_confidence(
        supporting_count=verified_disclosed,
        signal_bearing_count=verified_disclosed,
        eligible_count=analysed,
        consistency=comp_consistency,
        degraded_mode=is_degraded,
        insight_kind="compensation",
        salary_available_count=compensation.salary_available_count,
        predicted_salary_count=compensation.predicted_salary_count,
        unknown_classification_salary_count=compensation.unknown_classification_salary_count,
    )

    usable_skills_count, has_material_caveat = _count_usable_skill_postings(
        filtered_postings, extracted_skills
    )
    if skills and usable_skills_count > 0:
        top_skill = skills[0]
        top_skill_usable_pct = min(
            100.0, (top_skill.posting_count / usable_skills_count) * 100.0
        )
        coherent_recurring = derive_coherent_recurring_skills(skills, usable_skills_count)
        skill_consistency = classify_skill_consistency(
            top_skill_usable_pct,
            usable_skills_count,
            description_truncated_pct=truncated_description_pct,
            has_material_extraction_caveat=has_material_caveat,
            has_coherent_recurring_skills=coherent_recurring,
        )
        skill_supporting = top_skill.posting_count
    else:
        skill_consistency = "weak"
        skill_supporting = 0

    skill_tag = classify_insight_confidence(
        supporting_count=skill_supporting,
        signal_bearing_count=usable_skills_count,
        eligible_count=analysed,
        consistency=skill_consistency,
        degraded_mode=is_degraded,
        insight_kind="skill",
        description_truncated_pct=truncated_description_pct,
    )

    overall = derive_overall_confidence(
        analysed_count=analysed,
        degraded_mode=is_degraded,
        demand_tags=[demand_tag] if analysed > 0 else [],
        compensation_tags=[comp_tag] if verified_disclosed > 0 else [],
        skills_tags=[skill_tag] if skills else [],
        all_insight_tags=[demand_tag, comp_tag, skill_tag] if analysed > 0 else ["LOW"],
    )

    consistency_note = (
        f"Demand={demand_consistency} (employer_cov={employer_cov_pct:.1f}%, "
        f"date_cov={date_cov_pct:.1f}%); "
        f"Compensation={comp_consistency} (verified_disclosed={verified_disclosed}/{analysed}); "
        f"Skills={skill_consistency} (truncated={truncated_description_pct:.1f}%)."
    )

    factors = ConfidenceFactors(
        evidence_quantity=analysed,
        salary_disclosure_pct=compensation.disclosure_pct,
        description_truncated_pct=truncated_description_pct,
        consistency_note=consistency_note,
        recommended_baseline_confidence=overall,
    )

    return ConfidenceAssessmentBundle(
        confidence_factors=factors,
        overall_confidence=overall,
        demand_confidence=demand_tag,
        compensation_confidence=comp_tag,
        skills_confidence=skill_tag,
        usable_skill_postings_count=usable_skills_count,
        verified_disclosed_salary_count=verified_disclosed,
        employer_identifiable_count=employer_identifiable,
        dated_postings_count=dated_count,
    )


def _posting_to_evidence_ref(posting: PostingRecordState) -> EvidenceReference:
    pid = str(_get_field(posting, "posting_id", "") or "").strip()
    title = str(_get_field(posting, "title", "") or "").strip() or "Job Posting"
    company = _get_field(posting, "company", None)
    redirect_url = _get_field(posting, "redirect_url", None)
    return EvidenceReference(
        posting_id=pid,
        title=title,
        company=company if isinstance(company, str) else None,
        redirect_url=redirect_url if isinstance(redirect_url, str) else None,
    )


def build_deterministic_insights(
    *,
    role: str,
    location: str,
    filtered_postings: Sequence[PostingRecordState],
    demand: DemandStats,
    compensation: CompensationStats,
    skills: Sequence[NormalizedSkillFrequency],
    confidence_bundle: ConfidenceAssessmentBundle,
    extracted_skills: Sequence[PostingSkillExtractionState] = (),
    analysis_mode: AnalysisMode = "normal",
    max_refs_per_insight: int = 3,
) -> list[MarketInsight]:
    """Build Section E ``MarketInsight`` items with finding-specific counts and citations."""
    analysed = demand.analysed_postings_count
    if analysis_mode == "degraded_zero" or analysed == 0 or not filtered_postings:
        return [
            MarketInsight(
                finding=(
                    f"Zero relevant postings were retrieved for {role} in {location} after bounded "
                    "search broadening; market demand, skill frequencies, and pay cannot be verified."
                ),
                confidence="LOW",
                supporting_postings_count=0,
                evidence_references=[],
            )
        ]

    insights: list[MarketInsight] = []

    # 1. Demand & employer activity insight
    demand_refs: list[EvidenceReference] = []
    if demand.top_employers:
        top_emp_lower = demand.top_employers[0].employer.lower()
        for posting in filtered_postings:
            comp_name = str(_get_field(posting, "company", "") or "").strip().lower()
            if comp_name == top_emp_lower:
                demand_refs.append(_posting_to_evidence_ref(posting))
                if len(demand_refs) >= max_refs_per_insight:
                    break
    if not demand_refs:
        demand_refs = [_posting_to_evidence_ref(p) for p in filtered_postings[:max_refs_per_insight]]

    if demand.top_employers:
        top_emp = demand.top_employers[0]
        demand_finding = (
            f"Active demand across {analysed} unique postings includes {len(demand.top_employers)} "
            f"tracked hiring employers, led by {top_emp.employer} ({top_emp.posting_count} "
            f"postings, {top_emp.share_pct:.1f}% share)."
        )
        demand_support = confidence_bundle.employer_identifiable_count or analysed
    else:
        demand_finding = (
            f"{analysed} unique relevant postings were analysed, though employer company names "
            "were omitted across most records."
        )
        demand_support = analysed

    insights.append(
        MarketInsight(
            finding=demand_finding,
            confidence=confidence_bundle.demand_confidence,
            supporting_postings_count=demand_support,
            evidence_references=demand_refs,
        )
    )

    # 2. Compensation insight (finding-specific verified disclosed count; never uses analysed count)
    verified_count = confidence_bundle.verified_disclosed_salary_count
    comp_refs: list[EvidenceReference] = []
    for p in filtered_postings:
        if _get_field(p, "salary_is_predicted", None) is False and (
            _get_field(p, "salary_min", None) is not None
            or _get_field(p, "salary_max", None) is not None
        ):
            comp_refs.append(_posting_to_evidence_ref(p))
            if len(comp_refs) >= max_refs_per_insight:
                break
    if not comp_refs:
        comp_refs = [_posting_to_evidence_ref(p) for p in filtered_postings[:max_refs_per_insight]]

    if (
        verified_count > 0
        and compensation.median_salary is not None
        and compensation.reporting_currency is not None
    ):
        comp_finding = (
            f"Employer-disclosed closed-range compensation ({verified_count} verified posting(s), "
            f"{compensation.disclosure_pct:.1f}% disclosure) reports median "
            f"{compensation.reporting_currency} {compensation.median_salary:,.0f} "
            f"({compensation.salary_period} basis)."
        )
        comp_support = verified_count
    elif compensation.disclosed_salary_count > 0:
        comp_finding = (
            f"{compensation.disclosed_salary_count} posting(s) disclose numeric pay, but missing "
            "pay periods or open-ended single bounds prevent verified median/IQR benchmarking."
        )
        comp_support = compensation.disclosed_salary_count
    elif compensation.predicted_salary_count > 0:
        comp_finding = (
            f"No employer-disclosed salaries were present; {compensation.predicted_salary_count} "
            f"posting(s) ({compensation.predicted_share_pct:.1f}%) carry Adzuna-predicted estimates "
            "excluded from verified benchmarks."
        )
        comp_support = compensation.predicted_salary_count
    else:
        comp_finding = (
            f"None of the {analysed} analysed postings disclose numeric compensation data."
        )
        comp_support = analysed

    insights.append(
        MarketInsight(
            finding=comp_finding,
            confidence=confidence_bundle.compensation_confidence,
            supporting_postings_count=comp_support,
            evidence_references=comp_refs,
        )
    )

    # 3. Skills insight (finding-specific top skill count; truncated caps respected)
    if skills:
        top_skill = skills[0]
        matching_ids: set[str] = set()
        if extracted_skills:
            variants_lower = {v.lower() for v in [top_skill.skill_name, *top_skill.merged_variants]}
            for ext in extracted_skills:
                pid = str(_get_field(ext, "posting_id", "")).strip()
                raw_list = _get_field(ext, "raw_skills", ()) or ()
                if any(isinstance(r, str) and r.strip().lower() in variants_lower for r in raw_list):
                    matching_ids.add(pid)

        skill_refs = [
            _posting_to_evidence_ref(p)
            for p in filtered_postings
            if str(_get_field(p, "posting_id", "")).strip() in matching_ids
        ][:max_refs_per_insight]
        if not skill_refs:
            skill_refs = [_posting_to_evidence_ref(p) for p in filtered_postings[:max_refs_per_insight]]

        top_list = ", ".join(f"{s.skill_name} ({s.posting_count}/{analysed})" for s in skills[:3])
        skill_finding = (
            f"Top normalized technical skills across analysed descriptions include {top_list}."
        )
        insights.append(
            MarketInsight(
                finding=skill_finding,
                confidence=confidence_bundle.skills_confidence,
                supporting_postings_count=top_skill.posting_count,
                evidence_references=skill_refs,
            )
        )

    return insights
