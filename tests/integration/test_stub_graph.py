"""Offline integration tests for Task 28 LangGraph StateGraph and stub topology."""

from __future__ import annotations

from collections import deque
from uuid import uuid4

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from talent_scout.graph import (
    WORKFLOW_NODE_NAMES,
    build_graph,
    build_thread_config,
    compile_graph,
    route_after_search_planner,
)
from talent_scout.schemas import create_initial_state


def _trace_nodes(
    initial_state: dict[str, object],
) -> tuple[list[str], dict[str, object]]:
    """Run ``stream`` and ``invoke`` offline with isolated MemorySaver thread IDs."""
    compiled = compile_graph()
    stream_cfg = build_thread_config(f"stub-stream-{uuid4().hex}")
    invoke_cfg = build_thread_config(f"stub-invoke-{uuid4().hex}")

    executed_nodes: list[str] = []
    for chunk in compiled.stream(initial_state, config=stream_cfg):
        executed_nodes.extend(chunk.keys())
    final_state = compiled.invoke(initial_state, config=invoke_cfg)
    return executed_nodes, final_state


def test_graph_construction_compilation_and_checkpointer() -> None:
    builder = build_graph()
    assert isinstance(builder, StateGraph)

    uncheckpointed = builder.compile()
    assert uncheckpointed.checkpointer is None

    compiled = compile_graph()
    assert isinstance(compiled, CompiledStateGraph)
    assert isinstance(compiled.checkpointer, MemorySaver)


def test_graph_topology_reachability_and_valid_edges() -> None:
    drawable = compile_graph().get_graph()
    registered = set(drawable.nodes.keys())
    expected_nodes = set(WORKFLOW_NODE_NAMES) | {START, END}
    assert registered == expected_nodes

    adjacency: dict[str, set[str]] = {node: set() for node in registered}
    reverse_adj: dict[str, set[str]] = {node: set() for node in registered}
    for edge in drawable.edges:
        assert edge.source in registered
        assert edge.target in registered
        adjacency[edge.source].add(edge.target)
        reverse_adj[edge.target].add(edge.source)

    # Every workflow node must be reachable from START.
    visited_from_start: set[str] = set()
    queue = deque([START])
    while queue:
        current = queue.popleft()
        if current in visited_from_start:
            continue
        visited_from_start.add(current)
        queue.extend(adjacency[current] - visited_from_start)
    assert visited_from_start == expected_nodes

    # Every workflow node must have a path to END and non-empty outgoing edges.
    for node in WORKFLOW_NODE_NAMES:
        assert adjacency[node], f"Node {node!r} has no outgoing edge"

    can_reach_end: set[str] = set()
    rev_queue = deque([END])
    while rev_queue:
        current = rev_queue.popleft()
        if current in can_reach_end:
            continue
        can_reach_end.add(current)
        rev_queue.extend(reverse_adj[current] - can_reach_end)
    assert can_reach_end == expected_nodes


def test_default_initial_state_executes_bounded_broadening_to_degraded_zero() -> None:
    initial = create_initial_state(
        {
            "role": "Rust Developer",
            "location": "Indore",
            "seniority": "Senior",
            "currency": "INR",
        }
    )
    executed_nodes, final_state = _trace_nodes(initial)

    assert executed_nodes == [
        "request_intake",
        "clarity_evaluator",
        "search_planner",
        "job_fetcher",
        "post_filter",
        "search_broadener",
        "job_fetcher",
        "post_filter",
        "search_broadener",
        "job_fetcher",
        "post_filter",
        "brief_generator",
        "report_renderer",
    ]
    assert final_state["retry_count"] == 2
    assert final_state["analysis_mode"] == "degraded_zero"
    assert final_state["degraded_mode"] is True
    assert final_state["overall_confidence"] == "LOW"
    assert final_state["run_status"] == "degraded_completed"
    assert final_state["current_stage"] == "report_renderer"
    # Existing user fields are preserved without mutation or API traffic.
    assert final_state["role"] == "Rust Developer"
    assert final_state["location"] == "Indore"
    assert final_state["seniority"] == "Senior"
    assert final_state["currency"] == "INR"
    assert final_state["api_requests_made"] == 0
    assert final_state["pages_fetched"] == 0


