"""Search planning node for Talent Market Scout (Task 36, Decision D-04).

Builds a validated ``SearchPlan`` from the clarified/effective ``AgentState``,
resolving and validating the Adzuna country endpoint prior to retrieval without
fabricating missing specializations/locations or calling Adzuna APIs. Supports an
optional mockable structured-output LLM boundary alongside a deterministic baseline.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime, timezone
import re

from pydantic import ValidationError

from talent_scout.schemas.search import (
    D04_DEFAULT_TARGET_POSTING_COUNT,
    D04_MAX_RESULTS_PER_PAGE,
    SearchPlan,
)
from talent_scout.schemas.state import AgentState
from talent_scout.services.location_resolver import (
    LocationResolutionError,
    ResolvedLocation,
    resolve_location_and_country,
)
from talent_scout.utils.redaction import redact_secrets

_EXPLICIT_DAYS_RE = re.compile(
    r"\b(?:last|past|within|recent)\s+(\d{1,3})\s+days?\b",
    flags=re.IGNORECASE,
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _extract_explicit_max_days_old(additional_requirements: str | None) -> int | None:
    """Extract an explicit positive day window if specified in additional requirements."""
    if not isinstance(additional_requirements, str) or not additional_requirements.strip():
        return None
    match = _EXPLICIT_DAYS_RE.search(additional_requirements)
    if not match:
        return None
    days = int(match.group(1))
    return days if days >= 1 else None


def _build_planner_prompt_context(
    state: AgentState,
    resolved: ResolvedLocation,
) -> dict[str, object]:
    """Build structured context passed to an optional structured-output LLM planner."""
    effective_role = (state.get("effective_role") or state.get("role") or "").strip()
    return {
        "role": effective_role,
        "location": resolved.location_filter,
        "country_code": resolved.country_code,
        "seniority": state.get("seniority"),
        "work_mode": state.get("work_mode"),
        "additional_requirements": state.get("additional_requirements"),
        "clarification_assumptions": list(state.get("clarification_assumptions") or ()),
        "target_posting_count": D04_DEFAULT_TARGET_POSTING_COUNT,
        "results_per_page": D04_MAX_RESULTS_PER_PAGE,
        "broadening_attempt": state.get("retry_count", 0),
    }


def build_deterministic_search_plan(
    state: AgentState,
    resolved: ResolvedLocation,
) -> SearchPlan:
    """Construct a deterministic, D-04-compliant ``SearchPlan`` without LLM calls."""
    effective_role = (state.get("effective_role") or state.get("role") or "").strip()
    if not effective_role:
        raise ValueError("Effective role is missing and required to construct SearchPlan.")

    retry_count = state.get("retry_count", 0)
    if isinstance(retry_count, bool) or not isinstance(retry_count, int) or not (0 <= retry_count <= 2):
        raise ValueError(f"Invalid retry_count {retry_count!r} for SearchPlan.")

    primary_query = " ".join(effective_role.lower().split())
    max_days_old = _extract_explicit_max_days_old(state.get("additional_requirements"))

    return SearchPlan(
        primary_query=primary_query,
        title_variants=[effective_role],
        country_code=resolved.country_code,
        location_filter=resolved.location_filter,
        max_days_old=max_days_old,
        target_posting_count=D04_DEFAULT_TARGET_POSTING_COUNT,
        results_per_page=D04_MAX_RESULTS_PER_PAGE,
        work_mode_filter=state.get("work_mode"),  # type: ignore[arg-type]
        seniority_filter=state.get("seniority"),
        broadening_attempt=retry_count,
        broadening_strategy=None,
    )


def generate_search_plan_with_llm(
    state: AgentState,
    resolved: ResolvedLocation,
    structured_llm: object,
) -> SearchPlan:
    """Invoke an injected structured-output planner boundary and validate output strictly."""
    prompt_context = _build_planner_prompt_context(state, resolved)

    with_structured = getattr(structured_llm, "with_structured_output", None)
    if callable(with_structured):
        runnable = with_structured(SearchPlan, include_raw=True)
        raw_result = runnable.invoke(prompt_context)
    elif hasattr(structured_llm, "invoke") and callable(getattr(structured_llm, "invoke")):
        raw_result = structured_llm.invoke(prompt_context)
    elif callable(structured_llm):
        raw_result = structured_llm(prompt_context)
    else:
        raise TypeError("structured_llm must be callable or support .with_structured_output().")

    if isinstance(raw_result, Mapping) and (
        "parsing_error" in raw_result or "parsed" in raw_result
    ):
        parsing_error = raw_result.get("parsing_error")
        if parsing_error is not None:
            raise ValueError(f"Structured search-plan parsing failed: {parsing_error}")
        candidate = raw_result.get("parsed")
        if candidate is None:
            raise ValueError("Structured search-plan output missing 'parsed' payload.")
    else:
        candidate = raw_result

    plan = (
        candidate
        if isinstance(candidate, SearchPlan)
        else SearchPlan.model_validate(candidate)
    )

    if plan.country_code != resolved.country_code:
        raise ValueError(
            f"SearchPlan country_code {plan.country_code!r} conflicts with resolved "
            f"country_code {resolved.country_code!r}."
        )

    expected_retry = state.get("retry_count", 0)
    if plan.broadening_attempt != expected_retry:
        raise ValueError(
            f"SearchPlan broadening_attempt ({plan.broadening_attempt}) must match "
            f"AgentState.retry_count ({expected_retry})."
        )

    # Guard against LLM hallucinating a concrete specialization/city when ambiguity was unresolved.
    effective_role = (state.get("effective_role") or state.get("role") or "").strip()
    if not state.get("is_request_clear", False):
        if effective_role.lower() not in plan.primary_query.lower():
            raise ValueError(
                "Structured search plan must preserve unresolved effective_role without "
                "fabricating a narrower specialization."
            )
        if resolved.location_filter.lower() not in plan.location_filter.lower():
            raise ValueError(
                "Structured search plan must preserve unresolved location scope without "
                "fabricating a specific city."
            )

    return plan


def make_search_planner_node(
    structured_llm: object | None = None,
) -> Callable[[AgentState], dict[str, object]]:
    """Create a ``search_planner`` node bound to an optional mockable structured planner."""

    def _search_planner(state: AgentState) -> dict[str, object]:
        effective_role = (state.get("effective_role") or state.get("role") or "").strip()
        effective_location = (state.get("effective_location") or state.get("location") or "").strip()

        try:
            if not effective_role:
                raise ValueError(
                    "Effective role is empty and required before generating a search plan."
                )

            resolved = resolve_location_and_country(
                effective_location,
                currency=state.get("currency"),
            )

            if structured_llm is None:
                plan = build_deterministic_search_plan(state, resolved)
            else:
                plan = generate_search_plan_with_llm(state, resolved, structured_llm)

        except (
            LocationResolutionError,
            ValidationError,
            ValueError,
            TypeError,
        ) as exc:
            error_message = redact_secrets(f"Search planning failed: {exc}")
            return {
                "current_stage": "search_planner",
                "run_status": "failed",
                "is_fatal_error": True,
                "errors": [error_message],
                "run_notes": [
                    {
                        "event_id": "search_planner_error",
                        "stage": "search_planner",
                        "message": error_message,
                        "timestamp": _utc_now_iso(),
                        "level": "error",
                    }
                ],
                "completed_at": state.get("completed_at") or _utc_now_iso(),
            }
        except Exception as exc:
            error_message = redact_secrets(
                f"Search planning LLM failure ({type(exc).__name__}): {exc}"
            )
            return {
                "current_stage": "search_planner",
                "run_status": "failed",
                "is_fatal_error": True,
                "errors": [error_message],
                "run_notes": [
                    {
                        "event_id": "search_planner_error",
                        "stage": "search_planner",
                        "message": error_message,
                        "timestamp": _utc_now_iso(),
                        "level": "error",
                    }
                ],
                "completed_at": state.get("completed_at") or _utc_now_iso(),
            }

        updates: dict[str, object] = {
            "current_stage": "search_planner",
            "search_plan": plan,
        }

        assumptions = state.get("clarification_assumptions") or ()
        if not state.get("is_request_clear", False) and assumptions:
            updates["data_limitations"] = [
                f"Search planned with unresolved request scope (role='{effective_role}', "
                f"location='{resolved.location_filter}'); retrieved benchmarks may span broad "
                "disciplines or regions."
            ]

        return updates

    return _search_planner


search_planner_node = make_search_planner_node()
