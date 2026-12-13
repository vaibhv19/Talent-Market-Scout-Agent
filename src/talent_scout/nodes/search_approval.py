"""HITL search-plan approval node with interrupt(), Command(resume=...), and validation (Task 68, FR-25).

Pauses before Adzuna API retrieval when ``plan_approval_enabled=True`` so the user can
review, edit, approve, or cancel the generated ``SearchPlan`` with zero Adzuna calls.
Preserves essential constraints, read-only ``country_code``, and backward compatibility
for pre-seeded ``plan_approved`` stub-graph states.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import re
from typing import Any

from langgraph.types import interrupt
from pydantic import ValidationError

from talent_scout.schemas.search import D04_MAX_RESULTS_PER_PAGE, SearchPlan
from talent_scout.schemas.state import AgentState, RunNoteEvent
from talent_scout.services.filtering import (
    EssentialConstraints,
    extract_essential_constraints,
)
from talent_scout.utils.helpers import utc_now_iso
from talent_scout.utils.redaction import redact_secrets


@dataclass(frozen=True)
class NormalizedPlanApprovalDecision:
    """Validated user decision returned from the ``search_approval`` interrupt."""

    approved: bool
    updated_plan: SearchPlan
    modifications: list[str]


def _contains_whole_term(haystack: str, term: str) -> bool:
    escaped = re.escape(term.lower())
    pattern = rf"(?<![a-z0-9]){escaped}(?![a-z0-9])"
    return re.search(pattern, haystack.lower()) is not None


def _coerce_search_plan(raw_plan: object) -> SearchPlan:
    if isinstance(raw_plan, SearchPlan):
        return raw_plan
    if isinstance(raw_plan, Mapping):
        return SearchPlan.model_validate(dict(raw_plan))
    raise ValueError("SearchPlan is missing or invalid in AgentState before search_approval.")


def _extract_state_constraints(state: AgentState) -> EssentialConstraints:
    effective_role = (state.get("effective_role") or state.get("role") or "").strip()
    return extract_essential_constraints(
        role=effective_role,
        additional_requirements=state.get("additional_requirements"),
        work_mode=state.get("work_mode"),  # type: ignore[arg-type]
        clarification_answers=state.get("clarification_answers"),
    )


def _build_why_parameters(state: AgentState, plan: SearchPlan) -> str:
    effective_role = (state.get("effective_role") or state.get("role") or plan.primary_query).strip()
    effective_location = (
        state.get("effective_location") or state.get("location") or plan.location_filter
    ).strip()
    parts = [
        f"Targeting role '{effective_role}' in '{effective_location}'",
        f"mapped to Adzuna endpoint '{plan.country_code}'",
    ]
    if plan.seniority_filter:
        parts.append(f"seniority '{plan.seniority_filter}'")
    if plan.work_mode_filter:
        parts.append(f"work mode '{plan.work_mode_filter}'")
    if plan.max_days_old is not None:
        parts.append(f"recency window {plan.max_days_old} day(s)")
    assumptions = state.get("clarification_assumptions") or ()
    if assumptions:
        parts.append(f"with {len(assumptions)} clarification assumption(s) applied")
    return ", ".join(parts) + "."


def build_search_approval_interrupt_payload(state: AgentState) -> dict[str, object]:
    """Build a JSON-serializable ``interrupt()`` payload from ``AgentState``."""
    plan = _coerce_search_plan(state.get("search_plan"))
    constraints = _extract_state_constraints(state)

    return {
        "interrupt_type": "search_plan_approval",
        "plan_approval_required": True,
        "message": (
            "Review planned Adzuna search before fetching live postings. "
            "No Adzuna API requests have been made yet."
        ),
        "search_plan": plan.model_dump(),
        "why_parameters": _build_why_parameters(state, plan),
        "api_requests_made": int(state.get("api_requests_made") or 0),
        "constraints": {
            "lock_location": constraints.lock_location,
            "lock_exact_tech_or_role": constraints.lock_exact_tech_or_role,
            "lock_work_mode": constraints.lock_work_mode,
            "required_keywords": list(constraints.required_keywords),
            "required_work_mode": constraints.required_work_mode,
        },
    }


def _compute_plan_modifications(original: SearchPlan, updated: SearchPlan) -> list[str]:
    """Compute concise, deterministic audit diffs between original and edited ``SearchPlan``."""
    diffs: list[str] = []
    tracked_fields = (
        "primary_query",
        "title_variants",
        "location_filter",
        "max_days_old",
        "target_posting_count",
        "results_per_page",
        "work_mode_filter",
        "seniority_filter",
    )
    for field_name in tracked_fields:
        before = getattr(original, field_name)
        after = getattr(updated, field_name)
        if before != after:
            diffs.append(f"{field_name}: {before!r} -> {after!r}")
    return diffs


def _validate_edited_plan(
    raw_edited: object,
    original_plan: SearchPlan,
    *,
    expected_retry_count: int,
    constraints: EssentialConstraints | None,
) -> SearchPlan:
    if isinstance(raw_edited, SearchPlan):
        candidate_dict = raw_edited.model_dump()
    elif isinstance(raw_edited, Mapping):
        candidate_dict = dict(raw_edited)
    else:
        raise TypeError(
            "edited_plan must be a SearchPlan or mapping, "
            f"got {type(raw_edited).__name__}."
        )

    # Preserve country_code read-only invariant explicitly before model validation.
    if "country_code" in candidate_dict:
        raw_cc = candidate_dict["country_code"]
        if not isinstance(raw_cc, str) or raw_cc.strip().lower() != original_plan.country_code:
            raise ValueError(
                f"country_code is read-only during plan review and must remain "
                f"{original_plan.country_code!r}."
            )
        candidate_dict["country_code"] = original_plan.country_code
    else:
        candidate_dict["country_code"] = original_plan.country_code

    # Enforce retry/broadening provenance invariants.
    candidate_dict["broadening_attempt"] = expected_retry_count
    if expected_retry_count == 0:
        candidate_dict["broadening_strategy"] = None

    # Keep results_per_page aligned with target_posting_count when omitted from a partial edit.
    raw_target = candidate_dict.get("target_posting_count", original_plan.target_posting_count)
    if (
        isinstance(raw_target, int)
        and not isinstance(raw_target, bool)
        and 1 <= raw_target <= D04_MAX_RESULTS_PER_PAGE
        and "results_per_page" not in candidate_dict
    ):
        candidate_dict["results_per_page"] = raw_target

    validated = SearchPlan.model_validate(candidate_dict)

    if validated.country_code != original_plan.country_code:
        raise ValueError(
            f"country_code is read-only during plan review and must remain "
            f"{original_plan.country_code!r}."
        )

    if constraints is not None:
        if constraints.lock_location:
            orig_loc = " ".join(original_plan.location_filter.lower().split())
            new_loc = " ".join(validated.location_filter.lower().split())
            if new_loc != orig_loc:
                raise ValueError(
                    "Cannot alter location_filter because location is locked by essential constraints."
                )

        if constraints.lock_exact_tech_or_role:
            for kw in constraints.required_keywords:
                if not _contains_whole_term(validated.primary_query, kw):
                    raise ValueError(
                        f"Edited primary_query must retain mandatory keyword {kw!r}."
                    )

        if (
            constraints.lock_work_mode
            and constraints.required_work_mode is not None
            and validated.work_mode_filter != constraints.required_work_mode
        ):
            raise ValueError(
                f"Cannot modify work_mode_filter away from locked {constraints.required_work_mode!r}."
            )

    return validated


def normalize_plan_approval_resume_payload(
    resume_payload: object,
    original_plan: SearchPlan,
    *,
    expected_retry_count: int = 0,
    constraints: EssentialConstraints | None = None,
) -> NormalizedPlanApprovalDecision:
    """Validate and normalize a ``Command(resume=...)`` search-plan approval payload."""
    if not isinstance(resume_payload, Mapping):
        raise TypeError(
            "Search approval resume payload must be a mapping with 'approved' bool, "
            f"got {type(resume_payload).__name__}."
        )

    allowed_keys = {"approved", "edited_plan"}
    unexpected = set(resume_payload.keys()) - allowed_keys
    if unexpected:
        raise ValueError(
            "Unexpected key(s) in search approval resume payload: "
            f"{', '.join(sorted(map(str, unexpected)))}"
        )

    if "approved" not in resume_payload or not isinstance(resume_payload["approved"], bool):
        raise ValueError("Search approval resume payload requires boolean 'approved'.")

    approved = resume_payload["approved"]
    if not approved:
        return NormalizedPlanApprovalDecision(
            approved=False,
            updated_plan=original_plan,
            modifications=[],
        )

    raw_edited = resume_payload.get("edited_plan")
    if raw_edited is None:
        return NormalizedPlanApprovalDecision(
            approved=True,
            updated_plan=original_plan,
            modifications=[],
        )

    try:
        updated_plan = _validate_edited_plan(
            raw_edited,
            original_plan,
            expected_retry_count=expected_retry_count,
            constraints=constraints,
        )
    except ValidationError as exc:
        raise ValueError(redact_secrets(f"Invalid edited SearchPlan: {exc}")) from exc

    modifications = _compute_plan_modifications(original_plan, updated_plan)
    return NormalizedPlanApprovalDecision(
        approved=True,
        updated_plan=updated_plan,
        modifications=modifications,
    )


def search_approval_node(state: AgentState) -> dict[str, object]:
    """Pause via ``interrupt()`` for FR-25 plan review, preserving pre-seeded compatibility."""
    existing_decision = state.get("plan_approved")
    if existing_decision is False:
        return {
            "current_stage": "search_approval",
            "run_status": "cancelled",
            "completed_at": state.get("completed_at") or utc_now_iso(),
        }
    if existing_decision is True:
        return {
            "current_stage": "search_approval",
            "run_status": "running",
        }

    payload = build_search_approval_interrupt_payload(state)
    resume_value = interrupt(payload)

    original_plan = _coerce_search_plan(state.get("search_plan"))
    constraints = _extract_state_constraints(state)
    expected_retry = int(state.get("retry_count") or 0)

    decision = normalize_plan_approval_resume_payload(
        resume_value,
        original_plan,
        expected_retry_count=expected_retry,
        constraints=constraints,
    )
    now = utc_now_iso()

    if not decision.approved:
        cancel_note: RunNoteEvent = {
            "event_id": "search_approval_cancelled",
            "stage": "search_approval",
            "message": "Search cancelled by user during pre-fetch plan approval (0 Adzuna API calls).",
            "timestamp": now,
            "level": "info",
        }
        return {
            "current_stage": "search_approval",
            "plan_approved": False,
            "run_status": "cancelled",
            "completed_at": state.get("completed_at") or now,
            "run_notes": [cancel_note],
        }

    mod_summary = (
        f" with {len(decision.modifications)} modification(s)"
        if decision.modifications
        else " without changes"
    )
    approve_note: RunNoteEvent = {
        "event_id": "search_approval_approved",
        "stage": "search_approval",
        "message": (
            f"Search plan approved{mod_summary} for query={decision.updated_plan.primary_query!r}, "
            f"location={decision.updated_plan.location_filter!r} ({decision.updated_plan.country_code})."
        ),
        "timestamp": now,
        "level": "info",
    }
    updates: dict[str, Any] = {
        "current_stage": "search_approval",
        "plan_approved": True,
        "run_status": "running",
        "search_plan": decision.updated_plan,
        "run_notes": [approve_note],
    }
    if decision.modifications:
        updates["plan_modifications"] = decision.modifications
    return updates
