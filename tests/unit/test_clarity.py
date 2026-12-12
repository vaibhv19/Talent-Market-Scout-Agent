"""Offline unit tests for Task 31 ClarityAssessment contract and clarity evaluator node."""

from __future__ import annotations

from copy import deepcopy

from pydantic import ValidationError
import pytest

from talent_scout.graph import build_thread_config, compile_graph
from talent_scout.nodes import clarity_evaluator_node, evaluate_request_clarity, request_intake_node
from talent_scout.schemas import ClarityAssessment, create_initial_state


# ---------------------------------------------------------------------------
# 1. ClarityAssessment Schema Tests
# ---------------------------------------------------------------------------


def test_clarity_assessment_contract_invariants() -> None:
    clear = ClarityAssessment(
        is_clear=True,
        rationale="Specific occupation and metro market provided.",
        questions=[],
    )
    assert clear.is_clear is True
    assert clear.questions == []

    ambiguous = ClarityAssessment(
        is_clear=False,
        rationale="Role and location are broad.",
        questions=[
            "Which engineering discipline should we research?",
            "Which Texas metro should we focus on?",
        ],
    )
    assert ambiguous.is_clear is False
    assert len(ambiguous.questions) == 2

    with pytest.raises(ValidationError):
        ClarityAssessment(
            is_clear=True,
            rationale="Clear",
            questions=["Should not have a question"],
        )
    with pytest.raises(ValidationError):
        ClarityAssessment(is_clear=False, rationale="Ambiguous", questions=[])
    with pytest.raises(ValidationError):
        ClarityAssessment(
            is_clear=False,
            rationale="Too many questions",
            questions=["Q1?", "Q2?", "Q3?", "Q4?"],
        )
    with pytest.raises(ValidationError):
        ClarityAssessment(is_clear=False, rationale="Blank question", questions=["   "])


# ---------------------------------------------------------------------------
# 2. Clear Role & Location + Optional Fields Tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("role", "location"),
    [
        ("Data Analyst", "Bangalore"),
        ("Rust Developer", "Indore"),
        ("Software Engineer", "Austin, TX"),
        ("Senior Backend Engineer", "London"),
        ("ML Engineer", "Pune"),
        ("Product Manager", "New York"),
    ],
)
def test_clear_role_and_location_evaluated_as_clear(role: str, location: str) -> None:
    state = create_initial_state({"role": role, "location": location})
    snapshot_before = deepcopy(state)

    updates = clarity_evaluator_node(state)

    assert state == snapshot_before
    assert updates["current_stage"] == "clarity_evaluator"
    assert updates["is_request_clear"] is True
    assert updates["clarification_questions"] == []
    assert isinstance(updates["clarity_rationale"], str) and updates["clarity_rationale"]
    assert updates["effective_role"] == role
    assert updates["effective_location"] == location


def test_valid_optional_fields_never_trigger_false_rejection() -> None:
    full_state = create_initial_state(
        {
            "role": "Data Analyst",
            "location": "Bangalore",
            "seniority": "Mid-level",
            "work_mode": "remote",
            "currency": "INR",
            "additional_requirements": "Focus on SQL and Power BI dashboards",
        }
    )
    minimal_state = create_initial_state({"role": "Data Analyst", "location": "Bangalore"})

    for state in (full_state, minimal_state):
        updates = clarity_evaluator_node(state)
        assert updates["is_request_clear"] is True
        assert updates["clarification_questions"] == []
        assert updates["effective_role"] == "Data Analyst"
        assert updates["effective_location"] == "Bangalore"


# ---------------------------------------------------------------------------
# 3. Missing / Vague Role, Location, or Both
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "vague_role",
    [
        "",
        "   ",
        "Engineer",
        "Senior Engineer",
        "Developer",
        "Junior Developer",
        "Analyst",
        "Manager",
        "Role",
        "TBD",
        "123",
    ],
)
def test_missing_or_vague_role_triggers_clarification(vague_role: str) -> None:
    state = create_initial_state(
        {"role": vague_role, "location": "Bangalore", "seniority": "Mid-level"}
    )
    snapshot_before = deepcopy(state)

    updates = clarity_evaluator_node(state)

    assert state == snapshot_before
    assert updates["current_stage"] == "clarity_evaluator"
    assert updates["is_request_clear"] is False
    assert isinstance(updates["clarity_rationale"], str)
    assert len(updates["clarification_questions"]) == 1
    assert "effective_role" not in updates
    assert "effective_location" not in updates


