"""HITL clarification node using LangGraph interrupt() (Task 33).

Presents the clarity rationale, 1–3 targeted clarification questions, and original
hiring-request context to the caller via LangGraph's native ``interrupt()`` without
calling external services or implementing resume/vague-answer logic (Tasks 34–35).
"""

from __future__ import annotations

from collections.abc import Sequence
from copy import deepcopy

from langgraph.types import interrupt

from talent_scout.schemas.state import AgentState


def build_clarification_interrupt_payload(state: AgentState) -> dict[str, object]:
    """Build a structured, JSON-serializable interrupt payload from ``AgentState``.

    Validates that 1 to 3 non-empty clarification questions exist and copies all
    context defensively so input state is never mutated.
    """
    raw_questions = state.get("clarification_questions")
    if not isinstance(raw_questions, Sequence) or isinstance(raw_questions, (str, bytes)):
        raise TypeError(
            "clarification_node requires 'clarification_questions' to be a sequence of strings."
        )

    cleaned_questions: list[str] = []
    for item in raw_questions:
        if not isinstance(item, str) or not item.strip():
            raise ValueError(
                "clarification_node requires every clarification question to be a non-empty string."
            )
        cleaned_questions.append(item.strip())

    if not (1 <= len(cleaned_questions) <= 3):
        raise ValueError(
            f"clarification_node requires 1 to 3 clarification questions, got {len(cleaned_questions)}."
        )

    raw_round = state.get("clarification_round_count", 0)
    if isinstance(raw_round, bool) or not isinstance(raw_round, int) or raw_round < 0:
        raise ValueError("clarification_round_count must be a non-negative integer.")

    rationale = state.get("clarity_rationale")
    rationale_text = rationale.strip() if isinstance(rationale, str) else ""

    return {
        "interrupt_type": "clarification_required",
        "clarification_required": True,
        "message": "Clarification is required before planning job-market retrieval.",
        "rationale": rationale_text,
        "questions": cleaned_questions,
        "original_request": {
            "role": deepcopy(state.get("role", "")),
            "location": deepcopy(state.get("location", "")),
            "seniority": deepcopy(state.get("seniority")),
            "work_mode": deepcopy(state.get("work_mode")),
            "currency": deepcopy(state.get("currency")),
            "additional_requirements": deepcopy(state.get("additional_requirements")),
        },
        "clarification_round": raw_round + 1,
    }


def clarification_node(state: AgentState) -> dict[str, object]:
    """Pause workflow execution via ``interrupt()`` to collect CSM clarifications."""
    payload = build_clarification_interrupt_payload(state)
    interrupt(payload)
    # Task 34 will handle the resume payload returned by interrupt().
    return {"current_stage": "clarification"}
