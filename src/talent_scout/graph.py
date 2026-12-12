"""LangGraph workflow topology with offline stub nodes for Talent Market Scout (Task 28).

Implements the end-to-end ``StateGraph`` topology specified in ``docs/ARCHITECTURE.md``
and ``docs/APP_FLOW.md`` using lightweight, deterministic, offline stub nodes over
``AgentState``. No ``MemorySaver`` checkpointing (Task 29), intake validation (Task 30),
LLM calls, or Adzuna API requests occur here.
"""

from __future__ import annotations

from typing import Literal

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from talent_scout.schemas.state import AgentState

WORKFLOW_NODE_NAMES: tuple[str, ...] = (
    "request_intake",
    "clarity_evaluator",
    "clarification",
    "search_planner",
    "search_approval",
    "job_fetcher",
    "post_filter",
    "search_broadener",
    "skill_extractor",
    "analytics",
    "brief_generator",
    "report_renderer",
)


# ---------------------------------------------------------------------------
# Lightweight Deterministic Stub Nodes
# ---------------------------------------------------------------------------


def request_intake_stub(state: AgentState) -> dict[str, object]:
    """Stub for ``request_intake`` (Task 30): transitions stage/status without mutating inputs."""
    next_status = state["run_status"]
    if next_status in ("initialized", "awaiting_clarification", "awaiting_plan_approval"):
        next_status = "running"
    return {
        "current_stage": "intake",
        "run_status": next_status,
    }


def clarity_evaluator_stub(state: AgentState) -> dict[str, object]:
    """Stub for ``clarity_evaluator`` (Task 31): preserves existing clarity flags and scope."""
    updates: dict[str, object] = {"current_stage": "clarity_evaluator"}
    if state["is_request_clear"]:
        updates["effective_role"] = state["effective_role"] or state["role"]
        updates["effective_location"] = state["effective_location"] or state["location"]
    return updates


def clarification_stub(state: AgentState) -> dict[str, object]:
    """Stub for ``clarification`` (Tasks 33-35): passes through without interrupt logic."""
    return {
        "current_stage": "clarification",
        "effective_role": state["effective_role"] or state["role"],
        "effective_location": state["effective_location"] or state["location"],
    }


def search_planner_stub(state: AgentState) -> dict[str, object]:
    """Stub for ``search_planner`` (Task 36): marks planning stage without external calls."""
    return {"current_stage": "search_planner"}


def search_approval_stub(state: AgentState) -> dict[str, object]:
    """Stub for optional ``search_approval`` (FR-25 / Task 68): honors ``plan_approved``."""
    updates: dict[str, object] = {"current_stage": "search_approval"}
    if state["plan_approved"] is False:
        updates["run_status"] = "cancelled"
    return updates


def job_fetcher_stub(state: AgentState) -> dict[str, object]:
    """Stub for ``job_fetcher`` (Task 40): offline no-op preserving retrieval state."""
    updates: dict[str, object] = {"current_stage": "job_fetcher"}
    if state["is_fatal_error"]:
        updates["run_status"] = "failed"
    return updates


def post_filter_stub(state: AgentState) -> dict[str, object]:
    """Stub for ``post_filter`` (Tasks 41-42): computes routing/batch flags from existing state."""
    filtered_count = len(state["filtered_postings"])
    updates: dict[str, object] = {
        "current_stage": "post_filter",
        "batch_mode_required": filtered_count > 200,
    }
    if state["is_sufficient_postings"]:
        updates["analysis_mode"] = state["analysis_mode"] or "normal"
    elif state["retry_count"] >= 2:
        updates["degraded_mode"] = True
        updates["analysis_mode"] = "degraded_sparse" if filtered_count > 0 else "degraded_zero"
    return updates


def search_broadener_stub(state: AgentState) -> dict[str, object]:
    """Stub for ``search_broadener`` (Task 43): advances bounded ``retry_count`` (max 2)."""
    return {
        "current_stage": "search_broadener",
        "retry_count": state["retry_count"] + 1,
    }


def skill_extractor_stub(state: AgentState) -> dict[str, object]:
    """Stub for ``skill_extractor`` (Task 45): offline pass-through preserving extracted skills."""
    return {"current_stage": "skill_extractor"}


def analytics_stub(state: AgentState) -> dict[str, object]:
    """Stub for ``analytics`` (Tasks 46-48): offline pass-through preserving metrics."""
    return {"current_stage": "analytics"}


def brief_generator_stub(state: AgentState) -> dict[str, object]:
    """Stub for ``brief_generator`` (Tasks 49-54): preserves brief fields and degraded baseline."""
    updates: dict[str, object] = {"current_stage": "brief_generator"}
    if state["analysis_mode"] == "degraded_zero":
        updates["degraded_mode"] = True
        updates["overall_confidence"] = state["overall_confidence"] or "LOW"
    return updates


