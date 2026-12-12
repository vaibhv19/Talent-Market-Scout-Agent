"""Offline unit and integration tests for Task 35 vague & no-preference answer handling."""

from __future__ import annotations

from copy import deepcopy

from langgraph.checkpoint.memory import MemorySaver
import pytest

from talent_scout.graph import (
    compile_graph,
    get_thread_state,
    invoke_with_thread,
    resume_clarification,
)
from talent_scout.nodes import (
    MAX_CLARIFICATION_ROUNDS,
    assess_clarification_answer,
    clarification_node,
)
from talent_scout.schemas import create_initial_state

Q_ROLE = (
    "Which engineering discipline or specialization should we research instead of broad "
    "'Engineer' (for example, Software Engineer, Data Engineer, or Mechanical Engineer)?"
)
Q_LOC = (
    "Should we focus on a specific city/metro area within Texas "
    "(for example, a primary hiring hub) or run a Texas-wide scan?"
)
Q_SEN = "What target seniority level (for example, Junior, Mid-level, or Senior) should we benchmark?"


# ---------------------------------------------------------------------------
# 1. Deterministic Answer Classification Unit Tests
# ---------------------------------------------------------------------------


def test_meaningful_role_location_and_seniority_answers() -> None:
    res_role = assess_clarification_answer(
        Q_ROLE, "Software Engineer", original_role="Engineer", original_location="Texas"
    )
    res_loc = assess_clarification_answer(
        Q_LOC, "Austin, TX", original_role="Engineer", original_location="Texas"
    )
    res_sen = assess_clarification_answer(Q_SEN, "Senior", original_seniority=None)

    assert res_role["classification"] == "meaningful"
    assert res_role["resolved_value"] == "Software Engineer"
    assert res_role["assumption"] is None

    assert res_loc["classification"] == "meaningful"
    assert res_loc["resolved_value"] == "Austin, TX"
    assert res_loc["assumption"] is None

    assert res_sen["classification"] == "meaningful"
    assert res_sen["resolved_value"] == "Senior"
    assert res_sen["assumption"] is None


@pytest.mark.parametrize("vague_answer", ["I don't know", "not sure", "IDK", "TBD", "", "   ", "???"])
def test_vague_answers_preserve_original_without_fabricating(vague_answer: str) -> None:
    role_res = assess_clarification_answer(Q_ROLE, vague_answer, original_role="Engineer")
    loc_res = assess_clarification_answer(Q_LOC, vague_answer, original_location="Texas")
    sen_res = assess_clarification_answer(Q_SEN, vague_answer, original_seniority=None)

    assert role_res["classification"] == "vague"
    assert role_res["resolved_value"] == "Engineer"
    assert role_res["assumption"] is not None

    assert loc_res["classification"] == "vague"
    assert loc_res["resolved_value"] == "Texas"
    assert loc_res["assumption"] is not None

    assert sen_res["classification"] == "vague"
    assert sen_res["resolved_value"] is None
    assert sen_res["assumption"] is not None


@pytest.mark.parametrize(
    "no_pref_answer",
    [
        "No preference",
        "no pref",
        "Anything",
        "Anywhere",
        "Whatever is available",
        "Doesn't matter",
        "Up to you",
        "Flexible",
        "Open to any",
    ],
)
def test_explicit_no_preference_not_interpreted_as_concrete_value(no_pref_answer: str) -> None:
    role_res = assess_clarification_answer(Q_ROLE, no_pref_answer, original_role="Engineer")
    loc_res = assess_clarification_answer(Q_LOC, no_pref_answer, original_location="Texas")
    sen_res = assess_clarification_answer(Q_SEN, no_pref_answer, original_seniority=None)

    for assessed in (role_res, loc_res, sen_res):
        assert assessed["classification"] == "no_preference"
        assert assessed["assumption"] is not None
        assert "no-preference" in assessed["assumption"].lower()

    assert role_res["resolved_value"] == "Engineer"
    assert loc_res["resolved_value"] == "Texas"
    assert sen_res["resolved_value"] is None


