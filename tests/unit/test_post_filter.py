"""Offline unit and integration tests for Task 41 deduplication and filtering."""

from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver
from pydantic import SecretStr

from talent_scout.config.settings import Settings
from talent_scout.graph import compile_graph, invoke_with_thread
from talent_scout.nodes import post_filter_node
from talent_scout.schemas import PostingRecord, SearchPlan, create_initial_state
from talent_scout.services import (
    EssentialConstraints,
    deduplicate_postings,
    extract_essential_constraints,
    filter_postings,
    flatten_retrieval_batches,
)
from talent_scout.tools import (
    ADZUNA_SEARCH_TOOL_NAME,
    AdzunaClient,
    create_adzuna_search_tool,
    parse_adzuna_search_response,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
CACHE_ADZUNA_DIR = REPO_ROOT / ".cache" / "adzuna"


def _load_fixture_postings(filename: str, *, country_code: str, query: str, location: str) -> list[PostingRecord]:
    payload = json.loads((CACHE_ADZUNA_DIR / filename).read_text(encoding="utf-8"))
    plan = SearchPlan(
        primary_query=query,
        title_variants=[query.title()],
        country_code=country_code,
        location_filter=location,
    )
    return parse_adzuna_search_response(payload, plan=plan, retrieval_key="r0_q0_p1").postings


def test_bangalore_fixture_removes_exactly_six_duplicates_to_forty_four_unique() -> None:
    postings = _load_fixture_postings(
        "in_data_analyst_bangalore.json",
        country_code="in",
        query="data analyst",
        location="Bangalore",
    )
    assert len(postings) == 50

    dedup = deduplicate_postings(postings)
    assert len(dedup.raw_postings) == 50
    assert len(dedup.deduped_postings) == 44
    assert dedup.duplicates_removed_count == 6
    assert dedup.identity_duplicates_count == 6
    assert len(dedup.duplicate_reasons) == 6

    filtered = filter_postings(
        dedup.deduped_postings,
        effective_role="Data Analyst",
        effective_location="Bangalore",
    )
    assert len(filtered.filtered_postings) == 44
    assert filtered.irrelevant_removed_count == 0


def test_austin_fixture_preserves_metro_postings_when_location_unlocked() -> None:
    postings = _load_fixture_postings(
        "us_software_engineer_austin.json",
        country_code="us",
        query="software engineer",
        location="Austin",
    )
    dedup = deduplicate_postings(postings)
    filtered = filter_postings(
        dedup.deduped_postings,
        effective_role="Software Engineer",
        effective_location="Austin",
    )
    assert len(dedup.deduped_postings) >= 40
    assert len(filtered.filtered_postings) == len(dedup.deduped_postings)


def test_dedup_does_not_collapse_distinct_ids_missing_company_and_orders_batches() -> None:
    batches = {
        "r1_q0_p1": [
            PostingRecord(posting_id="202", title="Data Analyst", company=None, location_display="Bangalore"),
            PostingRecord(posting_id="101", title="Data Analyst", company="Acme", location_display="Bangalore"),
        ],
        "r0_q0_p1": [
            PostingRecord(posting_id="101", title="Data Analyst", company="Acme", location_display="Bangalore"),
            PostingRecord(posting_id="201", title="Data Analyst", company=None, location_display="Bangalore"),
        ],
    }

    flattened = flatten_retrieval_batches(batches)
    assert [p.posting_id for p in flattened] == ["101", "201", "202", "101"]

    dedup = deduplicate_postings(flattened)
    assert [p.posting_id for p in dedup.deduped_postings] == ["101", "201", "202"]
    assert dedup.duplicates_removed_count == 1
    assert dedup.id_duplicates_count == 1


def test_essential_constraints_filtering_is_strict_and_explainable() -> None:
    constraints = extract_essential_constraints(
        role="Rust Developer",
        additional_requirements="Strictly Indore only, must require Rust, remote-only required.",
        work_mode="remote",
    )
    assert constraints == EssentialConstraints(
        lock_location=True,
        lock_exact_tech_or_role=True,
        lock_work_mode=True,
        required_keywords=("rust",),
        required_work_mode="remote",
    )

    candidates = [
        PostingRecord(
            posting_id="keep-1",
            title="Rust Developer",
            location_display="Indore, Madhya Pradesh",
            work_mode="remote",
            description="Production Rust systems.",
        ),
        PostingRecord(
            posting_id="drop-role",
            title="Sales Director",
            location_display="Indore, Madhya Pradesh",
            work_mode="remote",
            description="Enterprise SaaS sales.",
        ),
        PostingRecord(
            posting_id="drop-loc",
            title="Rust Developer",
            location_display="Bhopal, Madhya Pradesh",
            work_mode="remote",
            description="Remote Rust systems.",
        ),
        PostingRecord(
            posting_id="drop-wm",
            title="Rust Developer",
            location_display="Indore, Madhya Pradesh",
            work_mode="on-site",
            description="On-site Rust systems.",
        ),
    ]

    result = filter_postings(
        candidates,
        effective_role="Rust Developer",
        effective_location="Indore",
        work_mode="remote",
        additional_requirements="Strictly Indore only, must require Rust, remote-only required.",
    )
    assert [p.posting_id for p in result.filtered_postings] == ["keep-1"]
    assert result.irrelevant_removed_count == 3
    assert result.reason_counts == {
        "missing_essential_keyword": 1,
        "locked_location_mismatch": 1,
        "work_mode_mismatch": 1,
    }
    assert len(result.removed_records) == 3

    # Whole-word tech check ensures 'Java' does not falsely accept 'JavaScript'.
    java_only = filter_postings(
        [
            PostingRecord(
                posting_id="js-1",
                title="JavaScript Developer",
                location_display="Bangalore",
                description="Frontend JavaScript & React role.",
            ),
            PostingRecord(
                posting_id="java-1",
                title="Java Developer",
                location_display="Bangalore",
                description="Backend Java 21 microservices.",
            ),
        ],
        effective_role="Java Developer",
        effective_location="Bangalore",
        additional_requirements="Must require Java strictly.",
    )
    assert [p.posting_id for p in java_only.filtered_postings] == ["java-1"]


def test_post_filter_node_computes_exact_funnel_and_preserves_evidence() -> None:
    batches = {
        "r0_q0_p1": [
            PostingRecord(posting_id="1", title="Data Analyst", company="CoA", location_display="Bangalore"),
            PostingRecord(posting_id="2", title="BI Data Analyst", company="CoB", location_display="Bangalore"),
        ],
        "r1_q0_p1": [
            PostingRecord(posting_id="1", title="Data Analyst", company="CoA", location_display="Bangalore"),
            PostingRecord(posting_id="3", title="Office Receptionist", company="CoC", location_display="Bangalore"),
            PostingRecord(posting_id="4", title="Senior Data Analyst", company="CoD", location_display="Bangalore"),
        ],
    }
    state = create_initial_state(
        {
            "role": "Data Analyst",
            "location": "Bangalore",
            "effective_role": "Data Analyst",
            "effective_location": "Bangalore",
            "raw_retrieval_batches": batches,
            "api_requests_made": 2,
            "retry_count": 1,
        }
    )
    snapshot = deepcopy(state)

    updates = post_filter_node(state)

    assert state == snapshot
    assert len(updates["raw_postings"]) == 5
    assert len(updates["deduped_postings"]) == 4
    assert len(updates["filtered_postings"]) == 3
    assert updates["duplicates_removed_count"] == 1
    assert updates["irrelevant_removed_count"] == 1
    assert updates["is_sufficient_postings"] is False
    assert updates["run_notes"][0]["event_id"] == "post_filter_r1"
    assert "duplicates_removed=1" in updates["run_notes"][0]["message"]
    assert "irrelevant_removed=1" in updates["run_notes"][0]["message"]


def test_graph_integration_fetch_to_post_filter_with_bangalore_fixture() -> None:
    payload = json.loads(
        (CACHE_ADZUNA_DIR / "in_data_analyst_bangalore.json").read_text(encoding="utf-8")
    )

    class _FakeResp:
        status_code = 200
        reason = "OK"
        text = ""

        def json(self) -> Any:
            return payload

    class _FakeModel:
        def invoke(self, _messages: Any) -> AIMessage:
            return AIMessage(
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
                        "id": "call_blore",
                        "type": "tool_call",
                    }
                ],
            )

    settings = Settings(
        adzuna_app_id=SecretStr("pf_app_id"),
        adzuna_app_key=SecretStr("pf_app_key"),
        gemini_api_key=SecretStr("pf_gemini_key"),
    )
    tool = create_adzuna_search_tool(
        client=AdzunaClient(settings=settings, http_get=lambda *_a, **_kw: _FakeResp())
    )
    graph = compile_graph(
        checkpointer=MemorySaver(),
        bound_model=_FakeModel(),
        adzuna_tool=tool,
    )

    final_state = invoke_with_thread(
        graph,
        create_initial_state({"role": "Data Analyst", "location": "Bangalore", "currency": "INR"}),
        thread_id="task41-bangalore-e2e",
    )

    assert final_state["api_requests_made"] == 1
    assert final_state["pages_fetched"] == 1
    assert len(final_state["raw_postings"]) == 50
    assert final_state["duplicates_removed_count"] == 6
    assert final_state["irrelevant_removed_count"] == 0
    assert len(final_state["filtered_postings"]) == 44
    assert final_state["is_sufficient_postings"] is True
    assert final_state["analysis_mode"] == "normal"
    assert final_state["run_status"] == "completed"


