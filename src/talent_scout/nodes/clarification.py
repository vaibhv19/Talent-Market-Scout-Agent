"""HITL clarification node with interrupt(), Command(resume=...), and vague-answer handling (Tasks 33-35).

Presents 1–3 targeted clarification questions via ``interrupt()``, validates ``Command(resume=...)``
answers, distinguishes meaningful answers from explicit no-preference and vague/empty responses,
applies only non-fabricating deterministic fallbacks, logs traceable assumptions in
``clarification_assumptions``, and enforces the single-round clarification cap without external
LLM or API calls.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from copy import deepcopy
import re
from typing import Literal, TypedDict

from langgraph.types import interrupt

from talent_scout.nodes.clarity_evaluator import (
    _BROAD_GEOGRAPHIC_MARKETS,
    _BROAD_UNSPECIALIZED_ROLES,
    _PLACEHOLDER_LOCATION_TOKENS,
    _PLACEHOLDER_ROLE_TOKENS,
    _SENIORITY_QUALIFIERS,
)
from talent_scout.schemas.state import AgentState

MAX_CLARIFICATION_ROUNDS: int = 1

AnswerClassification = Literal["meaningful", "partial", "no_preference", "vague"]

_HAS_ALPHA_RE = re.compile(r"[A-Za-z]")

_NO_PREFERENCE_PHRASES: frozenset[str] = frozenset(
    {
        "no preference",
        "no pref",
        "no particular preference",
        "no strong preference",
        "no preference at all",
        "none in particular",
        "anything",
        "anything is fine",
        "any",
        "any is fine",
        "anywhere",
        "anywhere is fine",
        "either",
        "either is fine",
        "whatever",
        "whatever is available",
        "whatever works",
        "doesn't matter",
        "does not matter",
        "dont matter",
        "don't mind",
        "dont mind",
        "do not mind",
        "do not care",
        "up to you",
        "flexible",
        "open",
        "open to any",
        "open to anything",
        "all levels",
        "any level",
    }
)

_VAGUE_PHRASES: frozenset[str] = frozenset(
    {
        "",
        "i don't know",
        "i dont know",
        "don't know",
        "dont know",
        "idk",
        "not sure",
        "i'm not sure",
        "im not sure",
        "unsure",
        "no idea",
        "uncertain",
        "unknown",
        "tbd",
        "na",
        "n/a",
        "none",
        "can't say",
        "cannot say",
        "cant say",
        "hard to say",
        "maybe",
        "pass",
        "skip",
        "not applicable",
        "help me decide",
        "you decide",
    }
)

_PARTIAL_ROLE_QUALIFIERS: dict[str, str] = {
    "software": "Software",
    "sw": "Software",
    "backend": "Backend",
    "back-end": "Backend",
    "back end": "Backend",
    "frontend": "Frontend",
    "front-end": "Frontend",
    "front end": "Frontend",
    "fullstack": "Full-Stack",
    "full-stack": "Full-Stack",
    "full stack": "Full-Stack",
    "data": "Data",
    "ml": "ML",
    "machine learning": "Machine Learning",
    "ai": "AI",
    "cloud": "Cloud",
    "devops": "DevOps",
    "qa": "QA",
    "mobile": "Mobile",
    "embedded": "Embedded",
    "civil": "Civil",
    "mechanical": "Mechanical",
    "electrical": "Electrical",
    "business": "Business",
    "financial": "Financial",
    "product": "Product",
    "project": "Project",
    "engineering": "Engineering",
    "marketing": "Marketing",
    "sales": "Sales",
    "hr": "HR",
    "security": "Security",
}


class ClarificationAnswerAssessment(TypedDict):
    """Deterministic assessment result for a single clarification answer."""

    slot: str
    classification: AnswerClassification
    raw_answer: str
    resolved_value: str | None
    assumption: str | None


def _normalize_phrase(text: str) -> str:
    """Collapse internal whitespace and lowercase a phrase for deterministic matching."""
    return " ".join(text.strip().lower().split())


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
    """Validate answer type is ``str`` and strip outer whitespace (empty string preserved)."""
    if not isinstance(raw_answer, str):
        raise TypeError(
            f"Clarification answer for question {question!r} must be a string, "
            f"got {type(raw_answer).__name__}."
        )
    return raw_answer.strip()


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
    Empty string answers are retained cleanly so vague-answer classification can log
    assumptions without crashing or looping.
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
                "Unexpected key(s) in wrapped clarification resume payload: "
                f"{', '.join(sorted(map(str, unexpected)))}"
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
            raise ValueError(f"Missing clarification answer(s) for: {', '.join(missing)}")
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


def assess_clarification_answer(
    question: str,
    answer: str,
    *,
    original_role: str = "",
    original_location: str = "",
    original_seniority: str | None = None,
) -> ClarificationAnswerAssessment:
    """Deterministically classify one clarification answer and compute safe resolution.

    Distinguishes:
    - ``meaningful``: concretely resolves the asked slot.
    - ``partial``: refines the original input or affirms broad scope (logged assumption).
    - ``no_preference``: explicit absence of preference; retains broad/unspecified value.
    - ``vague``: empty, uncertain, or non-informative response; retains broad/unspecified value.
    """
    slot = _classify_question_slot(question)
    cleaned = answer.strip()
    norm = _normalize_phrase(cleaned)

    # 1. Explicit absence of preference (checked before vague so "anything"/"anywhere" stay distinct)
    if norm in _NO_PREFERENCE_PHRASES:
        if slot == "role":
            retained = original_role.strip()
            return {
                "slot": slot,
                "classification": "no_preference",
                "raw_answer": cleaned,
                "resolved_value": retained,
                "assumption": (
                    f"Explicit no-preference response ({cleaned!r}) for role question; "
                    f"retained original broad role '{retained}' without inventing a specialization."
                ),
            }
        if slot == "location":
            retained = original_location.strip()
            return {
                "slot": slot,
                "classification": "no_preference",
                "raw_answer": cleaned,
                "resolved_value": retained,
                "assumption": (
                    f"Explicit no-preference response ({cleaned!r}) for location question; "
                    f"retained original geographic scope '{retained}' without inventing a city."
                ),
            }
        if slot == "seniority":
            return {
                "slot": slot,
                "classification": "no_preference",
                "raw_answer": cleaned,
                "resolved_value": original_seniority,
                "assumption": (
                    f"Explicit no-preference response ({cleaned!r}) for seniority; "
                    "left seniority unspecified (None) across experience levels."
                ),
            }
        return {
            "slot": slot,
            "classification": "no_preference",
            "raw_answer": cleaned,
            "resolved_value": None,
            "assumption": f"Explicit no-preference response ({cleaned!r}) recorded for {question!r}.",
        }

    # 2. Vague / empty / insufficient responses
    is_vague_token = (
        norm in _VAGUE_PHRASES
        or not _HAS_ALPHA_RE.search(cleaned)
        or len(cleaned) < 2
    )
    if is_vague_token:
        reason_label = "empty/blank answer" if not cleaned else f"vague response ({cleaned!r})"
        if slot == "role":
            retained = original_role.strip()
            return {
                "slot": slot,
                "classification": "vague",
                "raw_answer": cleaned,
                "resolved_value": retained,
                "assumption": (
                    f"Unresolved role ambiguity due to {reason_label}; "
                    f"proceeding with original broad role '{retained}'."
                ),
            }
        if slot == "location":
            retained = original_location.strip()
            return {
                "slot": slot,
                "classification": "vague",
                "raw_answer": cleaned,
                "resolved_value": retained,
                "assumption": (
                    f"Unresolved location ambiguity due to {reason_label}; "
                    f"proceeding with original geographic scope '{retained}'."
                ),
            }
        if slot == "seniority":
            return {
                "slot": slot,
                "classification": "vague",
                "raw_answer": cleaned,
                "resolved_value": original_seniority,
                "assumption": (
                    f"Unresolved seniority due to {reason_label}; "
                    "seniority remains unspecified (None)."
                ),
            }
        return {
            "slot": slot,
            "classification": "vague",
            "raw_answer": cleaned,
            "resolved_value": None,
            "assumption": f"Clarification answer was {reason_label}; no extra constraint applied.",
        }

    # 3. Slot-specific refinement & broad-repetition detection
    if slot == "role":
        orig_norm = _normalize_phrase(original_role)
        if norm in _PLACEHOLDER_ROLE_TOKENS or norm == orig_norm:
            retained = original_role.strip()
            return {
                "slot": slot,
                "classification": "vague",
                "raw_answer": cleaned,
                "resolved_value": retained,
                "assumption": (
                    f"Clarification answer ({cleaned!r}) did not narrow role '{retained}'; "
                    "unresolved role ambiguity remains for search planning."
                ),
            }
        orig_tokens = [tok for tok in original_role.strip().split() if tok]
        core_tokens = [tok for tok in orig_tokens if tok.lower() not in _SENIORITY_QUALIFIERS]
        core_norm = " ".join(tok.lower() for tok in core_tokens)
        prefix_tokens = [tok for tok in orig_tokens if tok.lower() in _SENIORITY_QUALIFIERS]

        if norm in _PARTIAL_ROLE_QUALIFIERS and (
            orig_norm in _BROAD_UNSPECIALIZED_ROLES or core_norm in _BROAD_UNSPECIALIZED_ROLES
        ):
            qualifier = _PARTIAL_ROLE_QUALIFIERS[norm]
            core_title = " ".join(core_tokens) if core_tokens else original_role.strip()
            combined = " ".join([*prefix_tokens, qualifier, core_title]).strip()
            return {
                "slot": slot,
                "classification": "partial",
                "raw_answer": cleaned,
                "resolved_value": combined,
                "assumption": (
                    f"Partial role answer ({cleaned!r}) combined with original role "
                    f"'{original_role.strip()}' as '{combined}'."
                ),
            }
        if norm in _BROAD_UNSPECIALIZED_ROLES:
            return {
                "slot": slot,
                "classification": "vague",
                "raw_answer": cleaned,
                "resolved_value": cleaned,
                "assumption": (
                    f"Clarification answer ({cleaned!r}) remains a broad occupation title; "
                    "downstream search results may span multiple sub-disciplines."
                ),
            }
        return {
            "slot": slot,
            "classification": "meaningful",
            "raw_answer": cleaned,
            "resolved_value": cleaned,
            "assumption": None,
        }

    if slot == "location":
        orig_clean = original_location.strip()
        orig_norm = _normalize_phrase(orig_clean)
        if norm in _PLACEHOLDER_LOCATION_TOKENS or norm == orig_norm:
            return {
                "slot": slot,
                "classification": "vague",
                "raw_answer": cleaned,
                "resolved_value": orig_clean,
                "assumption": (
                    f"Clarification answer ({cleaned!r}) did not specify a concrete city/metro; "
                    f"retained original location '{orig_clean}'."
                ),
            }
        if norm.startswith("anywhere in ") or norm.endswith(" statewide") or norm.startswith("all of "):
            return {
                "slot": slot,
                "classification": "partial",
                "raw_answer": cleaned,
                "resolved_value": orig_clean,
                "assumption": (
                    f"Partial regional scope ({cleaned!r}) retained broad market '{orig_clean}' "
                    "without restricting to a single metro area."
                ),
            }
        if norm in _BROAD_GEOGRAPHIC_MARKETS:
            return {
                "slot": slot,
                "classification": "partial",
                "raw_answer": cleaned,
                "resolved_value": cleaned,
                "assumption": (
                    f"Clarification answer ({cleaned!r}) selects a broad multi-metro region; "
                    "downstream results may aggregate multiple local markets."
                ),
            }
        return {
            "slot": slot,
            "classification": "meaningful",
            "raw_answer": cleaned,
            "resolved_value": cleaned,
            "assumption": None,
        }

    return {
        "slot": slot,
        "classification": "meaningful",
        "raw_answer": cleaned,
        "resolved_value": cleaned,
        "assumption": None,
    }


def clarification_node(state: AgentState) -> dict[str, object]:
    """Pause via ``interrupt()``, resolve answers or safe fallbacks, and enforce round cap."""
    current_round = state.get("clarification_round_count", 0)
    if isinstance(current_round, bool) or not isinstance(current_round, int) or current_round < 0:
        raise ValueError("clarification_round_count must be a non-negative integer.")

    base_role = (state.get("effective_role") or state.get("role") or "").strip()
    base_location = (state.get("effective_location") or state.get("location") or "").strip()

    if current_round >= MAX_CLARIFICATION_ROUNDS:
        return {
            "current_stage": "clarification",
            "run_status": "running",
            "effective_role": base_role,
            "effective_location": base_location,
            "clarification_assumptions": [
                f"Maximum clarification round cap ({MAX_CLARIFICATION_ROUNDS}) already reached; "
                "proceeding to search planning without additional clarification interrupts."
            ],
        }

    payload = build_clarification_interrupt_payload(state)
    resume_value = interrupt(payload)

    questions = _validate_questions(state)
    answers_by_question = normalize_clarification_resume_payload(resume_value, questions)

    existing_answers = dict(state.get("clarification_answers") or {})
    merged_answers = {**existing_answers, **answers_by_question}

    effective_role = base_role
    effective_location = base_location
    seniority = state.get("seniority")
    assumptions: list[str] = []

    for question, answer in answers_by_question.items():
        assessed = assess_clarification_answer(
            question,
            answer,
            original_role=state.get("role", ""),
            original_location=state.get("location", ""),
            original_seniority=state.get("seniority"),
        )
        if assessed["slot"] == "role" and assessed["resolved_value"] is not None:
            effective_role = assessed["resolved_value"]
        elif assessed["slot"] == "location" and assessed["resolved_value"] is not None:
            effective_location = assessed["resolved_value"]
        elif assessed["slot"] == "seniority":
            seniority = assessed["resolved_value"]

        if assessed["assumption"]:
            assumptions.append(assessed["assumption"])

    return {
        "current_stage": "clarification",
        "run_status": "running",
        "clarification_answers": merged_answers,
        "clarification_assumptions": assumptions,
        "clarification_round_count": current_round + 1,
        "effective_role": effective_role,
        "effective_location": effective_location,
        "seniority": seniority,
    }
