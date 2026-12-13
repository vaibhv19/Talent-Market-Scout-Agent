"""Evidence-grounded Section F hiring recommendations service (Task 52, D-14).

Enforces ``Decision D-14 — RESOLVED: User approved``:
- ``suggested_job_title``: Uses clarified ``effective_role`` as primary title without
  silently altering specialization or seniority, preserving scalar ``str`` schema.
- ``recommended_salary_band``: Requires minimum ``3`` verified employer-disclosed,
  closed-range salary records (``D-05``, ``D-10``) in consistent currency & period;
  below ``3`` returns exact ``"Insufficient disclosed salary data"``; formats
  ``P25-P75`` and preserves equal ``P25 == P75`` bounds transparently.
- ``skills_to_emphasize``: Up to ``5`` technical skills ranked descending by posting
  frequency strictly from normalized ``TalentMarketBrief.skills`` (``D-03`` excludes
  soft skills), returning ``[]`` safely in ``degraded_zero``.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
import re

from pydantic import BaseModel

from talent_scout.schemas.analytics import CompensationStats, NormalizedSkillFrequency
from talent_scout.schemas.brief import (
    INSUFFICIENT_DISCLOSED_SALARY_TEXT,
    HiringRecommendations,
)
from talent_scout.schemas.state import AnalysisMode, PostingRecordState
from talent_scout.services.skill_normalization import GENERIC_SOFT_SKILL_ALIASES

MIN_DISCLOSED_RECORDS_FOR_BAND: int = 3
MAX_RECOMMENDED_SKILLS: int = 5

_PERIOD_UNIT_LABEL: dict[str, str] = {
    "annual": "year",
    "monthly": "month",
    "hourly": "hour",
}

_SENIORITY_MODIFIERS: frozenset[str] = frozenset(
    {
        "intern",
        "junior",
        "jr",
        "entry",
        "mid",
        "senior",
        "sr",
        "lead",
        "staff",
        "principal",
        "director",
        "vp",
        "head",
        "chief",
        "architect",
    }
)

_ALLOWED_SUFFIX_VARIANT_TOKENS: frozenset[str] = frozenset(
    {"i", "ii", "iii", "iv", "1", "2", "3", "4"}
)

_SOFT_CANONICAL_NAMES: frozenset[str] = frozenset(
    v.lower() for v in GENERIC_SOFT_SKILL_ALIASES.values()
)


def _get_title(posting: PostingRecordState) -> str:
    if isinstance(posting, BaseModel):
        return str(getattr(posting, "title", "") or "").strip()
    if isinstance(posting, Mapping):
        return str(posting.get("title", "") or "").strip()
    return str(getattr(posting, "title", "") or "").strip()


def _seniority_tokens(text: str) -> set[str]:
    tokens = set(re.findall(r"[a-z]+", text.lower()))
    return tokens & _SENIORITY_MODIFIERS


def build_suggested_job_title(
    effective_role: str,
    *,
    filtered_postings: Sequence[PostingRecordState] = (),
    seniority: str | None = None,
    max_variants: int = 2,
) -> str:
    """Build scalar ``suggested_job_title`` anchored on clarified ``effective_role`` (D-14)."""
    primary = re.sub(r"\s+", " ", (effective_role or "").strip())
    if not primary:
        raise ValueError("effective_role must not be empty when building suggested_job_title.")

    expected_seniority = _seniority_tokens(primary)
    if seniority and seniority.strip():
        expected_seniority |= _seniority_tokens(seniority)

    primary_tokens = set(re.findall(r"[a-z0-9+#.]+", primary.lower()))
    if not filtered_postings or not primary_tokens:
        return primary

    variant_counts: Counter[str] = Counter()
    variant_display: dict[str, str] = {}
    for posting in filtered_postings:
        raw_title = re.sub(r"\s+", " ", _get_title(posting))
        if not raw_title:
            continue
        cleaned_title = re.split(r"\s[-|–—/(]\s", raw_title, maxsplit=1)[0].strip()
        if not cleaned_title:
            continue
        lowered = cleaned_title.lower()
        if lowered == primary.lower():
            continue
        # Never introduce a differing seniority level or unrelated specialization.
        if _seniority_tokens(cleaned_title) - expected_seniority:
            continue
        candidate_tokens = set(re.findall(r"[a-z0-9+#.]+", lowered))
        if not primary_tokens.issubset(candidate_tokens):
            continue
        extra_tokens = candidate_tokens - primary_tokens
        if not extra_tokens.issubset(_ALLOWED_SUFFIX_VARIANT_TOKENS):
            continue
        variant_counts[lowered] += 1
        variant_display.setdefault(lowered, cleaned_title)

    recurring = [
        variant_display[key]
        for key, count in sorted(variant_counts.items(), key=lambda item: (-item[1], item[0]))
        if count >= 2
    ][:max_variants]

    if recurring:
        return f"{primary} (recurring market phrasing: {', '.join(recurring)})"
    return primary


def build_recommended_salary_band(
    compensation: CompensationStats,
    *,
    verified_disclosed_salary_count: int | None = None,
    min_disclosed_records: int = MIN_DISCLOSED_RECORDS_FOR_BAND,
) -> str:
    """Format P25-P75 salary band only when >= 3 closed-range disclosed records exist (D-14)."""
    if min_disclosed_records < 1:
        raise ValueError("min_disclosed_records must be >= 1.")

    eligible_count = (
        verified_disclosed_salary_count
        if verified_disclosed_salary_count is not None
        else max(0, compensation.disclosed_salary_count - compensation.unknown_period_excluded_count)
    )

    if (
        eligible_count < min_disclosed_records
        or compensation.total_postings_analysed <= 0
        or compensation.reporting_currency is None
        or compensation.salary_period == "unknown"
        or compensation.p25_salary is None
        or compensation.p75_salary is None
        or compensation.median_salary is None
        or compensation.p75_salary < compensation.p25_salary
    ):
        return INSUFFICIENT_DISCLOSED_SALARY_TEXT

    unit = _PERIOD_UNIT_LABEL.get(compensation.salary_period)
    if unit is None:
        return INSUFFICIENT_DISCLOSED_SALARY_TEXT

    p25 = compensation.p25_salary
    p75 = compensation.p75_salary
    cur = compensation.reporting_currency

    if p25 == p75:
        return (
            f"{cur} {p25:,.0f} - {p75:,.0f} per {unit} "
            f"(equal P25/P75 employer-disclosed bounds across {eligible_count} closed-range postings)"
        )

    return (
        f"{cur} {p25:,.0f} - {p75:,.0f} per {unit} "
        f"(middle 50% employer-disclosed range across {eligible_count} closed-range postings)"
    )


def select_skills_to_emphasize(
    skills: Sequence[NormalizedSkillFrequency],
    *,
    soft_skills: Sequence[NormalizedSkillFrequency] = (),
    analysis_mode: AnalysisMode = "normal",
    max_skills: int = MAX_RECOMMENDED_SKILLS,
) -> list[str]:
    """Select up to 5 ranked technical skills strictly excluding soft skills (D-03, D-14)."""
    if analysis_mode == "degraded_zero" or not skills or max_skills <= 0:
        return []

    soft_names = _SOFT_CANONICAL_NAMES | {s.skill_name.lower() for s in soft_skills}
    ordered = sorted(skills, key=lambda item: (-item.posting_count, item.skill_name.lower()))

    selected: list[str] = []
    seen: set[str] = set()
    for entry in ordered:
        key = entry.skill_name.strip().lower()
        if not key or key in soft_names or key in seen:
            continue
        seen.add(key)
        selected.append(entry.skill_name.strip())
        if len(selected) >= min(max_skills, MAX_RECOMMENDED_SKILLS):
            break
    return selected


def build_hiring_recommendations(
    *,
    effective_role: str,
    compensation: CompensationStats,
    skills: Sequence[NormalizedSkillFrequency],
    soft_skills: Sequence[NormalizedSkillFrequency] = (),
    filtered_postings: Sequence[PostingRecordState] = (),
    seniority: str | None = None,
    verified_disclosed_salary_count: int | None = None,
    analysis_mode: AnalysisMode = "normal",
) -> HiringRecommendations:
    """Construct validated Section F ``HiringRecommendations`` strictly under D-14."""
    title = build_suggested_job_title(
        effective_role=effective_role,
        filtered_postings=filtered_postings if analysis_mode != "degraded_zero" else (),
        seniority=seniority,
    )
    band = build_recommended_salary_band(
        compensation,
        verified_disclosed_salary_count=verified_disclosed_salary_count,
    )
    emphasized = select_skills_to_emphasize(
        skills,
        soft_skills=soft_skills,
        analysis_mode=analysis_mode,
    )
    return HiringRecommendations(
        suggested_job_title=title,
        recommended_salary_band=band,
        skills_to_emphasize=emphasized,
    )