def report_renderer_stub(state: AgentState) -> dict[str, object]:
    """Stub for ``report_renderer`` (Task 55): sets terminal ``run_status`` cleanly."""
    if state["is_fatal_error"]:
        terminal_status = "failed"
    elif state["degraded_mode"]:
        terminal_status = "degraded_completed"
    else:
        terminal_status = "completed"
    return {
        "current_stage": "report_renderer",
        "run_status": terminal_status,
    }


# ---------------------------------------------------------------------------
# Conditional Edge Routing Functions (ARCHITECTURE.md §2 & §4)
# ---------------------------------------------------------------------------


def route_after_clarity(state: AgentState) -> Literal["search_planner", "clarification"]:
    """Route clear requests directly to planning and ambiguous requests to clarification."""
    return "search_planner" if state["is_request_clear"] else "clarification"


def route_after_search_planner(
    state: AgentState,
) -> Literal["__end__", "search_approval", "job_fetcher"]:
    """Route to END on fatal planning errors, optional approval gate, or job retrieval."""
    if state["is_fatal_error"]:
        return END
    if state["plan_approval_enabled"]:
        return "search_approval"
    return "job_fetcher"


def route_after_search_approval(state: AgentState) -> Literal["__end__", "job_fetcher"]:
    """Abort cleanly to END when search plan is rejected or fatal; else proceed to fetch."""
    if state["is_fatal_error"] or state["plan_approved"] is False:
        return END
    return "job_fetcher"


def route_after_job_fetcher(state: AgentState) -> Literal["__end__", "post_filter"]:
    """Route fatal credential/API errors to END and all retrieved payloads to filtering."""
    if state["is_fatal_error"]:
        return END
    return "post_filter"


def route_after_post_filter(
    state: AgentState,
) -> Literal["skill_extractor", "search_broadener", "brief_generator"]:
    """Route sufficient or max-retried results through normal, sparse, or zero-posting paths."""
    if state["is_sufficient_postings"]:
        return "skill_extractor"
    if state["retry_count"] < 2:
        return "search_broadener"
    if len(state["filtered_postings"]) > 0:
        return "skill_extractor"
    return "brief_generator"


# ---------------------------------------------------------------------------
# Graph Factory & Compiled Interface
# ---------------------------------------------------------------------------


def build_graph() -> StateGraph[AgentState]:
    """Construct the uncompiled Talent Market Scout ``StateGraph`` over ``AgentState``."""
    builder: StateGraph[AgentState] = StateGraph(AgentState)

    builder.add_node("request_intake", request_intake_stub)
    builder.add_node("clarity_evaluator", clarity_evaluator_stub)
    builder.add_node("clarification", clarification_stub)
    builder.add_node("search_planner", search_planner_stub)
    builder.add_node("search_approval", search_approval_stub)
    builder.add_node("job_fetcher", job_fetcher_stub)
    builder.add_node("post_filter", post_filter_stub)
    builder.add_node("search_broadener", search_broadener_stub)
    builder.add_node("skill_extractor", skill_extractor_stub)
    builder.add_node("analytics", analytics_stub)
    builder.add_node("brief_generator", brief_generator_stub)
    builder.add_node("report_renderer", report_renderer_stub)

    builder.add_edge(START, "request_intake")
    builder.add_edge("request_intake", "clarity_evaluator")
    builder.add_conditional_edges(
        "clarity_evaluator",
        route_after_clarity,
        {
            "search_planner": "search_planner",
            "clarification": "clarification",
        },
    )
    builder.add_edge("clarification", "search_planner")
    builder.add_conditional_edges(
        "search_planner",
        route_after_search_planner,
        {
            END: END,
            "search_approval": "search_approval",
            "job_fetcher": "job_fetcher",
        },
    )
    builder.add_conditional_edges(
        "search_approval",
        route_after_search_approval,
        {
            END: END,
            "job_fetcher": "job_fetcher",
        },
    )
    builder.add_conditional_edges(
        "job_fetcher",
        route_after_job_fetcher,
        {
            END: END,
            "post_filter": "post_filter",
        },
    )
    builder.add_conditional_edges(
        "post_filter",
        route_after_post_filter,
        {
            "skill_extractor": "skill_extractor",
            "search_broadener": "search_broadener",
            "brief_generator": "brief_generator",
        },
    )
    builder.add_edge("search_broadener", "job_fetcher")
    builder.add_edge("skill_extractor", "analytics")
    builder.add_edge("analytics", "brief_generator")
    builder.add_edge("brief_generator", "report_renderer")
    builder.add_edge("report_renderer", END)

    return builder


def compile_graph() -> CompiledStateGraph:
    """Compile the stub ``StateGraph`` without checkpointing (Task 28)."""
    return build_graph().compile()


graph: CompiledStateGraph = compile_graph()