def test_task64_dedup_unpatterned_keys_combined_counts_and_blank_id_identity() -> None:
    # Unpatterned retrieval keys sort deterministically after r<n>_q<n>_p<n> keys.
    batches = {
        "custom_z": [{"posting_id": "cz", "title": "Data Analyst"}],
        "custom_a": [{"posting_id": "ca", "title": "Data Analyst"}],
        "r0_q0_p1": [{"posting_id": "r0", "title": "Data Analyst"}],
    }
    flattened = flatten_retrieval_batches(batches)
    assert [p["posting_id"] for p in flattened] == ["r0", "ca", "cz"]

    # Combined ID + identity duplicates + blank posting_id whitespace/case normalization
    records = [
        {"posting_id": "p-1", "title": "Data Analyst", "company": "Acme Corp", "location_display": "Bengaluru"},
        {"posting_id": "p-1", "title": "Data Analyst", "company": "Acme Corp", "location_display": "Bengaluru"},
        {"posting_id": "", "title": "  data   analyst ", "company": "ACME CORP", "location_display": "bengaluru"},
        {"posting_id": "", "title": "Data Analyst", "company": None, "location_display": "Bengaluru"},
        {"posting_id": "", "title": "Data Analyst", "company": None, "location_display": "Bengaluru"},
    ]
    dedup = deduplicate_postings(records)
    assert dedup.id_duplicates_count == 1
    assert dedup.identity_duplicates_count == 1
    assert dedup.duplicates_removed_count == dedup.id_duplicates_count + dedup.identity_duplicates_count == 2
    assert len(dedup.deduped_postings) == 3

