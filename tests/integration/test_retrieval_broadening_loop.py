"""End-to-end offline integration tests across Tasks 39–43 retrieval & broadening loop."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver
from pydantic import SecretStr

from talent_scout.config.settings import Settings
from talent_scout.graph import compile_graph, get_thread_state, invoke_with_thread
from talent_scout.schemas import SearchPlan, create_initial_state
from talent_scout.tools import (
    ADZUNA_SEARCH_TOOL_NAME,
    AdzunaClient,
    create_adzuna_search_tool,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
CACHE_ADZUNA_DIR = REPO_ROOT / ".cache" / "adzuna"


def _settings() -> Settings:
    return Settings(
        adzuna_app_id=SecretStr("loop_app_id_1111"),
        adzuna_app_key=SecretStr("loop_secret_key_2222"),
        gemini_api_key=SecretStr("loop_gemini_key_3333"),
    )


class _FakeResp:
    def __init__(self, json_data: Any, *, status_code: int = 200) -> None:
        self.status_code = status_code
        self.reason = "OK"
        self._json_data = json_data
        self.text = ""

    def json(self) -> Any:
        return self._json_data


def _extract_param_from_prompt(messages: Any, key: str) -> str:
    text = str(messages[-1].content)
    for line in text.splitlines():
        prefix = f"- {key}: "
        if line.strip().startswith(prefix):
            return line.strip()[len(prefix):].strip()
    raise AssertionError(f"Prompt missing {key!r}: {text}")


class _PlanEchoToolModel:
    """Offline mock model selecting tool arguments directly from each SearchPlan prompt."""

    def invoke(self, messages: Any) -> AIMessage:
        country = _extract_param_from_prompt(messages, "country_code")
        query = _extract_param_from_prompt(messages, "primary_query")
        location = _extract_param_from_prompt(messages, "location_filter")
        results_per_page = int(_extract_param_from_prompt(messages, "results_per_page"))
        max_days_raw = _extract_param_from_prompt(messages, "max_days_old")
        max_days_old = None if max_days_raw == "omit" else int(max_days_raw)
        retrieval_key = _extract_param_from_prompt(messages, "retrieval_key")

        return AIMessage(
            content="",
            tool_calls=[
                {
                    "name": ADZUNA_SEARCH_TOOL_NAME,
                    "args": {
                        "country_code": country,
                        "primary_query": query,
                        "location_filter": location,
                        "results_per_page": results_per_page,
                        "max_days_old": max_days_old,
                        "page": 1,
                        "retrieval_key": retrieval_key,
                    },
                    "id": f"call_{retrieval_key}",
                    "type": "tool_call",
                }
            ],
        )


def test_cross_retry_cumulative_sufficiency_stops_at_retry_1() -> None:
    # Attempt 0: 6 unique relevant postings -> insufficient (< 10).
    # Retry 1: 8 raw postings (2 overlap Attempt 0, 1 irrelevant role, 5 net-new) -> cumulative 11 >= 10!
    batch_r0 = {
        "count": 6,
        "results": [
            {
                "id": f"sre-{i}",
                "title": "Staff Reliability Engineer",
                "company": {"display_name": f"Co{i}"},
                "location": {"display_name": "Pune, Maharashtra"},
            }
            for i in range(6)
        ],
    }
    batch_r1 = {
        "count": 14,
        "results": [
            # 2 duplicates with Attempt 0
            {
                "id": "sre-0",
                "title": "Staff Reliability Engineer",
                "company": {"display_name": "Co0"},
                "location": {"display_name": "Pune, Maharashtra"},
            },
            {
                "id": "sre-1",
                "title": "Staff Reliability Engineer",
                "company": {"display_name": "Co1"},
                "location": {"display_name": "Pune, Maharashtra"},
            },
            # 1 irrelevant role filtered out
            {
                "id": "off-1",
                "title": "Account Executive",
                "company": {"display_name": "SalesCo"},
                "location": {"display_name": "Pune, Maharashtra"},
            },
            # 5 net-new relevant postings
            *[
                {
                    "id": f"sre-new-{j}",
                    "title": "Site Reliability Engineer",
                    "company": {"display_name": f"NewCo{j}"},
                    "location": {"display_name": "Pune, Maharashtra"},
                }
                for j in range(5)
            ],
        ],
    }

    calls: list[dict[str, Any]] = []

    def fake_get(url: str, *, params: dict[str, Any], timeout: float) -> _FakeResp:
        calls.append({"url": url, **params})
        return _FakeResp(batch_r0 if len(calls) == 1 else batch_r1)

    tool = create_adzuna_search_tool(client=AdzunaClient(settings=_settings(), http_get=fake_get))
    graph = compile_graph(
        checkpointer=MemorySaver(),
        bound_model=_PlanEchoToolModel(),
        adzuna_tool=tool,
    )

    final_state = invoke_with_thread(
        graph,
        create_initial_state(
            {
                "role": "Staff Reliability Engineer",
                "location": "Pune",
                "seniority": "Staff",
                "additional_requirements": "Posted within last 14 days",
            }
        ),
        thread_id="loop-retry1-sufficient",
    )

    assert len(calls) == 2  # Initial + Retry 1 ONLY (Retry 2 skipped)
    assert calls[0]["what"] == "staff reliability engineer"
    assert calls[0]["max_days_old"] == 14
    assert calls[1]["what"] == "reliability engineer"
    assert "max_days_old" not in calls[1]
    assert calls[1]["where"] == "Pune"  # Retry 1 preserves exact city

    assert final_state["retry_count"] == 1
    assert final_state["api_requests_made"] == 2
    assert final_state["pages_fetched"] == 2
    assert final_state["duplicates_removed_count"] == 2
    assert final_state["irrelevant_removed_count"] == 1
    assert len(final_state["filtered_postings"]) == 11
    assert final_state["is_sufficient_postings"] is True
    assert final_state["analysis_mode"] == "normal"
    assert final_state["run_status"] == "completed"
    assert len(final_state["broadening_history"]) == 1


def test_indore_rust_zero_result_exhausts_two_retries_into_degraded_zero() -> None:
    indore_zero = json.loads(
        (CACHE_ADZUNA_DIR / "in_rust_developer_indore.json").read_text(encoding="utf-8")
    )
    calls: list[dict[str, Any]] = []

    def fake_get(url: str, *, params: dict[str, Any], timeout: float) -> _FakeResp:
        calls.append({"url": url, **params})
        return _FakeResp(indore_zero)

    tool = create_adzuna_search_tool(client=AdzunaClient(settings=_settings(), http_get=fake_get))
    graph = compile_graph(
        checkpointer=MemorySaver(),
        bound_model=_PlanEchoToolModel(),
        adzuna_tool=tool,
    )

    final_state = invoke_with_thread(
        graph,
        create_initial_state({"role": "Rust Developer", "location": "Indore", "seniority": "Senior"}),
        thread_id="loop-indore-zero",
    )
    checkpoint = get_thread_state(graph, thread_id="loop-indore-zero")

    assert len(calls) == 3  # Initial + Retry 1 + Retry 2 (hard cap 2 retries)
    assert calls[0]["where"] == "Indore"
    assert calls[1]["where"] == "Indore"
    assert calls[2]["where"] == "Madhya Pradesh"
    assert all("/in/search/1" in c["url"] for c in calls)

    assert final_state["retry_count"] == 2
    assert final_state["api_requests_made"] == 3
    assert final_state["pages_fetched"] == 3
    assert len(final_state["broadening_history"]) == 2
    assert final_state["analysis_mode"] == "degraded_zero"
    assert final_state["degraded_mode"] is True
    assert final_state["run_status"] == "degraded_completed"
    assert checkpoint.values["retry_count"] == 2


def test_sparse_result_after_two_retries_enters_degraded_sparse() -> None:
    calls = 0

    def fake_get(*_a: Any, **_kw: Any) -> _FakeResp:
        nonlocal calls
        calls += 1
        return _FakeResp(
            {
                "count": 3,
                "results": [
                    {
                        "id": f"kochi-{calls}",
                        "title": "Rust Developer" if calls < 3 else "Systems Engineer Rust",
                        "company": {"display_name": f"Co{calls}"},
                        "location": {"display_name": "Kochi, Kerala"},
                    }
                ],
            }
        )

    tool = create_adzuna_search_tool(client=AdzunaClient(settings=_settings(), http_get=fake_get))
    graph = compile_graph(
        checkpointer=MemorySaver(),
        bound_model=_PlanEchoToolModel(),
        adzuna_tool=tool,
    )

    final_state = invoke_with_thread(
        graph,
        create_initial_state({"role": "Rust Developer", "location": "Kochi"}),
        thread_id="loop-sparse",
    )

    assert calls == 3
    assert final_state["retry_count"] == 2
    assert len(final_state["filtered_postings"]) == 3
    assert final_state["analysis_mode"] == "degraded_sparse"
    assert final_state["degraded_mode"] is True
    assert final_state["run_status"] == "degraded_completed"


def test_strict_essential_constraints_early_stop_without_wasting_retry_calls() -> None:
    calls = 0

    def fake_get(*_a: Any, **_kw: Any) -> _FakeResp:
        nonlocal calls
        calls += 1
        return _FakeResp({"count": 0, "results": []})

    tool = create_adzuna_search_tool(client=AdzunaClient(settings=_settings(), http_get=fake_get))
    graph = compile_graph(
        checkpointer=MemorySaver(),
        bound_model=_PlanEchoToolModel(),
        adzuna_tool=tool,
    )

    final_state = invoke_with_thread(
        graph,
        create_initial_state(
            {
                "role": "Rust Developer",
                "location": "Indore",
                "additional_requirements": "Strictly Indore only and must require Rust (no alternative languages).",
            }
        ),
        thread_id="loop-early-stop-locked",
    )

    # Lock prevents both synonyms and location expansion; stops cleanly after 1 initial call!
    assert calls == 1
    assert final_state["retry_count"] == 0
    assert final_state["api_requests_made"] == 1
    assert isinstance(final_state["search_plan"], SearchPlan)
    assert final_state["degraded_mode"] is True
    assert final_state["analysis_mode"] == "degraded_zero"
    assert final_state["run_status"] == "degraded_completed"
