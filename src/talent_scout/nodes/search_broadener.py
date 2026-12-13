"""Bounded search-broadening LangGraph node (Task 43, FR-12, Decision D-09).

Aligned with ``docs/SEARCH_SUFFICIENCY_RULES.md`` §3–§4, §8–§9 and ``docs/STATE_SCHEMA.md`` §3.7:
- Executes at most 2 deterministic broadening retries (``Retry 1`` then ``Retry 2``).
- Preserves ``EssentialConstraints`` (never weakens locked location, locked tech/role,
  or locked work mode) and never switches Adzuna ``country_code``.
- Increments ``retry_count`` only when a valid non-duplicate candidate ``SearchPlan`` is
  actually produced for execution.
- Stops early without spending API quota when Retry 1/2 has no valid candidate, routing cleanly
  to degraded analysis (``degraded_sparse`` or ``degraded_zero``).
"""

from __future__ import annotations

from datetime import datetime, timezone

from pydantic import ValidationError

from talent_scout.schemas.search import (
    D04_DEFAULT_TARGET_POSTING_COUNT,
    D04_MAX_RESULTS_PER_PAGE,
    SearchPlan,
)
from talent_scout.schemas.state import AgentState, BroadeningHistoryEntry, RunNoteEvent
from talent_scout.services.broadening import (
    collect_executed_query_signatures,
    lookup_expanded_location,
    lookup_parent_discipline,
    lookup_safe_synonyms,
    select_next_broadening_step,
    strip_optional_seniority_modifiers,
)
from talent_scout.services.filtering import extract_essential_constraints
from talent_scout.services.sufficiency import MAX_BROADENING_RETRIES
from talent_scout.utils.redaction import redact_secrets


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _coerce_plan(state: AgentState) -> SearchPlan:
    raw_plan = state.get("search_plan")
    if isinstance(raw_plan, SearchPlan):
        return raw_plan
    if isinstance(raw_plan, dict):
        return SearchPlan.model_validate(raw_plan)
    raise ValueError("SearchPlan is missing from AgentState before search_broadener.")


def _stop_broadening_degraded(
    state: AgentState,
    *,
    retry_count: int,
    reason: str,
) -> dict[str, object]:
    filtered_count = len(state.get("filtered_postings") or ())
    analysis_mode = "degraded_sparse" if filtered_count > 0 else "degraded_zero"
    now = _utc_now_iso()
    event: RunNoteEvent = {
        "event_id": f"search_broadener_stop_r{retry_count}",
        "stage": "search_broadener",
        "message": reason,
        "timestamp": now,
        "level": "warning",
    }
    return {
        "current_stage": "search_broadener",
        "degraded_mode": True,
        "analysis_mode": analysis_mode,
        "insufficiency_reason": reason,
        "run_notes": [event],
    }


