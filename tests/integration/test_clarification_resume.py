"""Offline unit and integration tests for Task 34 Command(resume=...) clarification resumption."""

from __future__ import annotations

from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command
import pytest

from talent_scout.graph import (
    build_thread_config,
    compile_graph,
    get_thread_state,
    invoke_with_thread,
    resume_clarification,
)
from talent_scout.nodes import normalize_clarification_resume_payload
from talent_scout.schemas import create_initial_state


# ---------------------------------------------------------------------------
# 1. Resume Payload Contract & Normalization Unit Tests
# ---------------------------------------------------------------------------


def test_normalize_resume_payload_supports_question_index_list_and_wrapper() -> None:
    questions = [
        "Which engineering discipline should we research?",
        "Which Texas metro area should we target?",
        "What target seniority level should we benchmark?",
    ]
    expected = {
        questions[0]: "Software Engineer",
        questions[1]: "Austin, TX",
        questions[2]: "Senior",
    }

    assert (
        normalize_clarification_resume_payload(
            {
                questions[0]: "  Software Engineer  ",
                questions[1]: " Austin, TX ",
                questions[2]: " Senior ",
            },
            questions,
        )
        == expected
    )
    assert (
        normalize_clarification_resume_payload(
            {"0": "Software Engineer", "1": "Austin, TX", "2": "Senior"},
            questions,
        )
        == expected
    )
    assert (
        normalize_clarification_resume_payload(
            {0: "Software Engineer", 1: "Austin, TX", 2: "Senior"},
            questions,
        )
        == expected
    )
    assert (
        normalize_clarification_resume_payload(
            {"1": "Software Engineer", "2": "Austin, TX", "3": "Senior"},
            questions,
        )
        == expected
    )
    assert (
        normalize_clarification_resume_payload(
            ["Software Engineer", "Austin, TX", "Senior"],
            questions,
        )
        == expected
    )
    assert (
        normalize_clarification_resume_payload(
            {"answers": ["Software Engineer", "Austin, TX", "Senior"]},
            questions,
        )
        == expected
    )


@pytest.mark.parametrize(
    "missing_payload",
    [
        None,
        {},
        [],
        {"0": "Software Engineer", "1": "Austin, TX"},
        {"0": "Software Engineer", "1": "   ", "2": "Senior"},
        ["Software Engineer", "Austin, TX"],
        {"answers": {}},
    ],
)
def test_normalize_resume_payload_rejects_missing_or_blank_answers(
    missing_payload: object,
) -> None:
    questions = ["Q role?", "Q location?", "Q seniority?"]
    with pytest.raises(ValueError):
        normalize_clarification_resume_payload(missing_payload, questions)


@pytest.mark.parametrize(
    ("bad_payload", "exc_type"),
    [
        ("Software Engineer", TypeError),
        (123, TypeError),
        (True, TypeError),
        ({"0": 42, "1": "Austin, TX"}, TypeError),
        (["Software Engineer", None], TypeError),
        ({"unknown question": "Software Engineer", "1": "Austin, TX"}, ValueError),
        ({"0": "Software Engineer", "5": "Austin, TX"}, ValueError),
        ({"0": "Software Engineer", 0: "Duplicate"}, ValueError),
        ({"answers": ["Software Engineer", "Austin, TX"], "extra": 1}, ValueError),
    ],
)
def test_normalize_resume_payload_rejects_invalid_types_and_keys(
    bad_payload: object,
    exc_type: type[Exception],
) -> None:
    questions = ["Q role?", "Q location?"]
    with pytest.raises(exc_type):
        normalize_clarification_resume_payload(bad_payload, questions)


# ---------------------------------------------------------------------------
# 2. End-to-End Command(resume=...) Continuation & Checkpoint Tests
# ---------------------------------------------------------------------------


def test_resume_uc02_updates_state_preserves_originals_and_continues_graph() -> None:
    compiled = compile_graph(checkpointer=MemorySaver())
    thread_id = "resume-uc02-main"

    paused = invoke_with_thread(
        compiled,
        create_initial_state(
            {
                "role": "Engineer",
                "location": "Texas",
                "work_mode": "hybrid",
                "currency": "USD",
                "is_sufficient_postings": True,
                "run_notes": [
                    {"event_id": "seed_intake", "stage": "intake", "message": "seeded note"}
                ],
            }
        ),
        thread_id=thread_id,
    )
    assert "__interrupt__" in paused
    questions = paused["__interrupt__"][0].value["questions"]
    assert len(questions) == 3

    resumed = resume_clarification(
        compiled,
        {
            questions[0]: "Software Engineer",
            questions[1]: "Austin, TX",
            questions[2]: "Senior",
        },
        thread_id=thread_id,
    )

    # Original request & clarification questions preserved verbatim.
    assert resumed["role"] == "Engineer"
    assert resumed["location"] == "Texas"
    assert resumed["raw_request"]["role"] == "Engineer"
    assert resumed["raw_request"]["location"] == "Texas"
    assert resumed["clarification_questions"] == questions

    # Clarified answers and effective scope updated deterministically.
    assert resumed["clarification_answers"] == {
        questions[0]: "Software Engineer",
        questions[1]: "Austin, TX",
        questions[2]: "Senior",
    }
    assert resumed["effective_role"] == "Software Engineer"
    assert resumed["effective_location"] == "Austin, TX"
    assert resumed["seniority"] == "Senior"
    assert resumed["clarification_round_count"] == 1
    assert resumed["work_mode"] == "hybrid"
    assert resumed["currency"] == "USD"

    # Pre-interrupt run_notes did not duplicate on node re-entry, and graph reached completion.
    assert len(resumed["run_notes"]) == 1
    assert resumed["run_status"] == "completed"
    assert resumed["current_stage"] == "report_renderer"
    assert get_thread_state(compiled, thread_id=thread_id).next == ()


