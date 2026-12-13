"""Offline unit and graph integration tests for Task 40 job_fetcher node."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver
from pydantic import SecretStr
import pytest

from talent_scout.config.settings import Settings
from talent_scout.graph import compile_graph, get_thread_state, invoke_with_thread
from talent_scout.nodes import make_job_fetcher_node
from talent_scout.schemas import PostingRecord, SearchPlan, create_initial_state
from talent_scout.tools import (
    ADZUNA_SEARCH_TOOL_NAME,
    AdzunaClient,
    create_adzuna_search_tool,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
CACHE_ADZUNA_DIR = REPO_ROOT / ".cache" / "adzuna"

TEST_APP_ID = "fetcher_app_id_3344"
TEST_APP_KEY = "fetcher_secret_key_5566"
TEST_GEMINI_KEY = "AIzaSyFetcherSecretKey9900"


def _make_settings() -> Settings:
    return Settings(
        adzuna_app_id=SecretStr(TEST_APP_ID),
        adzuna_app_key=SecretStr(TEST_APP_KEY),
        gemini_api_key=SecretStr(TEST_GEMINI_KEY),
    )


def _make_plan(**overrides: Any) -> SearchPlan:
    base: dict[str, Any] = {
        "primary_query": "data analyst",
        "title_variants": ["Data Analyst"],
        "country_code": "in",
        "location_filter": "Bangalore",
        "target_posting_count": 50,
        "results_per_page": 50,
    }
    base.update(overrides)
    return SearchPlan(**base)


class _FakeResponse:
    def __init__(self, *, status_code: int = 200, json_data: Any = None, text: str = "") -> None:
        self.status_code = status_code
        self.reason = "OK" if status_code == 200 else "Error"
        self._json_data = json_data
        self.text = text

    def json(self) -> Any:
        return self._json_data


class _FakeBoundToolModel:
    def __init__(self, response: Any = None, *, error: Exception | None = None) -> None:
        self._response = response
        self._error = error
        self.prompts: list[Any] = []

    def invoke(self, messages: Any) -> Any:
        self.prompts.append(messages)
        if self._error is not None:
            raise self._error
        return self._response


def test_job_fetcher_executes_model_tool_call_and_stores_traceable_batch() -> None:
    payload = json.loads(
        (CACHE_ADZUNA_DIR / "in_data_analyst_bangalore.json").read_text(encoding="utf-8")
    )
    http_calls = 0

    def fake_get(*_args: Any, **_kwargs: Any) -> _FakeResponse:
        nonlocal http_calls
        http_calls += 1
        return _FakeResponse(status_code=200, json_data=payload)

    tool = create_adzuna_search_tool(
        client=AdzunaClient(settings=_make_settings(), http_get=fake_get)
    )
    fake_model = _FakeBoundToolModel(
        AIMessage(
            content="",
            tool_calls=[
                {
                    "name": ADZUNA_SEARCH_TOOL_NAME,
                    "args": {
                        "country_code": "in",
                        "primary_query": "data analyst",
                        "location_filter": "Bangalore",
                        "results_per_page": 50,
                    },
                    "id": "call_001",
                    "type": "tool_call",
                }
            ],
        )
    )
    node = make_job_fetcher_node(bound_model=fake_model, adzuna_tool=tool)
    state = create_initial_state({"search_plan": _make_plan(), "retry_count": 0})

    updates = node(state)

    assert http_calls == 1
    assert len(fake_model.prompts) == 1
    assert updates["current_stage"] == "job_fetcher"
    assert updates["api_requests_made"] == 1
    assert updates["pages_fetched"] == 1
    assert updates["api_total_count"] == 634
    assert "r0_q0_p1" in updates["raw_retrieval_batches"]
    postings = updates["raw_retrieval_batches"]["r0_q0_p1"]
    assert len(postings) == 50
    assert all(isinstance(p, PostingRecord) for p in postings)
    assert postings[0].retrieval_key == "r0_q0_p1"
    assert updates["search_queries_executed"][0]["outcome"] == "ok"
    assert updates["run_notes"][0]["event_id"] == "job_fetcher_ok_r0_q0_p1"
    assert updates.get("is_fatal_error") is not True


def test_job_fetcher_treats_zero_results_as_non_fatal() -> None:
    payload = json.loads(
        (CACHE_ADZUNA_DIR / "in_rust_developer_indore.json").read_text(encoding="utf-8")
    )
    tool = create_adzuna_search_tool(
        client=AdzunaClient(
            settings=_make_settings(),
            http_get=lambda *_a, **_kw: _FakeResponse(status_code=200, json_data=payload),
        )
    )
    fake_model = _FakeBoundToolModel(
        AIMessage(
            content="",
            tool_calls=[
                {
                    "name": ADZUNA_SEARCH_TOOL_NAME,
                    "args": {
                        "country_code": "in",
                        "primary_query": "rust developer",
                        "location_filter": "Indore",
                        "results_per_page": 50,
                    },
                    "id": "call_empty",
                    "type": "tool_call",
                }
            ],
        )
    )
    node = make_job_fetcher_node(bound_model=fake_model, adzuna_tool=tool)
    state = create_initial_state(
        {
            "search_plan": _make_plan(
                primary_query="rust developer",
                title_variants=["Rust Developer"],
                location_filter="Indore",
            ),
            "retry_count": 0,
        }
    )

    updates = node(state)

    assert updates.get("is_fatal_error") is not True
    assert updates["api_requests_made"] == 1
    assert updates["pages_fetched"] == 1
    assert updates["api_total_count"] == 0
    assert updates["raw_retrieval_batches"] == {"r0_q0_p1": []}
    assert updates["search_queries_executed"][0]["outcome"] == "zero_results"


@pytest.mark.parametrize(
    "bad_response",
    [
        AIMessage(content="I cannot call tools", tool_calls=[]),
        AIMessage(
            content="",
            tool_calls=[],
            invalid_tool_calls=[{"name": ADZUNA_SEARCH_TOOL_NAME, "args": "{bad", "id": "x", "error": "json"}],
        ),
        AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "wrong_tool_name",
                    "args": {
                        "country_code": "in",
                        "primary_query": "data analyst",
                        "location_filter": "Bangalore",
                    },
                    "id": "call_wrong",
                    "type": "tool_call",
                }
            ],
        ),
        AIMessage(
            content="",
            tool_calls=[
                {
                    "name": ADZUNA_SEARCH_TOOL_NAME,
                    "args": {
                        "country_code": "us",  # conflicts with 'in'
                        "primary_query": "data analyst",
                        "location_filter": "Bangalore",
                    },
                    "id": "call_mismatch",
                    "type": "tool_call",
                }
            ],
        ),
        AIMessage(
            content="",
            tool_calls=[
                {
                    "name": ADZUNA_SEARCH_TOOL_NAME,
                    "args": {
                        "country_code": "in",
                        "primary_query": "data analyst",
                        "location_filter": "Bangalore",
                        "results_per_page": 200,  # exceeds D-04 cap
                    },
                    "id": "call_d04",
                    "type": "tool_call",
                }
            ],
        ),
        AIMessage(
            content="",
            tool_calls=[
                {
                    "name": ADZUNA_SEARCH_TOOL_NAME,
                    "args": {
                        "country_code": "in",
                        "primary_query": "data analyst",
                        "location_filter": "Bangalore",
                    },
                    "id": "call_1",
                    "type": "tool_call",
                },
                {
                    "name": ADZUNA_SEARCH_TOOL_NAME,
                    "args": {
                        "country_code": "in",
                        "primary_query": "data analyst",
                        "location_filter": "Bangalore",
                    },
                    "id": "call_2",
                    "type": "tool_call",
                },
            ],
        ),
    ],
)
def test_job_fetcher_blocks_missing_malformed_or_invalid_tool_calls_before_http(
    bad_response: AIMessage,
) -> None:
    http_calls = 0

    def fail_if_called(*_a: Any, **_kw: Any) -> _FakeResponse:
        nonlocal http_calls
        http_calls += 1
        raise AssertionError("HTTP transport must not run on invalid tool call.")

    tool = create_adzuna_search_tool(
        client=AdzunaClient(settings=_make_settings(), http_get=fail_if_called)
    )
    node = make_job_fetcher_node(
        bound_model=_FakeBoundToolModel(bad_response),
        adzuna_tool=tool,
    )
    state = create_initial_state({"search_plan": _make_plan(), "retry_count": 0})

    updates = node(state)

    assert http_calls == 0
    assert updates["is_fatal_error"] is True
    assert updates["run_status"] == "failed"
    assert updates.get("pages_fetched", 0) == 0


def test_job_fetcher_handles_missing_plan_and_misconfigured_partial_dependencies() -> None:
    tool = create_adzuna_search_tool(client=AdzunaClient(settings=_make_settings()))
    partial_node = make_job_fetcher_node(bound_model=None, adzuna_tool=tool)
    res_partial = partial_node(create_initial_state({"search_plan": _make_plan()}))
    assert res_partial["is_fatal_error"] is True
    assert res_partial["run_status"] == "failed"

    missing_plan_node = make_job_fetcher_node(
        bound_model=_FakeBoundToolModel(AIMessage(content="")),
        adzuna_tool=tool,
    )
    res_missing = missing_plan_node(create_initial_state({}))
    assert res_missing["is_fatal_error"] is True
    assert res_missing["run_status"] == "failed"


def test_graph_executes_job_fetcher_and_routes_fatal_api_errors_to_end() -> None:
    payload = json.loads(
        (CACHE_ADZUNA_DIR / "in_data_analyst_bangalore.json").read_text(encoding="utf-8")
    )
    tool_ok = create_adzuna_search_tool(
        client=AdzunaClient(
            settings=_make_settings(),
            http_get=lambda *_a, **_kw: _FakeResponse(status_code=200, json_data=payload),
        )
    )
    model_ok = _FakeBoundToolModel(
        AIMessage(
            content="",
            tool_calls=[
                {
                    "name": ADZUNA_SEARCH_TOOL_NAME,
                    "args": {
                        "country_code": "in",
                        "primary_query": "data analyst",
                        "location_filter": "Bangalore",
                        "results_per_page": 50,
                    },
                    "id": "call_graph_ok",
                    "type": "tool_call",
                }
            ],
        )
    )

    graph_ok = compile_graph(
        checkpointer=MemorySaver(),
        bound_model=model_ok,
        adzuna_tool=tool_ok,
    )
    result_ok = invoke_with_thread(
        graph_ok,
        create_initial_state(
            {
                "role": "Data Analyst",
                "location": "Bangalore",
                "currency": "INR",
                "is_sufficient_postings": True,
            }
        ),
        thread_id="task40-graph-ok",
    )
    saved_ok = get_thread_state(graph_ok, thread_id="task40-graph-ok")

    assert result_ok["is_fatal_error"] is False
    assert result_ok["api_requests_made"] == 1
    assert result_ok["pages_fetched"] == 1
    assert result_ok["api_total_count"] == 634
    assert len(result_ok["raw_retrieval_batches"]["r0_q0_p1"]) == 50
    assert saved_ok.values["pages_fetched"] == 1

    # Fatal HTTP 401 terminates cleanly at END via route_after_job_fetcher without secret leak.
    tool_err = create_adzuna_search_tool(
        client=AdzunaClient(
            settings=_make_settings(),
            http_get=lambda *_a, **_kw: _FakeResponse(
                status_code=401,
                text=f"bad key app_key={TEST_APP_KEY}",
            ),
        )
    )
    graph_err = compile_graph(
        checkpointer=MemorySaver(),
        bound_model=model_ok,
        adzuna_tool=tool_err,
    )
    result_err = invoke_with_thread(
        graph_err,
        create_initial_state({"role": "Data Analyst", "location": "Bangalore"}),
        thread_id="task40-graph-err",
    )

    assert result_err["current_stage"] == "job_fetcher"
    assert result_err["run_status"] == "failed"
    assert result_err["is_fatal_error"] is True
    assert result_err["api_requests_made"] == 1
    assert result_err["pages_fetched"] == 0
    assert TEST_APP_KEY not in result_err["errors"][0]
    assert "[REDACTED]" in result_err["errors"][0]