def search_broadener_node(state: AgentState) -> dict[str, object]:
    """Select the next constraint-preserving broadening ``SearchPlan`` or stop cleanly."""
    retry_count = state.get("retry_count", 0)
    if isinstance(retry_count, bool) or not isinstance(retry_count, int) or retry_count < 0:
        return {
            "current_stage": "search_broadener",
            "run_status": "failed",
            "is_fatal_error": True,
            "errors": [f"Invalid retry_count {retry_count!r} in search_broadener."],
            "completed_at": state.get("completed_at") or _utc_now_iso(),
        }

    if retry_count >= MAX_BROADENING_RETRIES:
        return _stop_broadening_degraded(
            state,
            retry_count=retry_count,
            reason=(
                f"Maximum broadening retry limit ({MAX_BROADENING_RETRIES}) already reached; "
                "halting further retrieval without exceeding FR-12 budget."
            ),
        )

    try:
        current_plan = _coerce_plan(state)
    except (ValidationError, ValueError) as exc:
        safe_msg = redact_secrets(f"Cannot broaden search without valid SearchPlan: {exc}")
        return {
            "current_stage": "search_broadener",
            "run_status": "failed",
            "is_fatal_error": True,
            "errors": [safe_msg],
            "completed_at": state.get("completed_at") or _utc_now_iso(),
        }

    effective_role = (state.get("effective_role") or state.get("role") or current_plan.primary_query).strip()
    effective_location = (state.get("effective_location") or state.get("location") or current_plan.location_filter).strip()

    constraints = extract_essential_constraints(
        role=effective_role,
        additional_requirements=state.get("additional_requirements"),
        work_mode=state.get("work_mode"),  # type: ignore[arg-type]
        clarification_answers=state.get("clarification_answers"),
    )

    base_role_query = strip_optional_seniority_modifiers(effective_role)
    safe_synonyms = lookup_safe_synonyms(current_plan.primary_query, base_role_query=base_role_query)
    expanded_location = lookup_expanded_location(
        current_plan.location_filter,
        country_code=current_plan.country_code,
    )
    parent_discipline = lookup_parent_discipline(
        current_plan.primary_query,
        base_role_query=base_role_query,
    )
    executed_sigs = collect_executed_query_signatures(
        search_queries_executed=state.get("search_queries_executed") or (),
        current_plan=current_plan,
        broadening_history=state.get("broadening_history") or (),
    )

    has_optional_qualifiers = bool(
        current_plan.seniority_filter is not None
        or (current_plan.work_mode_filter is not None and not constraints.lock_work_mode)
    )

    candidate = select_next_broadening_step(
        retry_count,
        current_query=current_plan.primary_query,
        current_location=current_plan.location_filter,
        current_max_days_old=current_plan.max_days_old,
        has_optional_qualifiers=has_optional_qualifiers,
        base_role_query=base_role_query,
        safe_synonyms=safe_synonyms,
        expanded_location=expanded_location,
        parent_discipline_query=parent_discipline,
        executed_query_signatures=executed_sigs,
        constraints=constraints,
    )

    if candidate is None:
        return _stop_broadening_degraded(
            state,
            retry_count=retry_count,
            reason=(
                f"No valid, non-duplicate, constraint-preserving broadening step available for "
                f"Retry {retry_count + 1} (lock_location={constraints.lock_location}, "
                f"lock_exact_tech_or_role={constraints.lock_exact_tech_or_role}); "
                "halting broadening early without wasting API calls."
            ),
        )

    preserved_work_mode = (
        current_plan.work_mode_filter
        if constraints.lock_work_mode
        else (None if candidate.drop_optional_qualifiers else current_plan.work_mode_filter)
    )
    preserved_seniority = (
        current_plan.seniority_filter
        if constraints.lock_exact_tech_or_role
        else (None if candidate.drop_optional_qualifiers else current_plan.seniority_filter)
    )

    new_plan = SearchPlan(
        primary_query=candidate.primary_query,
        title_variants=list(candidate.title_variants) or [candidate.primary_query],
        country_code=current_plan.country_code,
        location_filter=candidate.location_filter,
        max_days_old=candidate.max_days_old,
        target_posting_count=min(current_plan.target_posting_count, D04_DEFAULT_TARGET_POSTING_COUNT),
        results_per_page=min(current_plan.results_per_page, D04_MAX_RESULTS_PER_PAGE),
        work_mode_filter=preserved_work_mode,
        seniority_filter=preserved_seniority,
        broadening_attempt=candidate.step_number,
        broadening_strategy=candidate.strategy_name,
    )

    history_entry: BroadeningHistoryEntry = {
        "attempt": candidate.step_number,
        "strategy": candidate.strategy_name,
        "previous_query": current_plan.primary_query,
        "new_query": new_plan.primary_query,
        "previous_location": current_plan.location_filter,
        "new_location": new_plan.location_filter,
        "reason": candidate.rationale,
    }
    now = _utc_now_iso()
    note: RunNoteEvent = {
        "event_id": f"search_broadener_step_{candidate.step_number}",
        "stage": "search_broadener",
        "message": candidate.rationale,
        "timestamp": now,
        "level": "info",
    }

    return {
        "current_stage": "search_broadener",
        "search_plan": new_plan,
        "retry_count": candidate.step_number,
        "broadening_history": [history_entry],
        "run_notes": [note],
    }
