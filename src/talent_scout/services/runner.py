"""High-level thread-scoped workflow runner and artifact exporter (Task 56).

Wraps ``compile_graph``, ``invoke_with_thread``, ``resume_clarification``, and
``get_thread_state`` cleanly for offline tests, CLI harnesses, sample runs, and the
recommended Streamlit frontend without exposing secrets or calling external APIs directly.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph.state import CompiledStateGraph
from langgraph.store.base import BaseStore
from langgraph.types import StateSnapshot

from talent_scout.graph import (
    compile_graph,
    get_thread_state,
    invoke_with_thread,
    resume_clarification,
    resume_search_approval,
)
from talent_scout.schemas.brief import TalentMarketBrief
from talent_scout.schemas.state import AgentState, create_initial_state
from talent_scout.services.memory_store import resolve_preference_user_id
from talent_scout.services.renderer import build_brief_slug


@dataclass(frozen=True)
class BriefExecutionResult:
    """Normalized execution outcome returned by :class:`TalentMarketScoutRunner`."""

    thread_id: str
    interrupted: bool
    interrupt_payload: Any | None
    state: dict[str, Any]
    market_brief: TalentMarketBrief | None
    brief_json: str | None
    brief_markdown: str | None


def _parse_execution_outcome(thread_id: str, final_state: dict[str, Any]) -> BriefExecutionResult:
    interrupts = final_state.get("__interrupt__")
    if interrupts:
        first = interrupts[0]
        payload = getattr(first, "value", first)
        return BriefExecutionResult(
            thread_id=thread_id,
            interrupted=True,
            interrupt_payload=payload,
            state=final_state,
            market_brief=None,
            brief_json=None,
            brief_markdown=None,
        )

    raw_brief = final_state.get("market_brief")
    brief: TalentMarketBrief | None = None
    if isinstance(raw_brief, TalentMarketBrief):
        brief = raw_brief
    elif isinstance(raw_brief, Mapping):
        brief = TalentMarketBrief.model_validate(raw_brief)

    return BriefExecutionResult(
        thread_id=thread_id,
        interrupted=False,
        interrupt_payload=None,
        state=final_state,
        market_brief=brief,
        brief_json=final_state.get("brief_json"),
        brief_markdown=final_state.get("brief_markdown"),
    )


class TalentMarketScoutRunner:
    """Managed session runner around a compiled ``MemorySaver`` Talent Market Scout graph."""

    def __init__(
        self,
        *,
        compiled_graph: CompiledStateGraph | None = None,
        checkpointer: BaseCheckpointSaver | None = None,
        store: BaseStore | None = None,
        user_id: str | None = None,
        bound_model: Any | None = None,
        adzuna_tool: Any | None = None,
        skill_extractor_llm: Any | None = None,
        brief_generator_llm: Any | None = None,
        job_fetcher: Any | None = None,
        skill_extractor: Any | None = None,
        brief_generator: Any | None = None,
    ) -> None:
        if compiled_graph is not None:
            graph_store: BaseStore | None = getattr(compiled_graph, "store", None)
            if store is not None:
                if graph_store is None:
                    raise ValueError(
                        "Cannot pass 'store' when 'compiled_graph' was compiled without a Store; "
                        "compile the graph with 'store=...' or omit 'compiled_graph'."
                    )
                if store is not graph_store:
                    raise ValueError(
                        "Provided 'store' must be the exact same Store instance as 'compiled_graph.store'."
                    )
            self.graph: CompiledStateGraph = compiled_graph
            self.store: BaseStore | None = graph_store
        else:
            self.graph = compile_graph(
                checkpointer=checkpointer,
                store=store,
                bound_model=bound_model,
                adzuna_tool=adzuna_tool,
                skill_extractor_llm=skill_extractor_llm,
                brief_generator_llm=brief_generator_llm,
                job_fetcher=job_fetcher,
                skill_extractor=skill_extractor,
                brief_generator=brief_generator,
            )
            self.store = store if store is not None else getattr(self.graph, "store", None)
        self.user_id: str | None = (
            resolve_preference_user_id(user_id) if user_id is not None else None
        )

    def _resolve_effective_user_id(self, user_id: str | None) -> str | None:
        candidate = user_id if user_id is not None else self.user_id
        if self.store is not None:
            return resolve_preference_user_id(candidate)
        if candidate is not None:
            return resolve_preference_user_id(candidate)
        return None

    def start_run(
        self,
        *,
        thread_id: str,
        raw_request: Mapping[str, object],
        initial_overrides: Mapping[str, object] | None = None,
        user_id: str | None = None,
    ) -> BriefExecutionResult:
        """Start a new brief run from a raw hiring request dict."""
        effective_user_id = self._resolve_effective_user_id(user_id)
        overrides: dict[str, object] = {"raw_request": dict(raw_request)}
        if initial_overrides:
            overrides.update(initial_overrides)
        initial_state: AgentState = create_initial_state(overrides)
        final_state = invoke_with_thread(
            self.graph,
            initial_state,
            thread_id=thread_id,
            user_id=effective_user_id,
        )
        return _parse_execution_outcome(thread_id, final_state)

    def resume_run(
        self,
        *,
        thread_id: str,
        resume_payload: object,
        user_id: str | None = None,
    ) -> BriefExecutionResult:
        """Resume an interrupted clarification or search-approval run."""
        effective_user_id = self._resolve_effective_user_id(user_id)
        snapshot = self.inspect_state(thread_id=thread_id)
        next_nodes = getattr(snapshot, "next", ()) or ()
        if not snapshot.values or (
            "search_approval" not in next_nodes and "clarification" not in next_nodes
        ):
            raise ValueError(
                "Cannot resume run: thread is not currently paused at 'clarification' or 'search_approval'."
            )
        if "search_approval" in next_nodes:
            if not isinstance(resume_payload, Mapping):
                raise TypeError(
                    "Search approval resume payload must be a mapping with 'approved' bool."
                )
            final_state = resume_search_approval(
                self.graph,
                resume_payload,
                thread_id=thread_id,
                user_id=effective_user_id,
            )
            return _parse_execution_outcome(thread_id, final_state)
        final_state = resume_clarification(
            self.graph,
            resume_payload,  # type: ignore[arg-type]
            thread_id=thread_id,
            user_id=effective_user_id,
        )
        return _parse_execution_outcome(thread_id, final_state)

    def resume_plan_approval(
        self,
        *,
        thread_id: str,
        decision: Mapping[str, object],
        user_id: str | None = None,
    ) -> BriefExecutionResult:
        """Resume an interrupted ``search_approval`` checkpoint explicitly."""
        effective_user_id = self._resolve_effective_user_id(user_id)
        final_state = resume_search_approval(
            self.graph,
            decision,
            thread_id=thread_id,
            user_id=effective_user_id,
        )
        return _parse_execution_outcome(thread_id, final_state)

    def inspect_state(self, *, thread_id: str) -> StateSnapshot:
        """Return the latest ``StateSnapshot`` for ``thread_id``."""
        return get_thread_state(self.graph, thread_id=thread_id)


def export_brief_artifacts(
    result: BriefExecutionResult,
    output_dir: Path,
    *,
    filename_stem: str | None = None,
) -> tuple[Path, Path]:
    """Write ``.json`` and ``.md`` brief outputs to ``output_dir`` cleanly."""
    if result.market_brief is None or not result.brief_json or not result.brief_markdown:
        raise ValueError("Cannot export brief artifacts before a validated brief is rendered.")
    stem = filename_stem or build_brief_slug(
        result.market_brief.role,
        result.market_brief.location,
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / f"{stem}.json"
    md_path = output_dir / f"{stem}.md"
    json_path.write_text(result.brief_json, encoding="utf-8")
    md_path.write_text(result.brief_markdown, encoding="utf-8")
    return json_path, md_path
