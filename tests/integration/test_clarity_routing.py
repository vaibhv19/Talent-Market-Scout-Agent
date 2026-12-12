"""Offline unit and integration tests for Task 32 conditional clarity routing."""

from __future__ import annotations

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END
import pytest

from talent_scout.graph import (
    build_thread_config,
    compile_graph,
    get_thread_state,
    route_after_clarity,
)
from talent_scout.schemas import create_initial_state


# ---------------------------------------------------------------------------
# 1. Direct Router Unit Tests (route_after_clarity)
# ---------------------------------------------------------------------------


def test_route_after_clarity_clear_goes_to_search_planner() -> None:
    state = create_initial_state(
        {
            "role": "Data Analyst",
            "location": "Bangalore",
            "is_request_clear": True,
            "clarification_questions": [],
            "current_stage": "clarity_evaluator",
        }
    )
    assert route_after_clarity(state) == "search_planner"


def test_route_after_clarity_ambiguous_goes_to_clarification() -> None:
    state = create_initial_state(
        {
            "role": "Engineer",
            "location": "Texas",
            "is_request_clear": False,
            "clarification_questions": [
                "Which engineering discipline should we research?",
                "Which Texas metro should we target?",
            ],
            "current_stage": "clarity_evaluator",
        }
    )
    assert route_after_clarity(state) == "clarification"


def test_route_after_clarity_fatal_error_terminates_at_end() -> None:
    state = create_initial_state({"is_fatal_error": True})
    assert route_after_clarity(state) == END


@pytest.mark.parametrize(
    "missing_state",
    [
        {},
        {"role": "Data Analyst", "location": "Bangalore"},
        {"is_request_clear": None},
        {
            "current_stage": "clarity_evaluator",
            "is_request_clear": False,
            "clarification_questions": [],
        },
    ],
)
def test_route_after_clarity_rejects_missing_clarity_result(
    missing_state: dict[str, object],
) -> None:
    with pytest.raises(ValueError):
        route_after_clarity(missing_state)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("invalid_state", "exc_type"),
    [
        ("not-a-mapping", TypeError),
        ({"is_request_clear": "true"}, TypeError),
        ({"is_request_clear": 1}, TypeError),
        ({"is_request_clear": 0}, TypeError),
        ({"is_request_clear": False, "clarification_questions": "Which role?"}, TypeError),
        ({"is_request_clear": True, "clarification_questions": ["Should be empty"]}, ValueError),
        (
            {
                "is_request_clear": False,
                "clarification_questions": ["Q1?", "Q2?", "Q3?", "Q4?"],
            },
            ValueError,
        ),
        ({"is_request_clear": False, "clarification_questions": ["   "]}, ValueError),
        ({"is_request_clear": False, "clarification_questions": [123]}, ValueError),
    ],
)
def test_route_after_clarity_rejects_invalid_clarity_state(
    invalid_state: object,
    exc_type: type[Exception],
) -> None:
    with pytest.raises(exc_type):
        route_after_clarity(invalid_state)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# 2. Compiled Graph Integration & MemorySaver Isolation Tests
# ---------------------------------------------------------------------------


def test_compiled_graph_routes_clear_and_ambiguous_with_thread_isolation() -> None:
    compiled = compile_graph(checkpointer=MemorySaver())

    clear_input = create_initial_state(
        {
            "role": "Data Analyst",
            "location": "Bangalore",
            "is_sufficient_postings": True,
        }
    )
    clear_cfg = build_thread_config("clarity-route-clear")
    clear_trace = [
        name for chunk in compiled.stream(clear_input, config=clear_cfg) for name in chunk.keys()
    ]
    assert clear_trace == [
        "request_intake",
        "clarity_evaluator",
        "search_planner",
        "job_fetcher",
        "post_filter",
        "skill_extractor",
        "analytics",
        "brief_generator",
        "report_renderer",
    ]
    assert "clarification" not in clear_trace

    ambiguous_input = create_initial_state({"role": "Engineer", "location": "Texas"})
    ambiguous_cfg = build_thread_config("clarity-route-ambiguous")
    ambiguous_trace = [
        name
        for chunk in compiled.stream(ambiguous_input, config=ambiguous_cfg)
        for name in chunk.keys()
    ]
    assert ambiguous_trace == [
        "request_intake",
        "clarity_evaluator",
        "__interrupt__",
    ]

    clear_snap = get_thread_state(compiled, config=clear_cfg)
    ambiguous_snap = get_thread_state(compiled, config=ambiguous_cfg)
    assert clear_snap.values["is_request_clear"] is True
    assert clear_snap.values["clarification_questions"] == []
    assert clear_snap.values["run_status"] == "completed"
    assert clear_snap.next == ()

    assert ambiguous_snap.values["is_request_clear"] is False
    assert len(ambiguous_snap.values["clarification_questions"]) == 3
    assert ambiguous_snap.next == ("clarification",)
    assert len(ambiguous_snap.tasks) == 1
    assert len(ambiguous_snap.tasks[0].interrupts) == 1


def test_intake_fatal_error_still_terminates_at_end_without_clarity_routing() -> None:
    compiled = compile_graph(checkpointer=MemorySaver())
    bad_cfg = build_thread_config("clarity-route-intake-fatal")
    invalid_input = create_initial_state({"role": "", "location": "Bangalore"})

    executed = [
        name for chunk in compiled.stream(invalid_input, config=bad_cfg) for name in chunk.keys()
    ]
    assert executed == ["request_intake"]

    snap = get_thread_state(compiled, config=bad_cfg)
    assert snap.values["is_fatal_error"] is True
    assert snap.values["run_status"] == "failed"
