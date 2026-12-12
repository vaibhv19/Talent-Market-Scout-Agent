"""Offline unit and integration tests for Task 33 clarification interrupt() node."""

from __future__ import annotations

from copy import deepcopy
import json

from langgraph.checkpoint.memory import MemorySaver
import pytest

from talent_scout.graph import (
    build_thread_config,
    compile_graph,
    get_thread_state,
)
from talent_scout.nodes import build_clarification_interrupt_payload
from talent_scout.schemas import create_initial_state


# ---------------------------------------------------------------------------
# 1. Interrupt Payload Structure & Validation Tests
# ---------------------------------------------------------------------------


def test_build_clarification_interrupt_payload_structure_and_non_mutation() -> None:
    state = create_initial_state(
        {
            "role": "Engineer",
            "location": "Texas",
            "seniority": "Senior",
            "work_mode": "hybrid",
            "currency": "USD",
            "additional_requirements": "Cloud infrastructure focus",
            "clarity_rationale": "Role and state-level location require narrowing.",
            "clarification_questions": [
                "Which engineering discipline should we research?",
                "Which Texas metro should we target?",
            ],
        }
    )
    snapshot_before = deepcopy(state)

    payload = build_clarification_interrupt_payload(state)

    assert state == snapshot_before
    assert payload["interrupt_type"] == "clarification_required"
    assert payload["clarification_required"] is True
    assert isinstance(payload["message"], str) and payload["message"]
    assert payload["rationale"] == "Role and state-level location require narrowing."
    assert payload["questions"] == [
        "Which engineering discipline should we research?",
        "Which Texas metro should we target?",
    ]
    assert payload["questions"] is not state["clarification_questions"]
    assert payload["original_request"] == {
        "role": "Engineer",
        "location": "Texas",
        "seniority": "Senior",
        "work_mode": "hybrid",
        "currency": "USD",
        "additional_requirements": "Cloud infrastructure focus",
    }
    assert payload["clarification_round"] == 1

    # Payload must be cleanly JSON-serializable for UI/checkpointer transport.
    round_tripped = json.loads(json.dumps(payload))
    assert round_tripped == payload


@pytest.mark.parametrize(
    ("bad_overrides", "exc_type"),
    [
        ({"clarification_questions": []}, ValueError),
        ({"clarification_questions": ["Q1?", "Q2?", "Q3?", "Q4?"]}, ValueError),
        ({"clarification_questions": ["   "]}, ValueError),
        ({"clarification_questions": "single string"}, TypeError),
        (
            {
                "clarification_questions": ["Which discipline?"],
                "clarification_round_count": -1,
            },
            ValueError,
        ),
    ],
)
def test_build_clarification_interrupt_payload_rejects_invalid_state(
    bad_overrides: dict[str, object],
    exc_type: type[Exception],
) -> None:
    state = create_initial_state(bad_overrides)
    with pytest.raises(exc_type):
        build_clarification_interrupt_payload(state)


# ---------------------------------------------------------------------------
# 2. Graph Pause, Single/Multiple Questions, Checkpointing & Thread Isolation
# ---------------------------------------------------------------------------


def test_single_question_and_multi_question_ambiguous_requests_pause_cleanly() -> None:
    compiled = compile_graph(checkpointer=MemorySaver())

    # Single-question ambiguity (role ambiguous, location clear, seniority provided).
    single_cfg = build_thread_config("clarify-single-q")
    single_res = compiled.invoke(
        create_initial_state(
            {
                "role": "Engineer",
                "location": "Bangalore",
                "seniority": "Mid-level",
                "currency": "INR",
            }
        ),
        config=single_cfg,
    )
    assert "__interrupt__" in single_res
    assert len(single_res["__interrupt__"]) == 1
    single_payload = single_res["__interrupt__"][0].value
    assert single_payload["clarification_required"] is True
    assert len(single_payload["questions"]) == 1
    assert single_payload["original_request"]["role"] == "Engineer"
    assert single_payload["original_request"]["location"] == "Bangalore"
    assert single_payload["original_request"]["seniority"] == "Mid-level"
    assert single_payload["original_request"]["currency"] == "INR"

    # Multi-question ambiguity (UC-02: Engineer, Texas, seniority omitted -> 3 questions).
    multi_cfg = build_thread_config("clarify-multi-q")
    multi_res = compiled.invoke(
        create_initial_state({"role": "Engineer", "location": "Texas"}),
        config=multi_cfg,
    )
    assert "__interrupt__" in multi_res
    multi_payload = multi_res["__interrupt__"][0].value
    assert multi_payload["interrupt_type"] == "clarification_required"
    assert len(multi_payload["questions"]) == 3
    assert multi_payload["original_request"] == {
        "role": "Engineer",
        "location": "Texas",
        "seniority": None,
        "work_mode": None,
        "currency": None,
        "additional_requirements": None,
    }


def test_clear_request_does_not_interrupt_and_reaches_completion() -> None:
    compiled = compile_graph(checkpointer=MemorySaver())
    clear_cfg = build_thread_config("clarify-clear-skip")

    clear_res = compiled.invoke(
        create_initial_state(
            {
                "role": "Data Analyst",
                "location": "Bangalore",
                "seniority": "Mid-level",
                "currency": "INR",
                "is_sufficient_postings": True,
            }
        ),
        config=clear_cfg,
    )
    assert "__interrupt__" not in clear_res
    assert clear_res["run_status"] == "completed"
    assert clear_res["is_request_clear"] is True

    snap = get_thread_state(compiled, config=clear_cfg)
    assert snap.next == ()
    assert snap.tasks == ()


def test_interrupt_checkpoints_under_thread_and_isolates_multiple_threads() -> None:
    compiled = compile_graph(checkpointer=MemorySaver())
    thread_a = build_thread_config("hitl-thread-a")
    thread_b = build_thread_config("hitl-thread-b")
    thread_clear = build_thread_config("hitl-thread-clear")

    compiled.invoke(
        create_initial_state(
            {
                "role": "Engineer",
                "location": "Texas",
                "work_mode": "remote",
            }
        ),
        config=thread_a,
    )
    compiled.invoke(
        create_initial_state(
            {
                "role": "Data Analyst",
                "location": "India",
                "seniority": "Senior",
                "currency": "INR",
            }
        ),
        config=thread_b,
    )
    compiled.invoke(
        create_initial_state(
            {
                "role": "Rust Developer",
                "location": "Indore",
            }
        ),
        config=thread_clear,
    )

    snap_a = get_thread_state(compiled, config=thread_a)
    snap_b = get_thread_state(compiled, config=thread_b)
    snap_clear = get_thread_state(compiled, config=thread_clear)

    assert snap_a.next == ("clarification",)
    assert snap_a.values["role"] == "Engineer"
    assert snap_a.values["location"] == "Texas"
    payload_a = snap_a.tasks[0].interrupts[0].value
    assert len(payload_a["questions"]) == 3
    assert payload_a["original_request"]["work_mode"] == "remote"

    assert snap_b.next == ("clarification",)
    assert snap_b.values["role"] == "Data Analyst"
    assert snap_b.values["location"] == "India"
    payload_b = snap_b.tasks[0].interrupts[0].value
    assert len(payload_b["questions"]) == 1
    assert payload_b["original_request"]["currency"] == "INR"

    assert snap_clear.next == ()
    assert snap_clear.values["run_status"] == "degraded_completed"
    assert snap_clear.values["is_request_clear"] is True