@pytest.mark.parametrize(
    "vague_location",
    [
        "",
        "   ",
        "Texas",
        "India",
        "USA",
        "United States",
        "California",
        "Anywhere",
        "Remote",
        "Anywhere in Texas",
        "123",
    ],
)
def test_missing_or_vague_location_triggers_clarification(vague_location: str) -> None:
    state = create_initial_state(
        {"role": "Data Analyst", "location": vague_location, "seniority": "Senior"}
    )
    updates = clarity_evaluator_node(state)

    assert updates["is_request_clear"] is False
    assert isinstance(updates["clarity_rationale"], str)
    assert len(updates["clarification_questions"]) == 1


def test_both_role_and_location_insufficient_uc02_example() -> None:
    state_no_seniority = create_initial_state({"role": "Engineer", "location": "Texas"})
    assessment = evaluate_request_clarity(state_no_seniority)
    assert assessment.is_clear is False
    assert len(assessment.questions) == 3
    assert "role" in assessment.rationale.lower()
    assert "location" in assessment.rationale.lower()

    state_with_seniority = create_initial_state(
        {"role": "Engineer", "location": "Texas", "seniority": "Senior"}
    )
    updates = clarity_evaluator_node(state_with_seniority)
    assert updates["is_request_clear"] is False
    assert len(updates["clarification_questions"]) == 2

    state_both_missing = create_initial_state({"role": "", "location": ""})
    updates_missing = clarity_evaluator_node(state_both_missing)
    assert updates_missing["is_request_clear"] is False
    assert 1 <= len(updates_missing["clarification_questions"]) <= 3


# ---------------------------------------------------------------------------
# 4. Graph Integration with Task 30 Intake & Existing Stub Routing
# ---------------------------------------------------------------------------


def test_graph_clear_vs_ambiguous_flows_end_to_end() -> None:
    compiled = compile_graph()

    clear_input = create_initial_state(
        {
            "role": "  Data Analyst ",
            "location": " Bangalore ",
            "work_mode": "REMOTE",
            "currency": "inr",
            "is_sufficient_postings": True,
        }
    )
    clear_trace = [
        name
        for chunk in compiled.stream(clear_input, config=build_thread_config("clarity-clear-1"))
        for name in chunk.keys()
    ]
    assert "clarification" not in clear_trace
    assert clear_trace[:3] == ["request_intake", "clarity_evaluator", "search_planner"]

    ambiguous_input = create_initial_state({"role": "Engineer", "location": "Texas"})
    ambiguous_trace = [
        name
        for chunk in compiled.stream(
            ambiguous_input, config=build_thread_config("clarity-ambiguous-1")
        )
        for name in chunk.keys()
    ]
    assert ambiguous_trace[:4] == [
        "request_intake",
        "clarity_evaluator",
        "clarification",
        "search_planner",
    ]
    ambiguous_final = compiled.invoke(
        ambiguous_input,
        config=build_thread_config("clarity-ambiguous-2"),
    )
    assert ambiguous_final["is_request_clear"] is False
    assert 1 <= len(ambiguous_final["clarification_questions"]) <= 3
    assert ambiguous_final["run_status"] == "degraded_completed"


def test_intake_then_clarity_evaluator_chaining_preserves_normalized_scope() -> None:
    initial = create_initial_state(
        {"role": "  Data Analyst  ", "location": "  Bangalore  ", "currency": "inr"}
    )
    intake_update = request_intake_node(initial)
    post_intake = {**initial, **intake_update}
    clarity_update = clarity_evaluator_node(post_intake)  # type: ignore[arg-type]

    assert clarity_update["is_request_clear"] is True
    assert clarity_update["effective_role"] == "Data Analyst"
    assert clarity_update["effective_location"] == "Bangalore"
    assert clarity_update["clarification_questions"] == []
