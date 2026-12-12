"""HITL clarification node using LangGraph interrupt() and Command(resume=...) (Tasks 33-34).

Presents the clarity rationale, 1–3 targeted clarification questions, and original
hiring-request context via ``interrupt()``, and on ``Command(resume=...)`` validates,
normalizes, and merges user answers into ``AgentState`` without calling external services
or implementing vague-answer assumption logic (Task 35).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from copy import deepcopy

from langgraph.types import interrupt

from talent_scout.schemas.state import AgentState


def _validate_questions(state: AgentState) -> list[str]:
    """Extract and validate 1 to 3 non-empty clarification questions from state."""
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
    return cleaned_questions


def build_clarification_interrupt_payload(state: AgentState) -> dict[str, object]:
    """Build a structured, JSON-serializable interrupt payload from ``AgentState``.

    Validates that 1 to 3 non-empty clarification questions exist and copies all
    context defensively so input state is never mutated.
    """
    cleaned_questions = _validate_questions(state)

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


def _clean_answer_value(raw_answer: object, *, question: str) -> str:
    """Validate and trim one clarification answer string."""
    if not isinstance(raw_answer, str):
        raise TypeError(
            f"Clarification answer for question {question!r} must be a string, "
            f"got {type(raw_answer).__name__}."
        )
    cleaned = raw_answer.strip()
    if not cleaned:
        raise ValueError(f"Clarification answer for question {question!r} cannot be blank.")
    return cleaned


def _parse_index_key(key: object) -> int | None:
    """Return integer index if *key* is an int (non-bool) or digit-only string, else None."""
    if isinstance(key, int) and not isinstance(key, bool):
        return key
    if isinstance(key, str):
        stripped = key.strip()
        if stripped.isdigit():
            return int(stripped)
    return None


def _classify_question_slot(question: str) -> str:
    """Deterministically map a clarification question to its target request slot."""
    lowered = question.lower()
    if any(
        token in lowered
        for token in (
            "engineering discipline",
            "development specialization",
            "analyst specialization",
            "functional specialization",
            "functional role",
            "job title",
            "occupation",
            "role",
        )
    ):
        return "role"
    if any(
        token in lowered
        for token in (
            "city/metro",
            "city or metro",
            "metro area",
            "geographic market",
            "country market",
            "location",
        )
    ):
        return "location"
    if "seniority" in lowered:
        return "seniority"
    return "other"


def normalize_clarification_resume_payload(
    resume_payload: object,
    questions: Sequence[str],
) -> dict[str, str]:
    """Validate and normalize a ``Command(resume=...)`` payload into ``{question: answer}``.

    Supports:
    - A mapping keyed by exact question text or question index (0-based or 1-based).
    - A positional sequence of answer strings matching *questions* length 1-to-1.
    - A mapping containing ``{"answers": <mapping | sequence>}``.
    """
    question_list = [q.strip() for q in questions]
    if not question_list:
        raise ValueError("Cannot validate clarification answers without asked questions.")

    if resume_payload is None:
        raise ValueError("Clarification resume payload cannot be None.")

    raw_answers: object = resume_payload
    if isinstance(resume_payload, Mapping) and "answers" in resume_payload:
        allowed_wrapper_keys = {"answers"}
        unexpected = set(resume_payload.keys()) - allowed_wrapper_keys
        if unexpected:
            raise ValueError(
                f"Unexpected key(s) in wrapped clarification resume payload: {', '.join(sorted(map(str, unexpected)))}"
            )
        raw_answers = resume_payload["answers"]

    normalized: dict[str, str] = {}

    if isinstance(raw_answers, Sequence) and not isinstance(raw_answers, (str, bytes)):
        if len(raw_answers) != len(question_list):
            raise ValueError(
                f"Expected {len(question_list)} positional clarification answer(s), "
                f"got {len(raw_answers)}."
            )
        for question, ans in zip(question_list, raw_answers, strict=True):
            normalized[question] = _clean_answer_value(ans, question=question)
        return normalized

    if not isinstance(raw_answers, Mapping):
        raise TypeError(
            "Clarification resume payload must be a mapping or sequence of answer strings, "
            f"got {type(raw_answers).__name__}."
        )

    if not raw_answers:
        raise ValueError("Clarification resume mapping cannot be empty.")

    question_set = set(question_list)
    if all(isinstance(k, str) and k.strip() in question_set for k in raw_answers.keys()):
        by_question = {str(k).strip(): v for k, v in raw_answers.items()}
        missing = [q for q in question_list if q not in by_question]
        if missing:
            raise ValueError(
                f"Missing clarification answer(s) for: {', '.join(missing)}"
            )
        for q in question_list:
            normalized[q] = _clean_answer_value(by_question[q], question=q)
        return normalized

    parsed_indices: dict[int, object] = {}
    for key, val in raw_answers.items():
        idx = _parse_index_key(key)
        if idx is None:
            raise ValueError(f"Unrecognized clarification question key: {key!r}.")
        if idx in parsed_indices:
            raise ValueError(f"Duplicate clarification question index: {idx}.")
        parsed_indices[idx] = val

    count = len(question_list)
    keys_set = set(parsed_indices.keys())
    if 0 in keys_set:
        expected_indices = set(range(count))
        offset = 0
    elif keys_set.issubset(set(range(1, count + 1))):
        expected_indices = set(range(1, count + 1))
        offset = 1
    else:
        raise ValueError(
            f"Clarification index keys {sorted(keys_set)} are out of range for {count} question(s)."
        )

    if keys_set != expected_indices:
        missing_idx = sorted(expected_indices - keys_set)
        raise ValueError(f"Missing clarification answer(s) for index/indices: {missing_idx}")

    for pos, question in enumerate(question_list):
        normalized[question] = _clean_answer_value(
            parsed_indices[pos + offset],
            question=question,
        )
    return normalized


def clarification_node(state: AgentState) -> dict[str, object]:
    """Pause via ``interrupt()`` and merge validated ``Command(resume=...)`` clarifications."""
    payload = build_clarification_interrupt_payload(state)
    resume_value = interrupt(payload)

    questions = _validate_questions(state)
    answers_by_question = normalize_clarification_resume_payload(resume_value, questions)

    existing_answers = dict(state.get("clarification_answers") or {})
    merged_answers = {**existing_answers, **answers_by_question}

    effective_role = (state.get("effective_role") or state.get("role") or "").strip()
    effective_location = (state.get("effective_location") or state.get("location") or "").strip()
    seniority = state.get("seniority")

    for question, answer in answers_by_question.items():
        slot = _classify_question_slot(question)
        if slot == "role":
            effective_role = answer
        elif slot == "location":
            effective_location = answer
        elif slot == "seniority":
            seniority = answer

    current_round = state.get("clarification_round_count", 0)
    return {
        "current_stage": "clarification",
        "run_status": "running",
        "clarification_answers": merged_answers,
        "clarification_round_count": current_round + 1,
        "effective_role": effective_role,
        "effective_location": effective_location,
        "seniority": seniority,
    }
