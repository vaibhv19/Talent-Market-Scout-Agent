"""LangGraph workflow topology, MemorySaver checkpointing, and thread execution (Tasks 28-29).

Implements the end-to-end ``StateGraph`` topology specified in ``docs/ARCHITECTURE.md``
and ``docs/APP_FLOW.md`` over ``AgentState`` with ``MemorySaver`` checkpointing and
validated ``thread_id`` configuration. No intake validation (Task 30), LLM calls,
or Adzuna API requests occur here.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any, Literal, cast

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.store.base import BaseStore
from langgraph.types import Command, StateSnapshot

from talent_scout.nodes.analytics import analytics_node
from talent_scout.nodes.brief_generator import brief_generator_node, make_brief_generator_node
from talent_scout.nodes.clarification import (
    clarification_node,
    normalize_clarification_resume_payload,
)
from talent_scout.nodes.clarity_evaluator import clarity_evaluator_node
from talent_scout.nodes.job_fetcher import job_fetcher_node, make_job_fetcher_node
from talent_scout.nodes.post_filter import post_filter_node
from talent_scout.nodes.preference_hooks import (
    make_preference_loader_node,
    make_preference_saver_node,
)
from talent_scout.nodes.report_renderer import report_renderer_node
from talent_scout.nodes.request_intake import request_intake_node
from talent_scout.nodes.search_approval import (
    normalize_plan_approval_resume_payload,
    search_approval_node,
)
from talent_scout.nodes.search_broadener import search_broadener_node
from talent_scout.nodes.search_planner import search_planner_node
from talent_scout.nodes.skill_extractor import make_skill_extractor_node, skill_extractor_node
from talent_scout.schemas.search import SearchPlan
from talent_scout.schemas.state import AgentState
from talent_scout.services.filtering import extract_essential_constraints
from talent_scout.services.memory_store import resolve_preference_user_id
from talent_scout.services.sufficiency import MAX_BROADENING_RETRIES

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

_FORBIDDEN_CONFIG_KEYS: frozenset[str] = frozenset(
    {
        "adzuna_app_id",
        "adzuna_app_key",
        "gemini_api_key",
        "api_key",
        "app_id",
        "app_key",
        "secret",
        "password",
        "token",
    }
)

ALLOWED_CHECKPOINT_MSGPACK_MODULES: tuple[tuple[str, str], ...] = (
    ("talent_scout.schemas.search", "SearchPlan"),
    ("talent_scout.schemas.posting", "PostingRecord"),
    ("talent_scout.schemas.skills", "PostingSkillExtraction"),
    ("talent_scout.schemas.analytics", "DemandStats"),
    ("talent_scout.schemas.analytics", "CompensationStats"),
    ("talent_scout.schemas.brief", "TalentMarketBrief"),
)


def build_checkpoint_serializer() -> JsonPlusSerializer:
    """Create a MsgPack-safe LangGraph serializer allowing checkpointed AgentState models."""
    return JsonPlusSerializer(allowed_msgpack_modules=ALLOWED_CHECKPOINT_MSGPACK_MODULES)


def build_memory_checkpointer() -> MemorySaver:
    """Create a fresh ``MemorySaver`` configured with ``ALLOWED_CHECKPOINT_MSGPACK_MODULES``."""
    return MemorySaver(serde=build_checkpoint_serializer())


# ---------------------------------------------------------------------------
# Conditional Edge Routing Functions (ARCHITECTURE.md §2 & §4)
# ---------------------------------------------------------------------------


def route_after_intake(state: AgentState) -> Literal["__end__", "clarity_evaluator"]:
    """Terminate cleanly on fatal intake validation failures; else evaluate request clarity."""
    if state["is_fatal_error"]:
        return END
    return "clarity_evaluator"


def route_after_clarity(
    state: AgentState,
) -> Literal["__end__", "search_planner", "clarification"]:
    """Route clear requests to ``search_planner``, ambiguous to ``clarification``, or ``END``.

    Reads the clarity verdict already stored in ``AgentState`` and validates against
    missing, non-boolean, or contradictory clarity fields without calling external services.
    """
    if not isinstance(state, Mapping):
        raise TypeError(f"AgentState must be a mapping, got {type(state).__name__}.")

    if state.get("is_fatal_error") is True:
        return END

    if "is_request_clear" not in state or state["is_request_clear"] is None:
        raise ValueError("Missing clarity verdict ('is_request_clear') in AgentState.")

    is_clear = state["is_request_clear"]
    if not isinstance(is_clear, bool):
        raise TypeError(
            f"Invalid 'is_request_clear' in AgentState: expected bool, got {type(is_clear).__name__}."
        )

    questions = state.get("clarification_questions", [])
    if not isinstance(questions, Sequence) or isinstance(questions, (str, bytes)):
        raise TypeError(
            "Invalid 'clarification_questions' in AgentState: expected a sequence of strings."
        )
    for question in questions:
        if not isinstance(question, str) or not question.strip():
            raise ValueError(
                "Invalid 'clarification_questions' in AgentState: entries must be non-empty strings."
            )

    if is_clear:
        if len(questions) > 0:
            raise ValueError(
                "Contradictory clarity state: 'is_request_clear=True' cannot carry clarification_questions."
            )
        return "search_planner"

    if len(questions) > 3:
        raise ValueError(
            "Invalid clarity state: 'clarification_questions' cannot exceed 3 items."
        )
    if state.get("current_stage") == "clarity_evaluator" and len(questions) == 0:
        raise ValueError(
            "Invalid clarity state: ambiguous verdict from 'clarity_evaluator' requires 1-3 questions."
        )
    return "clarification"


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
) -> Literal["__end__", "skill_extractor", "search_broadener", "brief_generator"]:
    """Route sufficient, broadening-eligible, or max-retried degraded paths cleanly."""
    if not isinstance(state, Mapping):
        raise TypeError(f"AgentState must be a mapping, got {type(state).__name__}.")

    if state.get("is_fatal_error") is True:
        return END

    if "is_sufficient_postings" not in state or not isinstance(state["is_sufficient_postings"], bool):
        raise ValueError("Missing or invalid boolean 'is_sufficient_postings' in AgentState.")

    retry_count = state.get("retry_count", 0)
    if isinstance(retry_count, bool) or not isinstance(retry_count, int) or retry_count < 0:
        raise ValueError(f"Invalid 'retry_count' in AgentState: {retry_count!r}.")

    filtered = state.get("filtered_postings", ())
    if not isinstance(filtered, Sequence) or isinstance(filtered, (str, bytes)):
        raise TypeError("Invalid 'filtered_postings' in AgentState: expected sequence.")

    if state["is_sufficient_postings"]:
        return "skill_extractor"

    if not state.get("degraded_mode", False) and retry_count < MAX_BROADENING_RETRIES:
        return "search_broadener"

    if len(filtered) > 0:
        return "skill_extractor"
    return "brief_generator"


def route_after_search_broadener(
    state: AgentState,
) -> Literal["__end__", "job_fetcher", "skill_extractor", "brief_generator"]:
    """Continue to ``job_fetcher`` with a widened plan or halt early into degraded/fatal exit."""
    if not isinstance(state, Mapping):
        raise TypeError(f"AgentState must be a mapping, got {type(state).__name__}.")
    if state.get("is_fatal_error") is True:
        return END
    if state.get("degraded_mode") is True:
        filtered = state.get("filtered_postings", ())
        return "skill_extractor" if len(filtered) > 0 else "brief_generator"
    return "job_fetcher"


# ---------------------------------------------------------------------------
# Graph Factory, Compilation & Thread-Scoped Execution (Tasks 28-29)
# ---------------------------------------------------------------------------


def build_graph(
    *,
    bound_model: Any | None = None,
    adzuna_tool: Any | None = None,
    job_fetcher: Callable[[AgentState], dict[str, object]] | None = None,
    skill_extractor_llm: Any | None = None,
    skill_extractor: Callable[[AgentState], dict[str, object]] | None = None,
    brief_generator_llm: Any | None = None,
    brief_generator: Callable[[AgentState], dict[str, object]] | None = None,
    store: BaseStore | None = None,
) -> StateGraph[AgentState]:
    """Construct the uncompiled Talent Market Scout ``StateGraph`` over ``AgentState``."""
    builder: StateGraph[AgentState] = StateGraph(AgentState)

    active_job_fetcher = (
        job_fetcher
        if job_fetcher is not None
        else (
            make_job_fetcher_node(bound_model=bound_model, adzuna_tool=adzuna_tool)
            if (bound_model is not None or adzuna_tool is not None)
            else job_fetcher_node
        )
    )
    active_skill_extractor = (
        skill_extractor
        if skill_extractor is not None
        else (
            make_skill_extractor_node(skill_extractor_llm)
            if skill_extractor_llm is not None
            else skill_extractor_node
        )
    )
    active_brief_generator = (
        brief_generator
        if brief_generator is not None
        else (
            make_brief_generator_node(brief_generator_llm)
            if brief_generator_llm is not None
            else brief_generator_node
        )
    )

    if store is not None:
        builder.add_node("preference_loader", make_preference_loader_node(store))
    builder.add_node("request_intake", request_intake_node)
    builder.add_node("clarity_evaluator", clarity_evaluator_node)
    builder.add_node("clarification", clarification_node)
    builder.add_node("search_planner", search_planner_node)
    builder.add_node("search_approval", search_approval_node)
    builder.add_node("job_fetcher", active_job_fetcher)
    builder.add_node("post_filter", post_filter_node)
    builder.add_node("search_broadener", search_broadener_node)
    builder.add_node("skill_extractor", active_skill_extractor)
    builder.add_node("analytics", analytics_node)
    builder.add_node("brief_generator", active_brief_generator)
    builder.add_node("report_renderer", report_renderer_node)
    if store is not None:
        builder.add_node("preference_saver", make_preference_saver_node(store))

    if store is not None:
        builder.add_edge(START, "preference_loader")
        builder.add_edge("preference_loader", "request_intake")
    else:
        builder.add_edge(START, "request_intake")
    builder.add_conditional_edges(
        "request_intake",
        route_after_intake,
        {
            END: END,
            "clarity_evaluator": "clarity_evaluator",
        },
    )
    builder.add_conditional_edges(
        "clarity_evaluator",
        route_after_clarity,
        {
            END: END,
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
            END: END,
            "skill_extractor": "skill_extractor",
            "search_broadener": "search_broadener",
            "brief_generator": "brief_generator",
        },
    )
    builder.add_conditional_edges(
        "search_broadener",
        route_after_search_broadener,
        {
            END: END,
            "job_fetcher": "job_fetcher",
            "skill_extractor": "skill_extractor",
            "brief_generator": "brief_generator",
        },
    )
    builder.add_edge("skill_extractor", "analytics")
    builder.add_edge("analytics", "brief_generator")
    builder.add_edge("brief_generator", "report_renderer")
    if store is not None:
        builder.add_edge("report_renderer", "preference_saver")
        builder.add_edge("preference_saver", END)
    else:
        builder.add_edge("report_renderer", END)

    return builder


def compile_graph(
    checkpointer: BaseCheckpointSaver | None = None,
    *,
    bound_model: Any | None = None,
    adzuna_tool: Any | None = None,
    job_fetcher: Callable[[AgentState], dict[str, object]] | None = None,
    skill_extractor_llm: Any | None = None,
    skill_extractor: Callable[[AgentState], dict[str, object]] | None = None,
    brief_generator_llm: Any | None = None,
    brief_generator: Callable[[AgentState], dict[str, object]] | None = None,
    store: BaseStore | None = None,
) -> CompiledStateGraph:
    """Compile the ``StateGraph`` with an active ``MemorySaver`` checkpointer and optional ``Store``.

    When ``checkpointer`` is omitted, creates a fresh ``build_memory_checkpointer()``
    instance scoped to the returned compiled graph so unrelated callers never share
    global state and all checkpointed Pydantic state models remain strict-MsgPack safe.
    """
    active_checkpointer = (
        checkpointer if checkpointer is not None else build_memory_checkpointer()
    )
    return build_graph(
        bound_model=bound_model,
        adzuna_tool=adzuna_tool,
        job_fetcher=job_fetcher,
        skill_extractor_llm=skill_extractor_llm,
        skill_extractor=skill_extractor,
        brief_generator_llm=brief_generator_llm,
        brief_generator=brief_generator,
        store=store,
    ).compile(checkpointer=active_checkpointer, store=store)


def build_thread_config(
    thread_id: str,
    *,
    user_id: str | None = None,
) -> RunnableConfig:
    """Validate a non-empty ``thread_id`` (and optional ``user_id``) into ``RunnableConfig``."""
    if not isinstance(thread_id, str):
        raise TypeError(f"thread_id must be a non-empty string, got {type(thread_id).__name__}.")
    cleaned = thread_id.strip()
    if not cleaned:
        raise ValueError("thread_id must be a non-empty string.")
    configurable: dict[str, object] = {"thread_id": cleaned}
    if user_id is not None:
        configurable["user_id"] = resolve_preference_user_id(user_id)
    return cast(RunnableConfig, {"configurable": configurable})


def validate_thread_config(config: RunnableConfig | Mapping[str, object] | None) -> RunnableConfig:
    """Validate that ``config`` supplies a non-empty ``configurable.thread_id`` and no secrets."""
    if config is None or not isinstance(config, Mapping):
        raise ValueError("RunnableConfig containing 'configurable.thread_id' is required.")

    raw_configurable = config.get("configurable")
    if not isinstance(raw_configurable, Mapping):
        raise ValueError("RunnableConfig must include a 'configurable' mapping with 'thread_id'.")

    for key in raw_configurable:
        if isinstance(key, str) and key.strip().lower() in _FORBIDDEN_CONFIG_KEYS:
            raise ValueError(
                f"Credential or secret key {key!r} must not be stored in checkpoint configurable."
            )

    raw_thread_id = raw_configurable.get("thread_id")
    if not isinstance(raw_thread_id, str) or not raw_thread_id.strip():
        raise ValueError("RunnableConfig 'configurable.thread_id' must be a non-empty string.")

    normalized_configurable = dict(raw_configurable)
    normalized_configurable["thread_id"] = raw_thread_id.strip()
    if "user_id" in raw_configurable and raw_configurable["user_id"] is not None:
        normalized_configurable["user_id"] = resolve_preference_user_id(raw_configurable["user_id"])
    normalized_config = dict(config)
    normalized_config["configurable"] = normalized_configurable
    return cast(RunnableConfig, normalized_config)


def _resolve_thread_config(
    *,
    thread_id: str | None = None,
    config: RunnableConfig | Mapping[str, object] | None = None,
    user_id: str | None = None,
) -> RunnableConfig:
    """Resolve and validate a consistent thread-scoped ``RunnableConfig``."""
    if thread_id is None and config is None:
        raise ValueError("Either 'thread_id' or 'config' with 'configurable.thread_id' is required.")

    if thread_id is not None and config is not None:
        from_id = build_thread_config(thread_id, user_id=user_id)
        from_cfg = validate_thread_config(config)
        if from_id["configurable"]["thread_id"] != from_cfg["configurable"]["thread_id"]:
            raise ValueError("Provided 'thread_id' conflicts with 'config.configurable.thread_id'.")
        if user_id is not None:
            cfg_uid = from_cfg["configurable"].get("user_id")
            if cfg_uid is not None and cfg_uid != from_id["configurable"].get("user_id"):
                raise ValueError("Provided 'user_id' conflicts with 'config.configurable.user_id'.")
            merged_cfg = dict(from_cfg)
            merged_configurable = dict(from_cfg["configurable"])
            merged_configurable["user_id"] = from_id["configurable"]["user_id"]
            merged_cfg["configurable"] = merged_configurable
            return cast(RunnableConfig, merged_cfg)
        return from_cfg

    if thread_id is not None:
        return build_thread_config(thread_id, user_id=user_id)
    validated = validate_thread_config(config)
    if user_id is not None:
        resolved_uid = resolve_preference_user_id(user_id)
        cfg_uid = validated["configurable"].get("user_id")
        if cfg_uid is not None and cfg_uid != resolved_uid:
            raise ValueError("Provided 'user_id' conflicts with 'config.configurable.user_id'.")
        merged_cfg = dict(validated)
        merged_configurable = dict(validated["configurable"])
        merged_configurable["user_id"] = resolved_uid
        merged_cfg["configurable"] = merged_configurable
        return cast(RunnableConfig, merged_cfg)
    return validated


def _require_store_user_id_if_configured(
    compiled_graph: CompiledStateGraph,
    resolved_config: RunnableConfig,
) -> None:
    """Require an explicit ``user_id`` whenever a LangGraph ``Store`` is attached."""
    if getattr(compiled_graph, "store", None) is None:
        return
    configurable = resolved_config.get("configurable") or {}
    resolve_preference_user_id(configurable.get("user_id"))


def _require_checkpointer(compiled_graph: CompiledStateGraph) -> None:
    """Ensure ``compiled_graph`` has an active checkpointer for thread-scoped operations."""
    if compiled_graph.checkpointer is None:
        raise ValueError(
            "Compiled graph must have an active checkpointer for thread-scoped execution."
        )


def invoke_with_thread(
    compiled_graph: CompiledStateGraph,
    state_input: AgentState | Mapping[str, object] | Command | None,
    *,
    thread_id: str | None = None,
    config: RunnableConfig | Mapping[str, object] | None = None,
    user_id: str | None = None,
) -> AgentState:
    """Execute or resume ``compiled_graph`` under a validated ``thread_id`` checkpoint."""
    _require_checkpointer(compiled_graph)
    resolved_config = _resolve_thread_config(thread_id=thread_id, config=config, user_id=user_id)
    _require_store_user_id_if_configured(compiled_graph, resolved_config)
    result = compiled_graph.invoke(state_input, config=resolved_config)
    return cast(AgentState, result)


def get_thread_state(
    compiled_graph: CompiledStateGraph,
    *,
    thread_id: str | None = None,
    config: RunnableConfig | Mapping[str, object] | None = None,
) -> StateSnapshot:
    """Retrieve the latest checkpoint ``StateSnapshot`` for a validated ``thread_id``."""
    _require_checkpointer(compiled_graph)
    resolved_config = _resolve_thread_config(thread_id=thread_id, config=config)
    return compiled_graph.get_state(resolved_config)


def get_thread_history(
    compiled_graph: CompiledStateGraph,
    *,
    thread_id: str | None = None,
    config: RunnableConfig | Mapping[str, object] | None = None,
) -> list[StateSnapshot]:
    """Retrieve the ordered checkpoint history snapshots for a validated ``thread_id``."""
    _require_checkpointer(compiled_graph)
    resolved_config = _resolve_thread_config(thread_id=thread_id, config=config)
    return list(compiled_graph.get_state_history(resolved_config))


def resume_clarification(
    compiled_graph: CompiledStateGraph,
    answers: Mapping[object, object] | Sequence[object],
    *,
    thread_id: str | None = None,
    config: RunnableConfig | Mapping[str, object] | None = None,
    user_id: str | None = None,
) -> AgentState:
    """Resume an interrupted clarification checkpoint via ``Command(resume=...)``.

    Requires an active checkpointer, a valid ``thread_id`` paused at ``clarification``,
    and complete non-blank answers for every asked clarification question.
    """
    _require_checkpointer(compiled_graph)
    resolved_config = _resolve_thread_config(thread_id=thread_id, config=config, user_id=user_id)
    _require_store_user_id_if_configured(compiled_graph, resolved_config)
    snapshot = compiled_graph.get_state(resolved_config)
    if not snapshot.values or "clarification" not in snapshot.next:
        raise ValueError(
            "Cannot resume clarification: thread is not currently paused at 'clarification'."
        )

    questions = snapshot.values.get("clarification_questions", ())
    normalized_answers = normalize_clarification_resume_payload(answers, questions)
    result = compiled_graph.invoke(Command(resume=normalized_answers), config=resolved_config)
    return cast(AgentState, result)


def resume_search_approval(
    compiled_graph: CompiledStateGraph,
    decision: Mapping[str, object],
    *,
    thread_id: str | None = None,
    config: RunnableConfig | Mapping[str, object] | None = None,
    user_id: str | None = None,
) -> AgentState:
    """Resume an interrupted ``search_approval`` checkpoint via ``Command(resume=...)``.

    Requires an active checkpointer, a valid ``thread_id`` paused at ``search_approval``,
    and a valid approval/edit or cancellation payload before re-entering the graph.
    """
    _require_checkpointer(compiled_graph)
    resolved_config = _resolve_thread_config(thread_id=thread_id, config=config, user_id=user_id)
    _require_store_user_id_if_configured(compiled_graph, resolved_config)
    snapshot = compiled_graph.get_state(resolved_config)
    if not snapshot.values or "search_approval" not in snapshot.next:
        raise ValueError(
            "Cannot resume search approval: thread is not currently paused at 'search_approval'."
        )

    raw_plan = snapshot.values.get("search_plan")
    original_plan = (
        raw_plan
        if isinstance(raw_plan, SearchPlan)
        else SearchPlan.model_validate(raw_plan)
    )
    effective_role = (snapshot.values.get("effective_role") or snapshot.values.get("role") or "").strip()
    constraints = extract_essential_constraints(
        role=effective_role,
        additional_requirements=snapshot.values.get("additional_requirements"),
        work_mode=snapshot.values.get("work_mode"),
        clarification_answers=snapshot.values.get("clarification_answers"),
    )
    expected_retry = int(snapshot.values.get("retry_count") or 0)
    normalized = normalize_plan_approval_resume_payload(
        decision,
        original_plan,
        expected_retry_count=expected_retry,
        constraints=constraints,
    )
    resume_payload: dict[str, object] = (
        {"approved": False}
        if not normalized.approved
        else {"approved": True, "edited_plan": normalized.updated_plan.model_dump()}
    )
    result = compiled_graph.invoke(Command(resume=resume_payload), config=resolved_config)
    return cast(AgentState, result)