def test_direct_command_resume_stream_and_single_dimension_preservation() -> None:
    compiled = compile_graph(checkpointer=MemorySaver())
    cfg = build_thread_config("resume-single-dim")

    compiled.invoke(
        create_initial_state(
            {
                "role": "Engineer",
                "location": "Bangalore",
                "seniority": "Mid-level",
                "currency": "INR",
                "is_sufficient_postings": True,
            }
        ),
        config=cfg,
    )

    resumed_nodes = [
        name
        for chunk in compiled.stream(Command(resume=["Backend Engineer"]), config=cfg)
        for name in chunk.keys()
    ]
    assert resumed_nodes[0] == "clarification"
    assert resumed_nodes[1] == "search_planner"
    assert resumed_nodes[-1] == "report_renderer"

    snap = get_thread_state(compiled, config=cfg)
    assert snap.values["role"] == "Engineer"
    assert snap.values["location"] == "Bangalore"
    assert snap.values["effective_role"] == "Backend Engineer"
    assert snap.values["effective_location"] == "Bangalore"
    assert snap.values["seniority"] == "Mid-level"
    assert snap.values["clarification_round_count"] == 1


def test_resume_rejects_bad_thread_non_interrupted_and_repeated_resume() -> None:
    compiled = compile_graph(checkpointer=MemorySaver())

    # 1. Missing / blank / wrong thread_id rejected cleanly.
    with pytest.raises(ValueError, match="non-empty"):
        resume_clarification(compiled, ["Software Engineer"], thread_id="  ")
    with pytest.raises(ValueError, match="not currently paused"):
        resume_clarification(compiled, ["Software Engineer"], thread_id="non-existent-thread")

    # 2. Clear completed thread cannot be resumed as clarification.
    clear_cfg = build_thread_config("resume-already-clear")
    compiled.invoke(
        create_initial_state(
            {"role": "Data Analyst", "location": "Bangalore", "is_sufficient_postings": True}
        ),
        config=clear_cfg,
    )
    with pytest.raises(ValueError, match="not currently paused"):
        resume_clarification(compiled, ["Software Engineer"], config=clear_cfg)

    # 3. Intake-failed thread cannot be resumed as clarification.
    fatal_cfg = build_thread_config("resume-fatal-intake")
    compiled.invoke(
        create_initial_state({"role": "", "location": "Bangalore"}),
        config=fatal_cfg,
    )
    with pytest.raises(ValueError, match="not currently paused"):
        resume_clarification(compiled, ["Software Engineer"], config=fatal_cfg)

    # 4. Interrupted thread: invalid answers leave checkpoint paused so a valid retry succeeds,
    #    and a subsequent repeated resume after completion is rejected.
    ambig_tid = "resume-retry-and-repeat"
    invoke_with_thread(
        compiled,
        create_initial_state(
            {"role": "Engineer", "location": "Bangalore", "seniority": "Senior"}
        ),
        thread_id=ambig_tid,
    )
    with pytest.raises(ValueError, match="empty"):
        resume_clarification(compiled, {}, thread_id=ambig_tid)
    assert get_thread_state(compiled, thread_id=ambig_tid).next == ("clarification",)

    completed = resume_clarification(compiled, ["Cloud Engineer"], thread_id=ambig_tid)
    assert completed["effective_role"] == "Cloud Engineer"
    with pytest.raises(ValueError, match="not currently paused"):
        resume_clarification(compiled, ["Cloud Engineer"], thread_id=ambig_tid)


def test_thread_isolation_across_interrupted_and_resumed_sessions() -> None:
    compiled = compile_graph(checkpointer=MemorySaver())

    invoke_with_thread(
        compiled,
        create_initial_state({"role": "Engineer", "location": "Texas"}),
        thread_id="iso-thread-1",
    )
    invoke_with_thread(
        compiled,
        create_initial_state({"role": "Engineer", "location": "Texas"}),
        thread_id="iso-thread-2",
    )

    out1 = resume_clarification(
        compiled,
        {"0": "Software Engineer", "1": "Austin, TX", "2": "Mid-level"},
        thread_id="iso-thread-1",
    )
    # Resuming iso-thread-1 must leave iso-thread-2 paused cleanly at clarification.
    snap2_paused = get_thread_state(compiled, thread_id="iso-thread-2")
    assert snap2_paused.next == ("clarification",)
    assert snap2_paused.values["clarification_answers"] == {}

    out2 = resume_clarification(
        compiled,
        ["Data Engineer", "Dallas, TX", "Senior"],
        thread_id="iso-thread-2",
    )
    assert out1["effective_role"] == "Software Engineer"
    assert out1["effective_location"] == "Austin, TX"
    assert out2["effective_role"] == "Data Engineer"
    assert out2["effective_location"] == "Dallas, TX"
