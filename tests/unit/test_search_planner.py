"""Offline unit and integration tests for Task 36 SearchPlan & search_planner_node."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from langgraph.checkpoint.memory import MemorySaver
from pydantic import ValidationError
import pytest

from talent_scout.graph import (
    compile_graph,
    get_thread_state,
    invoke_with_thread,
)
from talent_scout.nodes import (
    build_deterministic_search_plan,
    make_search_planner_node,
    search_planner_node,
)
from talent_scout.schemas import (
    D04_DEFAULT_TARGET_POSTING_COUNT,
    D04_MAX_RESULTS_PER_PAGE,
    SUPPORTED_ADZUNA_COUNTRY_CODES,
    SearchPlan,
    create_initial_state,
)
from talent_scout.services import (
    COUNTRY_DEFAULT_CURRENCY,
    LocationResolutionError,
    UnsupportedCountryError,
    resolve_location_and_country,
)


# ---------------------------------------------------------------------------
# 1. SearchPlan Pydantic Schema & Decision D-04 Validation
# ---------------------------------------------------------------------------


def test_search_plan_valid_defaults_and_d04_bounds() -> None:
    plan = SearchPlan(
        primary_query="  data analyst  ",
        title_variants=["Data Analyst", "  data analyst ", "BI Analyst"],
        country_code="IN",
        location_filter="  Bangalore  ",
    )

    assert plan.primary_query == "data analyst"
    assert plan.title_variants == ["Data Analyst", "BI Analyst"]
    assert plan.country_code == "in"
    assert plan.location_filter == "Bangalore"
    assert plan.target_posting_count == D04_DEFAULT_TARGET_POSTING_COUNT == 50
    assert plan.results_per_page == D04_MAX_RESULTS_PER_PAGE == 50
    assert plan.broadening_attempt == 0
    assert plan.broadening_strategy is None


def test_search_plan_enforces_d04_single_page_cap_and_bounds() -> None:
    with pytest.raises(ValidationError):
        SearchPlan(
            primary_query="data analyst",
            country_code="in",
            location_filter="Bangalore",
            target_posting_count=51,
            results_per_page=50,
        )

    with pytest.raises(ValidationError):
        SearchPlan(
            primary_query="data analyst",
            country_code="in",
            location_filter="Bangalore",
            target_posting_count=30,
            results_per_page=20,
        )

    with pytest.raises(ValidationError):
        SearchPlan(
            primary_query="data analyst",
            country_code="in",
            location_filter="Bangalore",
            results_per_page=51,
        )

    with pytest.raises(ValidationError):
        SearchPlan(
            primary_query="data analyst",
            country_code="in",
            location_filter="Bangalore",
            target_posting_count=True,  # type: ignore[arg-type]
        )


def test_search_plan_rejects_invalid_country_broadening_blank_variants_and_extra_fields() -> None:
    assert "in" in SUPPORTED_ADZUNA_COUNTRY_CODES
    assert "us" in SUPPORTED_ADZUNA_COUNTRY_CODES

    with pytest.raises(ValidationError):
        SearchPlan(
            primary_query="data analyst",
            country_code="jp",
            location_filter="Tokyo",
        )

    with pytest.raises(ValidationError):
        SearchPlan(
            primary_query="data analyst",
            country_code="in",
            location_filter="Bangalore",
            broadening_attempt=3,
        )

    with pytest.raises(ValidationError):
        SearchPlan(
            primary_query="data analyst",
            country_code="in",
            location_filter="Bangalore",
            broadening_attempt=0,
            broadening_strategy="relax_recency",
        )

    with pytest.raises(ValidationError):
        SearchPlan(
            primary_query="data analyst",
            country_code="in",
            location_filter="Bangalore",
            title_variants=["   "],
        )

    with pytest.raises(ValidationError):
        SearchPlan(
            primary_query="data analyst",
            country_code="in",
            location_filter="Bangalore",
            unexpected_field="nope",  # type: ignore[call-arg]
        )


# ---------------------------------------------------------------------------
# 2. Country & Location Resolution Unit Tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("location", "currency", "expected_country", "expected_currency"),
    [
        ("Bangalore", None, "in", "INR"),
        ("Pune", None, "in", "INR"),
        ("Indore", None, "in", "INR"),
        ("San Francisco, CA", None, "us", "USD"),
        ("Sacramento, CA", None, "us", "USD"),
        ("Austin, TX", None, "us", "USD"),
        ("Indianapolis, IN", None, "us", "USD"),
        ("Wilmington, DE", None, "us", "USD"),
        ("Atlanta, GA", None, "us", "USD"),
        ("Bangalore, IN", None, "in", "INR"),
        ("Berlin, DE", None, "de", "EUR"),
        ("Toronto, CA", None, "ca", "CAD"),
        ("London", None, "gb", "GBP"),
        ("London, Ontario", None, "ca", "CAD"),
        ("Toronto, ON", None, "ca", "CAD"),
        ("Sydney, Australia", None, "au", "AUD"),
        ("Singapore", None, "sg", "SGD"),
        ("Berlin, Germany", None, "de", "EUR"),
        ("Amsterdam", None, "nl", "EUR"),
        ("Cambridge", "GBP", "gb", "GBP"),
    ],
)
def test_resolve_location_and_country_supported_markets(
    location: str,
    currency: str | None,
    expected_country: str,
    expected_currency: str,
) -> None:
    resolved = resolve_location_and_country(location, currency=currency)
    assert resolved.country_code == expected_country
    assert resolved.inferred_currency == expected_currency
    assert COUNTRY_DEFAULT_CURRENCY[expected_country] == expected_currency
    assert resolved.location_filter == " ".join(location.split())


@pytest.mark.parametrize("location", ["Tokyo, Japan", "Dubai, UAE", "Dublin, Ireland"])
def test_resolve_location_and_country_rejects_unsupported_countries(location: str) -> None:
    with pytest.raises(UnsupportedCountryError):
        resolve_location_and_country(location)


@pytest.mark.parametrize("location", ["", "   ", "Georgia", "Atlantis"])
def test_resolve_location_and_country_rejects_blank_or_ambiguous_unresolvable(location: str) -> None:
    with pytest.raises(LocationResolutionError):
        resolve_location_and_country(location)


# ---------------------------------------------------------------------------
# 3. Deterministic search_planner_node Behaviour
# ---------------------------------------------------------------------------


def test_search_planner_node_builds_plan_for_clear_request_without_mutating_state() -> None:
    state = create_initial_state(
        {
            "role": "Data Analyst",
            "location": "Bangalore",
            "effective_role": "Data Analyst",
            "effective_location": "Bangalore",
            "is_request_clear": True,
            "seniority": "Mid-level",
            "work_mode": "hybrid",
            "currency": "INR",
            "additional_requirements": "Focus on SQL and Python within last 30 days",
        }
    )
    snapshot = deepcopy(state)

    updates = search_planner_node(state)

    assert state == snapshot
    assert updates["current_stage"] == "search_planner"
    plan = updates["search_plan"]
    assert isinstance(plan, SearchPlan)
    assert plan == build_deterministic_search_plan(
        state,
        resolve_location_and_country("Bangalore", currency="INR"),
    )
    assert plan.primary_query == "data analyst"
    assert plan.title_variants == ["Data Analyst"]
    assert plan.country_code == "in"
    assert plan.location_filter == "Bangalore"
    assert plan.max_days_old == 30
    assert plan.seniority_filter == "Mid-level"
    assert plan.work_mode_filter == "hybrid"
    assert plan.target_posting_count == 50
    assert plan.results_per_page == 50
    assert plan.broadening_attempt == 0
    assert "data_limitations" not in updates


def test_search_planner_preserves_unresolved_task35_scope_and_logs_limitation() -> None:
    state = create_initial_state(
        {
            "role": "Engineer",
            "location": "Texas",
            "effective_role": "Engineer",
            "effective_location": "Texas",
            "is_request_clear": False,
            "clarification_assumptions": [
                "No engineering specialization was provided; proceeding with broad 'Engineer' scope."
            ],
        }
    )

    updates = search_planner_node(state)

    plan = updates["search_plan"]
    assert isinstance(plan, SearchPlan)
    assert plan.primary_query == "engineer"
    assert plan.title_variants == ["Engineer"]
    assert plan.country_code == "us"
    assert plan.location_filter == "Texas"
    assert plan.broadening_attempt == 0
    assert "data_limitations" in updates
    assert len(updates["data_limitations"]) == 1
    assert "Engineer" in updates["data_limitations"][0]
    assert "Texas" in updates["data_limitations"][0]


def test_search_planner_node_fails_cleanly_on_unsupported_country_and_redacts_secrets() -> None:
    state = create_initial_state(
        {
            "role": "Data Analyst",
            "location": "Tokyo, Japan",
            "effective_role": "Data Analyst",
            "effective_location": "Tokyo, Japan api_key=SecretTokenValue123456",
        }
    )

    updates = search_planner_node(state)

    assert updates["current_stage"] == "search_planner"
    assert updates["run_status"] == "failed"
    assert updates["is_fatal_error"] is True
    assert updates["completed_at"] is not None
    assert "SecretTokenValue123456" not in updates["errors"][0]
    assert "[REDACTED]" in updates["errors"][0]
    assert updates["run_notes"][0]["event_id"] == "search_planner_error"


# ---------------------------------------------------------------------------
# 4. Mocked Structured-Output LLM Boundary Tests
# ---------------------------------------------------------------------------


class _FakeStructuredRunnable:
    def __init__(self, payload: Any) -> None:
        self._payload = payload

    def invoke(self, _prompt_context: dict[str, object]) -> Any:
        return self._payload


class _FakeStructuredLLM:
    def __init__(self, payload: Any) -> None:
        self._payload = payload
        self.calls: list[tuple[type[Any], bool]] = []

    def with_structured_output(
        self,
        schema: type[Any],
        *,
        include_raw: bool = False,
    ) -> _FakeStructuredRunnable:
        self.calls.append((schema, include_raw))
        return _FakeStructuredRunnable(self._payload)


def test_make_search_planner_node_with_valid_mock_structured_llm() -> None:
    expected_plan = SearchPlan(
        primary_query="data analyst",
        title_variants=["Data Analyst", "Junior Data Analyst"],
        country_code="in",
        location_filter="Bangalore",
        target_posting_count=50,
        results_per_page=50,
    )
    fake_llm = _FakeStructuredLLM(
        {"raw": {"ok": True}, "parsed": expected_plan, "parsing_error": None}
    )
    node = make_search_planner_node(structured_llm=fake_llm)

    state = create_initial_state(
        {
            "role": "Data Analyst",
            "location": "Bangalore",
            "effective_role": "Data Analyst",
            "effective_location": "Bangalore",
            "is_request_clear": True,
        }
    )

    updates = node(state)

    assert fake_llm.calls == [(SearchPlan, True)]
    assert updates["search_plan"] == expected_plan
    assert updates.get("is_fatal_error") is not True


@pytest.mark.parametrize(
    "bad_payload",
    [
        {"raw": "broken", "parsed": None, "parsing_error": ValueError("invalid json")},
        {"raw": "empty", "parsed": None, "parsing_error": None},
        {
            "raw": "over-quota",
            "parsed": {
                "primary_query": "data analyst",
                "country_code": "in",
                "location_filter": "Bangalore",
                "target_posting_count": 200,
                "results_per_page": 50,
            },
            "parsing_error": None,
        },
        {
            "raw": "wrong-country",
            "parsed": SearchPlan(
                primary_query="data analyst",
                country_code="us",
                location_filter="Bangalore",
            ),
            "parsing_error": None,
        },
    ],
)
def test_make_search_planner_node_rejects_malformed_or_invalid_llm_output(
    bad_payload: dict[str, Any],
) -> None:
    node = make_search_planner_node(structured_llm=_FakeStructuredLLM(bad_payload))
    state = create_initial_state(
        {
            "role": "Data Analyst",
            "location": "Bangalore",
            "effective_role": "Data Analyst",
            "effective_location": "Bangalore",
            "is_request_clear": True,
        }
    )

    updates = node(state)

    assert updates["run_status"] == "failed"
    assert updates["is_fatal_error"] is True
    assert len(updates["errors"]) == 1


def test_make_search_planner_node_blocks_llm_fabrication_when_request_unresolved() -> None:
    fabricated_plan = SearchPlan(
        primary_query="backend software developer",
        country_code="us",
        location_filter="Austin, TX",
    )
    node = make_search_planner_node(
        structured_llm=_FakeStructuredLLM(
            {"raw": "fabricated", "parsed": fabricated_plan, "parsing_error": None}
        )
    )
    state = create_initial_state(
        {
            "role": "Engineer",
            "location": "Texas",
            "effective_role": "Engineer",
            "effective_location": "Texas",
            "is_request_clear": False,
            "clarification_assumptions": ["No specialization provided."],
        }
    )

    updates = node(state)

    assert updates["run_status"] == "failed"
    assert updates["is_fatal_error"] is True
    assert "fabricating" in updates["errors"][0]


# ---------------------------------------------------------------------------
# 5. End-to-End Graph & MemorySaver Integration Tests
# ---------------------------------------------------------------------------


def test_graph_runs_clear_request_through_search_planner_and_persists_plan() -> None:
    graph = compile_graph(checkpointer=MemorySaver())
    initial = create_initial_state(
        {
            "raw_request": {
                "role": "Data Analyst",
                "location": "Bangalore",
                "seniority": "Mid-level",
                "currency": "INR",
            },
            "is_sufficient_postings": True,
        }
    )

    result = invoke_with_thread(graph, initial, thread_id="task36-clear-thread")
    saved = get_thread_state(graph, thread_id="task36-clear-thread")

    assert result["run_status"] == "completed"
    assert result["is_fatal_error"] is False
    plan = result["search_plan"]
    assert isinstance(plan, SearchPlan)
    assert plan.primary_query == "data analyst"
    assert plan.country_code == "in"
    assert plan.location_filter == "Bangalore"
    assert plan.target_posting_count == 50
    assert saved.values["search_plan"] == plan


def test_graph_terminates_cleanly_when_search_planner_rejects_unsupported_country() -> None:
    graph = compile_graph(checkpointer=MemorySaver())
    initial = create_initial_state(
        {
            "raw_request": {
                "role": "Data Analyst",
                "location": "Tokyo, Japan",
            }
        }
    )

    result = invoke_with_thread(graph, initial, thread_id="task36-unsupported-country")

    assert result["current_stage"] == "search_planner"
    assert result["run_status"] == "failed"
    assert result["is_fatal_error"] is True
    assert result["search_plan"] is None
    assert "Japan" in result["errors"][0]
    assert result["completed_at"] is not None
