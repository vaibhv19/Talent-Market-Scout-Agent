"""Deterministic market analytics LangGraph node (Tasks 46-48, NFR-02).

Combines Phase 5 deterministic Python analytics in one workflow stage:
- Task 46: Merge extracted per-posting skill batches and normalize technical vs soft skills
  while preserving ``D-03 Option A`` separation and once-per-posting counting (``FR-15``).
- Task 47: Compute ``DemandStats`` and description-truncation coverage rates.
- Task 48: Compute ``CompensationStats`` under ``D-01``, ``D-02``, ``D-05``, ``D-06``, and ``D-10``.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone

from pydantic import BaseModel

from talent_scout.schemas.analytics import NormalizedSkillFrequency
from talent_scout.schemas.state import (
    AgentState,
    PostingRecordState,
    RunNoteEvent,
)
from talent_scout.services.compensation import analyze_compensation
from talent_scout.services.confidence import evaluate_market_confidence
from talent_scout.services.demand_analytics import compute_demand_stats
from talent_scout.services.skill_normalization import (
    count_normalized_skills,
    merge_skill_extraction_batches,
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _extract_posting_id(posting: PostingRecordState) -> str:
    if isinstance(posting, BaseModel):
        return str(getattr(posting, "posting_id", "")).strip()
    if isinstance(posting, Mapping):
        return str(posting.get("posting_id", "")).strip()
    return str(getattr(posting, "posting_id", "")).strip()


def analytics_node(state: AgentState) -> dict[str, object]:
    """Compute deterministic skills, demand, truncation, and compensation analytics."""
    filtered_postings = list(state.get("filtered_postings") or ())
    raw_postings = list(state.get("raw_postings") or ())
    analysed_count = len(filtered_postings)
    duplicates_removed = int(state.get("duplicates_removed_count") or 0)
    irrelevant_removed = int(state.get("irrelevant_removed_count") or 0)
    raw_retrieved_count = (
        len(raw_postings)
        if raw_postings
        else analysed_count + duplicates_removed + irrelevant_removed
    )

    demand_result = compute_demand_stats(
        filtered_postings,
        api_total_count=state.get("api_total_count"),
        raw_retrieved_count=raw_retrieved_count,
        duplicates_removed_count=duplicates_removed,
        irrelevant_removed_count=irrelevant_removed,
    )

    comp_result = analyze_compensation(
        filtered_postings,
        reporting_currency=state.get("currency"),
    )

    updates: dict[str, object] = {
        "current_stage": "analytics",
        "demand_stats": demand_result.demand_stats.model_dump(),
        "truncated_description_count": demand_result.truncated_description_count,
        "truncated_description_pct": demand_result.truncated_description_pct,
        "compensation_stats": comp_result.compensation_stats.model_dump(),
    }

    extracted_skills = list(state.get("extracted_posting_skills") or ())
    confidence_extracted_skills = extracted_skills
    if state.get("analysis_mode") == "degraded_zero" or analysed_count == 0:
        updates["normalized_skill_counts"] = []
        updates["normalized_soft_skill_counts"] = []
        updates["skill_variant_merges"] = {}
        confidence_extracted_skills = []
    elif extracted_skills:
        valid_ids = {pid for p in filtered_postings if (pid := _extract_posting_id(p))}
        merged_extractions, merge_warnings = merge_skill_extraction_batches(
            [extracted_skills],
            valid_posting_ids=valid_ids,
        )
        confidence_extracted_skills = merged_extractions
        skill_result = count_normalized_skills(
            merged_extractions,
            total_postings_analysed=analysed_count,
            valid_posting_ids=valid_ids,
        )
        updates["normalized_skill_counts"] = [s.model_dump() for s in skill_result.skills]
        updates["normalized_soft_skill_counts"] = [
            s.model_dump() for s in skill_result.soft_skills
        ]
        updates["skill_variant_merges"] = skill_result.variant_merges
        all_skill_warnings = [*merge_warnings, *skill_result.warnings]
        if all_skill_warnings:
            updates["skill_extraction_warnings"] = all_skill_warnings

    # Populate D-12 confidence_factors & overall_confidence deterministically for Task 51+.
    normalized_tech_models = [
        NormalizedSkillFrequency.model_validate(item)
        for item in (updates.get("normalized_skill_counts") or state.get("normalized_skill_counts") or ())
    ]
    raw_mode = state.get("analysis_mode")
    effective_mode = (
        raw_mode
        if raw_mode in ("normal", "degraded_sparse", "degraded_zero")
        else ("degraded_zero" if analysed_count == 0 else ("degraded_sparse" if analysed_count < 10 else "normal"))
    )
    confidence_bundle = evaluate_market_confidence(
        filtered_postings=filtered_postings,
        demand=demand_result.demand_stats,
        compensation=comp_result.compensation_stats,
        skills=normalized_tech_models,
        extracted_skills=confidence_extracted_skills,
        truncated_description_pct=demand_result.truncated_description_pct,
        analysis_mode=effective_mode,
        degraded_mode=bool(state.get("degraded_mode", False)),
    )
    updates["confidence_factors"] = confidence_bundle.confidence_factors.model_dump()
    updates["overall_confidence"] = confidence_bundle.overall_confidence

    all_warnings = [*comp_result.warnings]
    if all_warnings:
        updates["warnings"] = all_warnings
    if comp_result.assumptions:
        updates["clarification_assumptions"] = comp_result.assumptions

    comp_stats = comp_result.compensation_stats
    has_retrieval_or_postings = bool(
        analysed_count > 0
        or state.get("api_requests_made", 0) > 0
        or state.get("raw_retrieval_batches")
    )
    if has_retrieval_or_postings:
        run_note: RunNoteEvent = {
            "event_id": f"analytics_n{analysed_count}_comp{comp_result.verified_signal_bearing_count}",
            "stage": "analytics",
            "message": (
                f"Computed deterministic analytics over {analysed_count} posting(s): "
                f"truncated={demand_result.truncated_description_pct}%, "
                f"disclosed_salaries={comp_stats.disclosed_salary_count} "
                f"(verified_median={comp_stats.median_salary}, currency={comp_stats.reporting_currency}), "
                f"predicted_salaries={comp_stats.predicted_salary_count}."
            ),
            "timestamp": _utc_now_iso(),
            "level": "warning" if all_warnings else "info",
        }
        updates["run_notes"] = [run_note]
    return updates