def test_partially_useful_answers_refine_safely_with_logged_assumptions() -> None:
    sw_role = assess_clarification_answer(Q_ROLE, "software", original_role="Engineer")
    assert sw_role["classification"] == "partial"
    assert sw_role["resolved_value"] == "Software Engineer"
    assert sw_role["assumption"] is not None
    assert "Software Engineer" in sw_role["assumption"]

    sr_sw_role = assess_clarification_answer(
        Q_ROLE, "software", original_role="Senior Engineer"
    )
    assert sr_sw_role["classification"] == "partial"
    assert sr_sw_role["resolved_value"] == "Senior Software Engineer"

    statewide_loc = assess_clarification_answer(
        Q_LOC, "anywhere in TX", original_location="Texas"
    )
    assert statewide_loc["classification"] == "partial"
    assert statewide_loc["resolved_value"] == "Texas"
    assert statewide_loc["assumption"] is not None
    assert "Texas" in statewide_loc["assumption"]


# ---------------------------------------------------------------------------
# 2. End-to-End Mixed / Vague / No-Preference Graph Resumption & Loop Cap
# ---------------------------------------------------------------------------


def test_mixed_meaningful_and_vague_answers_update_and_record_assumptions() -> None:
    compiled = compile_graph(checkpointer=MemorySaver())
    thread_id = "vague-mixed-1"

    paused = invoke_with_thread(
        compiled,
        create_initial_state(
            {
                "role": "Engineer",
                "location": "Texas",
                "currency": "USD",
                "is_sufficient_postings": True,
            }
        ),
        thread_id=thread_id,
    )
    questions = paused["__interrupt__"][0].value["questions"]
    assert len(questions) == 3

    resumed = resume_clarification(
        compiled,
        [
            "Software Engineer",
            "I don't know",
            "No preference",
        ],
        thread_id=thread_id,
    )

    # Original request & full exact answers preserved.
    assert resumed["role"] == "Engineer"
    assert resumed["location"] == "Texas"
    assert resumed["currency"] == "USD"
    assert resumed["clarification_answers"] == {
        questions[0]: "Software Engineer",
        questions[1]: "I don't know",
        questions[2]: "No preference",
    }

    # Meaningful role applies; unresolved location/seniority do not invent values.
    assert resumed["effective_role"] == "Software Engineer"
    assert resumed["effective_location"] == "Texas"
    assert resumed["seniority"] is None
    assert resumed["is_request_clear"] is False
    assert resumed["clarification_round_count"] == 1
    assert len(resumed["clarification_assumptions"]) == 2
    assert any("Texas" in note for note in resumed["clarification_assumptions"])
    assert any("no-preference" in note.lower() for note in resumed["clarification_assumptions"])
    assert resumed["run_status"] == "completed"


def test_all_vague_and_empty_answers_continue_without_crashing_or_looping() -> None:
    compiled = compile_graph(checkpointer=MemorySaver())
    thread_id = "vague-all-empty"

    invoke_with_thread(
        compiled,
        create_initial_state({"role": "Engineer", "location": "Texas"}),
        thread_id=thread_id,
    )
    final_state = resume_clarification(
        compiled,
        ["   ", "Whatever is available", "not sure"],
        thread_id=thread_id,
    )

    assert final_state["effective_role"] == "Engineer"
    assert final_state["effective_location"] == "Texas"
    assert final_state["seniority"] is None
    assert final_state["clarification_round_count"] == 1
    assert len(final_state["clarification_assumptions"]) == 3
    assert final_state["run_status"] == "degraded_completed"
    assert get_thread_state(compiled, thread_id=thread_id).next == ()


def test_max_clarification_round_cap_prevents_repeated_interrupt_loops() -> None:
    assert MAX_CLARIFICATION_ROUNDS == 1
    state = create_initial_state(
        {
            "role": "Engineer",
            "location": "Texas",
            "clarification_questions": [Q_ROLE, Q_LOC],
            "clarification_answers": {Q_ROLE: "I don't know", Q_LOC: "Anywhere"},
            "clarification_round_count": MAX_CLARIFICATION_ROUNDS,
        }
    )
    snapshot_before = deepcopy(state)

    # Entering clarification_node at or beyond MAX_CLARIFICATION_ROUNDS must NOT call interrupt().
    updates = clarification_node(state)

    assert state == snapshot_before
    assert updates["current_stage"] == "clarification"
    assert updates["run_status"] == "running"
    assert updates["effective_role"] == "Engineer"
    assert updates["effective_location"] == "Texas"
    assert "clarification_round_count" not in updates
    assert any("Maximum clarification round cap" in a for a in updates["clarification_assumptions"])