def test_clear_sufficient_path_skips_clarification_and_broadening() -> None:
    sample_postings = [{"posting_id": "101", "title": "Data Analyst"}]
    initial = create_initial_state(
        {
            "role": "Data Analyst",
            "location": "Bangalore",
            "seniority": "Mid-level",
            "currency": "INR",
            "is_request_clear": True,
            "is_sufficient_postings": True,
            "filtered_postings": sample_postings,
        }
    )
    executed_nodes, final_state = _trace_nodes(initial)

    assert executed_nodes == [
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
    assert final_state["effective_role"] == "Data Analyst"
    assert final_state["effective_location"] == "Bangalore"
    assert final_state["retry_count"] == 0
    assert final_state["batch_mode_required"] is False
    assert final_state["analysis_mode"] == "normal"
    assert final_state["degraded_mode"] is False
    assert final_state["run_status"] == "completed"
    assert final_state["filtered_postings"] == sample_postings


def test_sparse_degraded_and_batch_mode_flag_paths() -> None:
    sparse_initial = create_initial_state(
        {
            "role": "ML Engineer",
            "location": "Pune",
            "is_request_clear": True,
            "is_sufficient_postings": False,
            "retry_count": 2,
            "filtered_postings": [{"posting_id": "201", "title": "ML Engineer"}],
        }
    )
    sparse_nodes, sparse_final = _trace_nodes(sparse_initial)
    assert sparse_nodes == [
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
    assert sparse_final["analysis_mode"] == "degraded_sparse"
    assert sparse_final["degraded_mode"] is True
    assert sparse_final["run_status"] == "degraded_completed"

    many_postings = [{"posting_id": str(i), "title": "Data Analyst"} for i in range(205)]
    batch_initial = create_initial_state(
        {
            "role": "Data Analyst",
            "location": "Bangalore",
            "is_request_clear": True,
            "is_sufficient_postings": True,
            "filtered_postings": many_postings,
        }
    )
    _, batch_final = _trace_nodes(batch_initial)
    assert batch_final["batch_mode_required"] is True
    assert len(batch_final["filtered_postings"]) == 205


def test_optional_plan_approval_and_fatal_error_routes() -> None:
    approved_initial = create_initial_state(
        {
            "role": "Data Analyst",
            "location": "Bangalore",
            "is_request_clear": True,
            "plan_approval_enabled": True,
            "plan_approved": True,
            "is_sufficient_postings": True,
        }
    )
    approved_nodes, approved_final = _trace_nodes(approved_initial)
    assert "search_approval" in approved_nodes
    assert approved_final["run_status"] == "completed"

    rejected_initial = create_initial_state(
        {
            "role": "Data Analyst",
            "location": "Bangalore",
            "is_request_clear": True,
            "plan_approval_enabled": True,
            "plan_approved": False,
        }
    )
    rejected_nodes, rejected_final = _trace_nodes(rejected_initial)
    assert rejected_nodes == [
        "request_intake",
        "clarity_evaluator",
        "search_planner",
        "search_approval",
    ]
    assert rejected_final["run_status"] == "cancelled"

    fatal_initial = create_initial_state(
        {
            "role": "Data Analyst",
            "location": "Bangalore",
            "is_request_clear": True,
            "is_fatal_error": True,
        }
    )
    fatal_nodes, fatal_final = _trace_nodes(fatal_initial)
    assert fatal_nodes == ["request_intake"]
    assert fatal_final["is_fatal_error"] is True
    assert route_after_search_planner(fatal_initial) == END


def test_deterministic_repeated_execution_produces_identical_outputs() -> None:
    compiled = compile_graph()
    run_one = compiled.invoke(
        create_initial_state(
            {
                "role": "Data Analyst",
                "location": "Bangalore",
                "is_sufficient_postings": True,
                "started_at": "2026-12-13T00:00:00+00:00",
                "warnings": ["existing warning"],
                "run_notes": [
                    {"event_id": "seed_1", "stage": "test", "message": "seeded note"}
                ],
            }
        ),
        config=build_thread_config("det-run-1"),
    )
    run_two = compiled.invoke(
        create_initial_state(
            {
                "role": "Data Analyst",
                "location": "Bangalore",
                "is_sufficient_postings": True,
                "started_at": "2026-12-13T00:00:00+00:00",
                "warnings": ["existing warning"],
                "run_notes": [
                    {"event_id": "seed_1", "stage": "test", "message": "seeded note"}
                ],
            }
        ),
        config=build_thread_config("det-run-2"),
    )
    assert run_one == run_two
    assert run_one["warnings"] == ["existing warning"]
    assert len(run_one["run_notes"]) == 1
