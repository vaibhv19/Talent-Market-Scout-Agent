"""Evidence traceability, source verification, and Adzuna attribution helpers (Task 56).

Enforces ``FR-18``, ``FR-22``, ``NFR-03``, ``NFR-08``, ``D-05``, ``D-10``, and ``D-14``:
- Verifies every ``EvidenceReference`` resolves strictly to an actual posting inside
  ``filtered_postings``, ensuring matching ``posting_id`` and exact source ``redirect_url``
  (rejecting/stripping fabricated IDs or mismatched URLs with explicit visibility warnings).
- Verifies supporting posting counts never exceed unique analysed postings and never rely
  on raw duplicate counts or raw Adzuna index totals.
- Preserves ``D-05`` / ``D-10`` salary eligibility rules across rendered brief outputs.
- Enforces explicit Adzuna attribution and preserved ``redirect_url`` references.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from pydantic import BaseModel

from talent_scout.schemas.brief import (
    DEFAULT_ADZUNA_ATTRIBUTION,
    INSUFFICIENT_DISCLOSED_SALARY_TEXT,
    EvidenceReference,
    MarketInsight,
    RunNotes,
    TalentMarketBrief,
)
from talent_scout.schemas.state import PostingRecordState
from talent_scout.services.recommendations import (
    MAX_RECOMMENDED_SKILLS,
    MIN_DISCLOSED_RECORDS_FOR_BAND,
)


@dataclass(frozen=True)
class EvidenceAuditResult:
    """Outcome of traceability sanitization and brief-wide integrity audit."""

    insights: list[MarketInsight]
    run_notes: RunNotes
    warnings: list[str]
    removed_reference_count: int


def _get_field(obj: object, name: str, default: object = None) -> object:
    if isinstance(obj, BaseModel):
        return getattr(obj, name, default)
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def index_filtered_postings(
    filtered_postings: Sequence[PostingRecordState],
) -> dict[str, EvidenceReference]:
    """Build a canonical lookup map ``posting_id -> EvidenceReference`` from ``filtered_postings``."""
    index: dict[str, EvidenceReference] = {}
    for posting in filtered_postings:
        pid = str(_get_field(posting, "posting_id", "") or "").strip()
        if not pid or pid in index:
            continue
        title = str(_get_field(posting, "title", "") or "").strip() or "Job Posting"
        raw_company = _get_field(posting, "company", None)
        company = raw_company.strip() if isinstance(raw_company, str) and raw_company.strip() else None
        raw_url = _get_field(posting, "redirect_url", None)
        redirect_url = raw_url.strip() if isinstance(raw_url, str) and raw_url.strip() else None
        index[pid] = EvidenceReference(
            posting_id=pid,
            title=title,
            company=company,
            redirect_url=redirect_url,
        )
    return index


def ensure_adzuna_attribution(run_notes: RunNotes) -> tuple[RunNotes, list[str]]:
    """Verify or enforce explicit Adzuna Jobs API source attribution inside ``RunNotes``."""
    warnings: list[str] = []
    attr = (run_notes.data_source_attribution or "").strip()
    if "adzuna" not in attr.lower():
        warnings.append(
            "RunNotes.data_source_attribution lacked explicit 'Adzuna' citation; restored default Adzuna attribution."
        )
        updated = run_notes.model_copy(
            update={"data_source_attribution": DEFAULT_ADZUNA_ATTRIBUTION}
        )
        return updated, warnings
    return run_notes, warnings


def sanitize_insight_evidence_references(
    insights: Sequence[MarketInsight],
    filtered_postings: Sequence[PostingRecordState],
    *,
    fallback_refs_limit: int = 3,
) -> tuple[list[MarketInsight], list[str], int]:
    """Verify every ``EvidenceReference`` resolves strictly to ``filtered_postings``.

    - Drops fabricated ``posting_id`` references not in ``filtered_postings``.
    - Replaces drifted ``redirect_url`` / ``title`` / ``company`` values with exact
      source posting metadata from ``filtered_postings`` while logging a visible warning.
    - Deduplicates references within the same insight by ``posting_id``.
    - Caps ``supporting_postings_count`` cleanly to ``<= len(source_index)`` and
      attaches verified fallback references if all candidate references were invalid
      on a non-zero sample (or zeroes supporting count cleanly when sample is empty).
    """
    source_index = index_filtered_postings(filtered_postings)
    unique_count = len(source_index)
    ordered_source_refs = list(source_index.values())

    sanitized_insights: list[MarketInsight] = []
    warnings: list[str] = []
    removed_count = 0

    for idx, insight in enumerate(insights):
        support_count = insight.supporting_postings_count
        if support_count > unique_count:
            warnings.append(
                f"insights[{idx}]: Clamped supporting_postings_count from {support_count} "
                f"to unique filtered_postings count {unique_count}."
            )
            support_count = unique_count

        valid_refs: list[EvidenceReference] = []
        seen_ids: set[str] = set()

        for ref in insight.evidence_references:
            source_ref = source_index.get(ref.posting_id)
            if source_ref is None:
                removed_count += 1
                warnings.append(
                    f"insights[{idx}]: Removed unverified evidence reference posting_id={ref.posting_id!r} "
                    "(not present in filtered_postings)."
                )
                continue
            if ref.posting_id in seen_ids:
                continue
            seen_ids.add(ref.posting_id)

            if ref.redirect_url != source_ref.redirect_url:
                warnings.append(
                    f"insights[{idx}]: Corrected mismatched redirect_url for posting_id={ref.posting_id!r} "
                    "to exact source posting URL."
                )
            valid_refs.append(source_ref)

        if unique_count == 0:
            sanitized_insights.append(
                MarketInsight(
                    finding=insight.finding,
                    confidence="LOW",
                    supporting_postings_count=0,
                    evidence_references=[],
                )
            )
            continue

        if support_count > 0 and not valid_refs:
            valid_refs = ordered_source_refs[:fallback_refs_limit]
            warnings.append(
                f"insights[{idx}]: Supplied {len(valid_refs)} verified fallback reference(s) from "
                "filtered_postings after candidate references failed validation."
            )

        sanitized_insights.append(
            MarketInsight(
                finding=insight.finding,
                confidence=insight.confidence,
                supporting_postings_count=support_count,
                evidence_references=valid_refs,
            )
        )

    return sanitized_insights, warnings, removed_count


def assert_brief_evidence_integrity(
    brief: TalentMarketBrief,
    filtered_postings: Sequence[PostingRecordState],
    *,
    verified_disclosed_salary_count: int | None = None,
) -> list[str]:
    """Validate brief-wide traceability, Adzuna attribution, and D-05/D-10/D-14 invariants.

    Raises ``ValueError`` if any invalid evidence reference, fabricated supporting count,
    missing Adzuna attribution, or salary-policy breach survives sanitization.
    """
    source_index = index_filtered_postings(filtered_postings)
    unique_count = len(source_index)

    if brief.demand_and_volume.analysed_postings_count != unique_count:
        raise ValueError(
            f"demand_and_volume.analysed_postings_count ({brief.demand_and_volume.analysed_postings_count}) "
            f"must match unique filtered_postings count ({unique_count})."
        )

    if "adzuna" not in brief.run_notes.data_source_attribution.lower():
        raise ValueError("RunNotes.data_source_attribution must explicitly cite Adzuna.")

    for idx, insight in enumerate(brief.insights):
        if insight.supporting_postings_count > unique_count:
            raise ValueError(
                f"insights[{idx}].supporting_postings_count ({insight.supporting_postings_count}) "
                f"exceeds unique filtered_postings count ({unique_count})."
            )
        for ref in insight.evidence_references:
            source_ref = source_index.get(ref.posting_id)
            if source_ref is None:
                raise ValueError(
                    f"insights[{idx}] references unknown posting_id={ref.posting_id!r}."
                )
            if ref.redirect_url != source_ref.redirect_url:
                raise ValueError(
                    f"insights[{idx}] redirect_url mismatch for posting_id={ref.posting_id!r}."
                )

    for skill in brief.skills:
        if skill.posting_count > unique_count:
            raise ValueError(
                f"Skill {skill.skill_name!r} count ({skill.posting_count}) exceeds {unique_count}."
            )

    comp = brief.compensation
    if comp.disclosed_salary_count + comp.predicted_salary_count + comp.unknown_classification_salary_count != comp.salary_available_count:
        raise ValueError(
            "CompensationStats counts violated disclosed + predicted + unknown == salary_available."
        )
    if (
        (verified_disclosed_salary_count is not None and verified_disclosed_salary_count < MIN_DISCLOSED_RECORDS_FOR_BAND)
        or comp.disclosed_salary_count < MIN_DISCLOSED_RECORDS_FOR_BAND
    ):
        if brief.recommendations.recommended_salary_band != INSUFFICIENT_DISCLOSED_SALARY_TEXT:
            raise ValueError(
                "Decision D-14 violation: recommended_salary_band must equal "
                f"{INSUFFICIENT_DISCLOSED_SALARY_TEXT!r} when < 3 verified disclosed closed-range records exist."
            )

    if len(brief.recommendations.skills_to_emphasize) > MAX_RECOMMENDED_SKILLS:
        raise ValueError("Decision D-14 violation: skills_to_emphasize exceeds 5 entries.")

    notes_warnings: list[str] = []
    if comp.predicted_salary_count > 0 and comp.disclosed_salary_count == 0 and comp.median_salary is not None:
        raise ValueError("Decision D-10 violation: predicted salaries leaked into primary median_salary.")

    return notes_warnings


def audit_and_enforce_brief_evidence(
    *,
    insights: Sequence[MarketInsight],
    run_notes: RunNotes,
    filtered_postings: Sequence[PostingRecordState],
) -> EvidenceAuditResult:
    """Run full pre-assembly sanitization across insights and Adzuna attribution."""
    sanitized_insights, ref_warnings, removed_count = sanitize_insight_evidence_references(
        insights,
        filtered_postings,
    )
    verified_notes, attr_warnings = ensure_adzuna_attribution(run_notes)
    all_warnings = [*ref_warnings, *attr_warnings]
    if all_warnings:
        existing = list(verified_notes.data_limitations)
        seen = {item.lower() for item in existing}
        for warn in all_warnings:
            if warn.lower() not in seen:
                seen.add(warn.lower())
                existing.append(warn)
        verified_notes = verified_notes.model_copy(update={"data_limitations": existing})

    return EvidenceAuditResult(
        insights=sanitized_insights,
        run_notes=verified_notes,
        warnings=all_warnings,
        removed_reference_count=removed_count,
    )
