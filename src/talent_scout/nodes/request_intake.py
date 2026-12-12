"""Request intake node for Talent Market Scout (Task 30).

Validates and normalizes incoming hiring-request parameters via ``HiringRequest``
without executing clarity assessment, LLM calls, or external API requests.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from datetime import datetime, timezone

from pydantic import ValidationError

from talent_scout.schemas.request import HiringRequest
from talent_scout.schemas.state import AgentState, RawRequestPayload
from talent_scout.utils.redaction import redact_secrets


def _utc_now_iso() -> str:
    """Return the current UTC timestamp formatted as an ISO-8601 string."""
    return datetime.now(timezone.utc).isoformat()


def _format_validation_error(exc: ValidationError) -> str:
    """Format Pydantic validation errors into a concise, secret-redacted diagnostic string."""
    parts: list[str] = []
    for err in exc.errors():
        loc = ".".join(str(segment) for segment in err.get("loc", ())) or "request"
        msg = str(err.get("msg", "Invalid value"))
        parts.append(f"{loc}: {msg}")
    summary = "Invalid hiring request: " + "; ".join(parts)
    return redact_secrets(summary)


def _extract_raw_snapshot(state: AgentState) -> RawRequestPayload:
    """Capture an isolated deep copy of the unnormalized submission without mutating *state*."""
    existing_raw = state.get("raw_request")
    if isinstance(existing_raw, Mapping) and existing_raw:
        return {str(k): deepcopy(v) for k, v in existing_raw.items()}

    return {
        "role": deepcopy(state.get("role", "")),
        "location": deepcopy(state.get("location", "")),
        "seniority": deepcopy(state.get("seniority")),
        "work_mode": deepcopy(state.get("work_mode")),
        "currency": deepcopy(state.get("currency")),
        "additional_requirements": deepcopy(state.get("additional_requirements")),
    }


def _extract_candidate_payload(
    state: AgentState,
    raw_source: Mapping[str, object],
) -> dict[str, object]:
    """Assemble candidate ``HiringRequest`` fields from top-level state and ``raw_request``."""
    candidate: dict[str, object] = {}

    for req_key in ("role", "location"):
        top_val = state.get(req_key)
        if isinstance(top_val, str) and top_val.strip():
            candidate[req_key] = top_val
        elif top_val is not None and not isinstance(top_val, str):
            candidate[req_key] = top_val
        elif req_key in raw_source:
            candidate[req_key] = raw_source[req_key]
        else:
            candidate[req_key] = top_val if top_val is not None else ""

    for opt_key in ("seniority", "work_mode", "currency", "additional_requirements"):
        top_val = state.get(opt_key)
        if top_val is not None:
            candidate[opt_key] = top_val
        elif opt_key in raw_source:
            candidate[opt_key] = raw_source[opt_key]
        else:
            candidate[opt_key] = None

    for eff_key in ("effective_role", "effective_location"):
        top_eff = state.get(eff_key)
        if isinstance(top_eff, str) and top_eff.strip():
            candidate[eff_key] = top_eff
        elif top_eff is not None and not isinstance(top_eff, str):
            candidate[eff_key] = top_eff
        elif eff_key in raw_source:
            candidate[eff_key] = raw_source[eff_key]
        else:
            candidate[eff_key] = None

    return candidate


def request_intake_node(state: AgentState) -> dict[str, object]:
    """Validate and normalize the incoming hiring request into ``AgentState``."""
    started_at = state.get("started_at") or _utc_now_iso()
    existing_raw = state.get("raw_request")

    if existing_raw is not None and not isinstance(existing_raw, Mapping):
        message = "Invalid hiring request: raw_request must be a mapping."
        return {
            "current_stage": "intake",
            "run_status": "failed",
            "is_fatal_error": True,
            "errors": [message],
            "run_notes": [
                {
                    "event_id": "intake_validation_error",
                    "stage": "intake",
                    "message": message,
                    "level": "error",
                }
            ],
            "started_at": started_at,
            "completed_at": state.get("completed_at") or _utc_now_iso(),
        }

    raw_source: Mapping[str, object] = existing_raw or {}
    raw_snapshot = _extract_raw_snapshot(state)
    candidate_payload = _extract_candidate_payload(state, raw_source)

    try:
        validated = HiringRequest.model_validate(candidate_payload)
    except ValidationError as exc:
        error_message = _format_validation_error(exc)
        return {
            "raw_request": raw_snapshot,
            "current_stage": "intake",
            "run_status": "failed",
            "is_fatal_error": True,
            "errors": [error_message],
            "run_notes": [
                {
                    "event_id": "intake_validation_error",
                    "stage": "intake",
                    "message": error_message,
                    "level": "error",
                }
            ],
            "started_at": started_at,
            "completed_at": state.get("completed_at") or _utc_now_iso(),
        }

    next_status = state.get("run_status", "initialized")
    if next_status in ("initialized", "awaiting_clarification", "awaiting_plan_approval"):
        next_status = "running"

    effective_role = (
        validated.effective_role
        if validated.effective_role is not None
        else (state.get("effective_role") or "")
    )
    effective_location = (
        validated.effective_location
        if validated.effective_location is not None
        else (state.get("effective_location") or "")
    )

    return {
        "raw_request": raw_snapshot,
        "role": validated.role,
        "location": validated.location,
        "seniority": validated.seniority,
        "work_mode": validated.work_mode,
        "currency": validated.currency,
        "additional_requirements": validated.additional_requirements,
        "effective_role": effective_role,
        "effective_location": effective_location,
        "current_stage": "intake",
        "run_status": next_status,
        "started_at": started_at,
    }
