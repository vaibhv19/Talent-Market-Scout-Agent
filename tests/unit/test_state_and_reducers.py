"""Offline unit tests for Task 27 typed AgentState, reducers, and initial state."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Any, get_args, get_origin, get_type_hints

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph.message import add_messages
from pydantic import BaseModel, TypeAdapter
import pytest

from talent_scout.schemas import (
    AgentState,
    BroadeningHistoryEntry,
    CompensationStatsSnapshot,
    DemandStatsSnapshot,
    NormalizedSkillCount,
    PostingRecordSnapshot,
    RunNoteEvent,
    SearchPlanSnapshot,
    SearchQueryLogEntry,
    TalentMarketBriefSnapshot,
    accumulate_non_negative_int,
    create_initial_state,
    merge_broadening_history,
    merge_events_by_id,
    merge_query_logs,
    merge_redacted_strings,
    merge_retrieval_batches,
    merge_skills_by_posting_id,
    merge_unique_strings,
)

EXPECTED_STATE_FIELDS: frozenset[str] = frozenset(
    {
        # 1. Request and intake information (10)
        "raw_request",
        "role",
        "location",
        "seniority",
        "work_mode",
        "currency",
        "additional_requirements",
        "effective_role",
        "effective_location",
        "applied_preferences",
        # 2. Clarity assessment and clarification (6)
        "is_request_clear",
        "clarity_rationale",
        "clarification_questions",
        "clarification_answers",
        "clarification_round_count",
        "clarification_assumptions",
        # 3. Search plan and user approval (4)
        "search_plan",
        "plan_approval_enabled",
        "plan_approved",
        "plan_modifications",
        # 4. Adzuna retrieval and pagination/batching (7)
        "search_queries_executed",
        "api_total_count",
        "api_requests_made",
        "pages_fetched",
        "batch_mode_required",
        "skill_batches_total",
        "skill_batches_completed",
        # 5. Posting storage, deduplication and filtering (7)
        "raw_retrieval_batches",
        "raw_postings",
        "deduped_postings",
        "filtered_postings",
        "duplicates_removed_count",
        "irrelevant_removed_count",
        "is_sufficient_postings",
        # 6. Retry and broadening tracking (3)
        "retry_count",
        "broadening_history",
        "insufficiency_reason",
        # 7. Skill extraction and normalization (5)
        "extracted_posting_skills",
        "normalized_skill_counts",
        "normalized_soft_skill_counts",
        "skill_variant_merges",
        "skill_extraction_warnings",
        # 8. Market analytics and salary statistics (5)
        "demand_stats",
        "compensation_stats",
        "truncated_description_count",
        "truncated_description_pct",
        "analysis_mode",
        # 9. Confidence and hiring outlook (4)
        "overall_confidence",
        "confidence_factors",
        "hiring_outlook",
        "hiring_outlook_justification",
        # 10. Generated talent market brief (3)
        "market_brief",
        "brief_json",
        "brief_markdown",
        # 11. Run notes, warnings, and errors (6)
        "run_notes",
        "data_limitations",
        "warnings",
        "errors",
        "is_fatal_error",
        "degraded_mode",
        # 12. Execution metadata and status (5)
        "run_status",
        "current_stage",
        "messages",
        "started_at",
        "completed_at",
    }
)


class _DummyPostingExtractionModel(BaseModel):
    posting_id: str
    raw_skills: list[str]
    extraction_status: str = "ok"
    extraction_warning: str | None = None


def _contains_typing_any(tp: object) -> bool:
    if tp is Any:
        return True
    return any(_contains_typing_any(arg) for arg in get_args(tp))


# ---------------------------------------------------------------------------
# 1. AgentState Field Definitions and Typing
# ---------------------------------------------------------------------------


def test_agent_state_exact_field_inventory_and_no_secrets() -> None:
    hints = get_type_hints(AgentState, include_extras=True)
    assert set(hints.keys()) == EXPECTED_STATE_FIELDS
    assert len(hints) == 65

    forbidden_secret_or_config_keys = {
        "adzuna_app_id",
        "adzuna_app_key",
        "gemini_api_key",
        "thread_id",
    }
    assert forbidden_secret_or_config_keys.isdisjoint(hints.keys())

    # Verify zero unnecessary typing.Any annotations across AgentState fields.
    # (`messages` uses LangChain's AnyMessage union, which carries Annotated Pydantic tags.)
    for field_name, annotation in hints.items():
        if field_name == "messages":
            continue
        assert not _contains_typing_any(annotation), f"Unexpected Any in field {field_name}"


def test_agent_state_reducer_annotations_match_schema() -> None:
    hints = get_type_hints(AgentState, include_extras=True)

    expected_reducers: dict[str, object] = {
        "clarification_assumptions": merge_unique_strings,
        "plan_modifications": merge_unique_strings,
        "search_queries_executed": merge_query_logs,
        "api_requests_made": accumulate_non_negative_int,
        "pages_fetched": accumulate_non_negative_int,
        "skill_batches_completed": accumulate_non_negative_int,
        "raw_retrieval_batches": merge_retrieval_batches,
        "broadening_history": merge_broadening_history,
        "extracted_posting_skills": merge_skills_by_posting_id,
        "run_notes": merge_events_by_id,
        "data_limitations": merge_redacted_strings,
        "warnings": merge_redacted_strings,
        "errors": merge_redacted_strings,
        "skill_extraction_warnings": merge_redacted_strings,
        "messages": add_messages,
    }

    for field_name, expected_reducer in expected_reducers.items():
        hint = hints[field_name]
        assert get_origin(hint) is Annotated, f"{field_name} must use Annotated"
        metadata = get_args(hint)[1:]
        assert expected_reducer in metadata

    # Verify overwrite fields are NOT annotated with accumulating reducers.
    overwrite_fields = EXPECTED_STATE_FIELDS - set(expected_reducers.keys())
    for field_name in overwrite_fields:
        assert get_origin(hints[field_name]) is not Annotated, (
            f"{field_name} should use last-write-wins overwrite semantics"
        )


# ---------------------------------------------------------------------------
# 2. Initial State Factory & Isolation
# ---------------------------------------------------------------------------


def test_create_initial_state_defaults_and_isolated_mutables() -> None:
    state_a = create_initial_state()
    state_b = create_initial_state()

    assert set(state_a.keys()) == EXPECTED_STATE_FIELDS
    assert state_a["role"] == ""
    assert state_a["location"] == ""
    assert state_a["effective_role"] == ""
    assert state_a["effective_location"] == ""
    assert state_a["is_request_clear"] is False
    assert state_a["clarification_round_count"] == 0
    assert state_a["plan_approval_enabled"] is False
    assert state_a["plan_approved"] is None
    assert state_a["api_total_count"] is None
    assert state_a["api_requests_made"] == 0
    assert state_a["pages_fetched"] == 0
    assert state_a["retry_count"] == 0
    assert state_a["truncated_description_count"] == 0
    assert state_a["truncated_description_pct"] == 0.0
    assert state_a["is_fatal_error"] is False
    assert state_a["degraded_mode"] is False
    assert state_a["run_status"] == "initialized"
    assert state_a["current_stage"] == "intake"
    assert state_a["normalized_skill_counts"] == []
    assert state_a["normalized_soft_skill_counts"] == []

    # Verify no shared mutable defaults across separate calls or separate skill buckets.
    assert state_a["normalized_skill_counts"] is not state_a["normalized_soft_skill_counts"]
    assert state_a["warnings"] is not state_b["warnings"]
    assert state_a["raw_retrieval_batches"] is not state_b["raw_retrieval_batches"]
    assert state_a["raw_request"] is not state_b["raw_request"]

    state_a["warnings"].append("isolated warning")
    state_a["raw_retrieval_batches"]["r0_q0_p1"] = [{"posting_id": "1"}]
    assert state_b["warnings"] == []
    assert state_b["raw_retrieval_batches"] == {}


def test_create_initial_state_overrides_and_validation() -> None:
    custom_list = ["initial assumption"]
    state = create_initial_state(
        {
            "role": "Data Analyst",
            "location": "Bangalore",
            "clarification_assumptions": custom_list,
        }
    )
    assert state["role"] == "Data Analyst"
    assert state["location"] == "Bangalore"
    assert state["clarification_assumptions"] == ["initial assumption"]
    assert state["clarification_assumptions"] is not custom_list

    with pytest.raises(ValueError, match="Unknown AgentState override"):
        create_initial_state({"unknown_field": 123})

    with pytest.raises(TypeError, match="mapping"):
        create_initial_state(["not", "a", "mapping"])  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# 3. Reducers: Replay Safety, Partial Updates, Conflicts, Invalid Inputs
# ---------------------------------------------------------------------------


def test_merge_retrieval_batches_preserves_overlaps_and_replays_idempotently() -> None:
    p1 = {"posting_id": "101", "title": "Data Analyst"}
    p2 = {"posting_id": "102", "title": "BI Analyst"}
    p1_overlap = {"posting_id": "101", "title": "Data Analyst"}

    state1 = merge_retrieval_batches({}, {"r0_q0_p1": [p1, p2]})
    # Separate broadened retrieval preserves overlap so post_filter accounts for duplicates.
    state2 = merge_retrieval_batches(state1, {"r1_q0_p1": [p1_overlap]})
    assert list(state2.keys()) == ["r0_q0_p1", "r1_q0_p1"]
    assert len(state2["r0_q0_p1"]) == 2
    assert len(state2["r1_q0_p1"]) == 1

    # Replaying an identical retrieval_key does not duplicate records.
    replayed = merge_retrieval_batches(state2, {"r0_q0_p1": [p1, p2]})
    assert replayed == state2

    # Partial/empty update preserves existing batches without mutating originals.
    unchanged = merge_retrieval_batches(state2, None)
    assert unchanged == state2
    assert unchanged is not state2

    with pytest.raises(ValueError, match="retrieval_key"):
        merge_retrieval_batches(state2, {"   ": [p1]})
    with pytest.raises(TypeError):
        merge_retrieval_batches(state2, {"r0_q0_p1": "not-a-list"})  # type: ignore[dict-item]
    with pytest.raises(TypeError):
        merge_retrieval_batches(state2, ["invalid"])  # type: ignore[arg-type]


def test_merge_skills_by_posting_id_idempotent_merge_and_pydantic_support() -> None:
    initial = [
        {
            "posting_id": "p-1",
            "raw_skills": ["Python", "SQL"],
            "extraction_status": "ok",
            "extraction_warning": None,
        }
    ]
    # Identical checkpoint replay does not duplicate record or skills.
    replayed = merge_skills_by_posting_id(initial, initial)
    assert len(replayed) == 1
    assert replayed[0]["raw_skills"] == ["Python", "SQL"]

    # Equal-status additive batch merges unique skills cleanly without duplication.
    merged = merge_skills_by_posting_id(
        replayed,
        [
            {
                "posting_id": "p-1",
                "raw_skills": ["SQL", "Power BI"],
                "extraction_status": "ok",
                "extraction_warning": None,
            },
            {
                "posting_id": "p-2",
                "raw_skills": ["Communication", "Tableau"],
                "extraction_status": "ok",
            },
        ],
    )
    assert len(merged) == 2
    assert merged[0]["posting_id"] == "p-1"
    assert merged[0]["raw_skills"] == ["Python", "SQL", "Power BI"]
    assert merged[0]["extraction_status"] == "ok"
    assert merged[0]["extraction_warning"] is None
    assert merged[1]["posting_id"] == "p-2"

    # Supports Pydantic BaseModel inputs (forward compatibility for Phase 5).
    model_a = _DummyPostingExtractionModel(posting_id="p-3", raw_skills=["Excel"])
    model_b = _DummyPostingExtractionModel(posting_id="p-3", raw_skills=["Excel", "SQL"])
    merged_models = merge_skills_by_posting_id([model_a], [model_b])
    assert len(merged_models) == 1
    assert isinstance(merged_models[0], _DummyPostingExtractionModel)
    assert merged_models[0].raw_skills == ["Excel", "SQL"]

    # Partial / None update preserves existing items.
    assert merge_skills_by_posting_id(merged, None) == merged

    with pytest.raises(ValueError, match="posting_id"):
        merge_skills_by_posting_id([], [{"posting_id": "", "raw_skills": ["Python"]}])
    with pytest.raises(ValueError, match="extraction_status"):
        merge_skills_by_posting_id(
            [], [{"posting_id": "p-9", "raw_skills": [], "extraction_status": "bad"}]  # type: ignore[typeddict-item]
        )
    with pytest.raises(TypeError):
        merge_skills_by_posting_id([], [{"posting_id": "p-9", "raw_skills": [123]}])  # type: ignore[list-item]


def test_merge_skills_status_conflict_matrix_and_replay_idempotence() -> None:
    failed_rec = {
        "posting_id": "p-1",
        "raw_skills": ["StaleParseArtifact"],
        "extraction_status": "failed",
        "extraction_warning": "LLM JSON parse failed",
    }
    empty_rec = {
        "posting_id": "p-1",
        "raw_skills": [],
        "extraction_status": "empty_description",
        "extraction_warning": "Posting description empty",
    }
    partial_rec = {
        "posting_id": "p-1",
        "raw_skills": ["Python", "StalePartialGuess"],
        "extraction_status": "partial",
        "extraction_warning": "Truncated snippet",
    }
    ok_rec = {
        "posting_id": "p-1",
        "raw_skills": ["Python", "SQL"],
        "extraction_status": "ok",
        "extraction_warning": None,
    }

    # Progressive upgrades supersede lower-status skills and warnings cleanly.
    step1 = merge_skills_by_posting_id([failed_rec], [empty_rec])
    assert step1 == [
        {
            "posting_id": "p-1",
            "raw_skills": [],
            "extraction_status": "empty_description",
            "extraction_warning": "Posting description empty",
        }
    ]
    step2 = merge_skills_by_posting_id(step1, [partial_rec])
    assert step2 == [
        {
            "posting_id": "p-1",
            "raw_skills": ["Python", "StalePartialGuess"],
            "extraction_status": "partial",
            "extraction_warning": "Truncated snippet",
        }
    ]
    step3 = merge_skills_by_posting_id(step2, [ok_rec])
    assert step3 == [
        {
            "posting_id": "p-1",
            "raw_skills": ["Python", "SQL"],
            "extraction_status": "ok",
            "extraction_warning": None,
        }
    ]

    # Conflict resolution is deterministic regardless of arrival order (ok always wins).
    for lower_rec in (failed_rec, empty_rec, partial_rec):
        assert merge_skills_by_posting_id([lower_rec], [ok_rec]) == step3
        assert merge_skills_by_posting_id([ok_rec], [lower_rec]) == step3

    # Replay idempotence holds for every extraction status.
    for rec in (failed_rec, empty_rec, partial_rec, ok_rec):
        once = merge_skills_by_posting_id([], [rec])
        twice = merge_skills_by_posting_id(once, [rec])
        assert twice == once


def test_merge_events_by_id_preserves_distinct_events_redacts_and_replays() -> None:
    ev1: RunNoteEvent = {
        "event_id": "broaden_1",
        "stage": "search_broadener",
        "message": "Expanded search query.",
        "timestamp": "2026-12-13T00:00:00Z",
        "level": "info",
    }
    ev2: RunNoteEvent = {
        "event_id": "broaden_2",
        "stage": "search_broadener",
        "message": "Expanded search query.",
        "timestamp": "2026-12-13T00:01:00Z",
        "level": "info",
    }

    # Identical text with distinct event_ids must BOTH survive.
    merged = merge_events_by_id([ev1], [ev2])
    assert [e["event_id"] for e in merged] == ["broaden_1", "broaden_2"]

    # Replay of same event_id preserves original entry without duplication.
    replay_ev1: RunNoteEvent = {
        "event_id": "broaden_1",
        "stage": "search_broadener",
        "message": "Expanded search query.",
        "timestamp": "2026-12-13T09:99:99Z",
    }
    replayed = merge_events_by_id(merged, [replay_ev1])
    assert len(replayed) == 2
    assert replayed[0]["timestamp"] == "2026-12-13T00:00:00Z"

    # Secrets inside event messages are automatically redacted.
    secret_ev: RunNoteEvent = {
        "event_id": "fetch_err_1",
        "stage": "job_fetcher",
        "message": "Request failed for api_key=super-secret-xyz",
        "level": "error",
    }
    redacted = merge_events_by_id([], [secret_ev])
    assert "super-secret-xyz" not in redacted[0]["message"]
    assert "[REDACTED]" in redacted[0]["message"]

    with pytest.raises(ValueError, match="event_id"):
        merge_events_by_id([], [{"event_id": "", "stage": "intake", "message": "ok"}])
    with pytest.raises(ValueError, match="level"):
        merge_events_by_id(
            [],
            [{"event_id": "e1", "stage": "intake", "message": "ok", "level": "fatal"}],  # type: ignore[typeddict-item]
        )


def test_merge_query_logs_and_broadening_history_idempotence() -> None:
    q1: SearchQueryLogEntry = {
        "retrieval_key": "r0_q0_p1",
        "query": "data analyst",
        "country_code": "in",
        "location_filter": "Bangalore",
        "page": 1,
        "retry_count": 0,
        "outcome": "ok",
    }
    q2: SearchQueryLogEntry = {
        "retrieval_key": "r1_q0_p1",
        "query": "analyst",
        "country_code": "in",
        "location_filter": "Bangalore",
        "page": 1,
        "retry_count": 1,
        "outcome": "ok",
    }

    logs = merge_query_logs([q1], [q1, q2])
    assert len(logs) == 2
    assert [entry["retrieval_key"] for entry in logs] == ["r0_q0_p1", "r1_q0_p1"]

    # Without retrieval_key, identical dict replay still deduplicates cleanly.
    q_nokey: SearchQueryLogEntry = {"query": "data analyst", "page": 1, "outcome": "ok"}
    assert len(merge_query_logs([q_nokey], [q_nokey])) == 1

    b1: BroadeningHistoryEntry = {
        "attempt": 1,
        "strategy": "relax_recency",
        "previous_query": "data analyst",
        "new_query": "data analyst",
        "reason": "insufficient_postings",
    }
    history = merge_broadening_history([b1], [b1])
    assert len(history) == 1

    with pytest.raises(ValueError, match="empty"):
        merge_broadening_history([], [{}])
    with pytest.raises(TypeError):
        merge_query_logs([], ["bad"])  # type: ignore[list-item]


def test_merge_unique_and_redacted_strings() -> None:
    assumptions = merge_unique_strings(["Assumed full-time"], ["Assumed full-time", "Assumed INR"])
    assert assumptions == ["Assumed full-time", "Assumed INR"]
    assert merge_unique_strings(assumptions, []) == assumptions

    warnings = merge_redacted_strings(
        ["Snippet truncated"],
        ["Snippet truncated", "Failed with app_key=secret-token-999"],
    )
    assert len(warnings) == 2
    assert "secret-token-999" not in warnings[1]
    assert "[REDACTED]" in warnings[1]

    with pytest.raises(ValueError, match="empty"):
        merge_unique_strings([], ["   "])
    with pytest.raises(TypeError):
        merge_redacted_strings([], [42])  # type: ignore[list-item]


def test_accumulate_non_negative_int_and_messages_reducer() -> None:
    count = accumulate_non_negative_int(0, 1)
    count = accumulate_non_negative_int(count, 2)
    assert count == 3
    assert accumulate_non_negative_int(count, 0) == 3
    assert accumulate_non_negative_int(count, None) == 3

    # Delta contract: calling directly with a repeated non-zero delta sums rather than deduping.
    assert accumulate_non_negative_int(1, 1) == 2

    with pytest.raises(ValueError, match="negative"):
        accumulate_non_negative_int(2, -1)
    with pytest.raises(TypeError):
        accumulate_non_negative_int(1, True)  # type: ignore[arg-type]

    # LangGraph add_messages deduplicates identical message IDs on replay.
    msg1 = HumanMessage(content="Data Analyst in Bangalore", id="msg-1")
    msg2 = AIMessage(content="Planning search", id="msg-2")
    combined = add_messages([msg1], [msg1, msg2])
    assert [m.id for m in combined] == ["msg-1", "msg-2"]


# ---------------------------------------------------------------------------
# 4. Technical vs. Soft-Skill Separation (Decision D-03 Option A)
# ---------------------------------------------------------------------------


def test_technical_and_soft_skill_buckets_remain_separate() -> None:
    state = create_initial_state()
    tech_entries: list[NormalizedSkillCount] = [
        {
            "skill_name": "SQL",
            "merged_variants": ["sql", "SQL"],
            "posting_count": 38,
            "posting_share_pct": 90.5,
        },
        {
            "skill_name": "Python",
            "merged_variants": ["Python 3", "python"],
            "posting_count": 30,
            "posting_share_pct": 71.4,
        },
    ]
    soft_entries: list[NormalizedSkillCount] = [
        {
            "skill_name": "Communication",
            "merged_variants": ["communication skills", "stakeholder comms"],
            "posting_count": 12,
            "posting_share_pct": 28.6,
        },
        {
            "skill_name": "Problem Solving",
            "merged_variants": ["problem solving"],
            "posting_count": 9,
            "posting_share_pct": 21.4,
        },
    ]

    state["normalized_skill_counts"] = tech_entries
    assert state["normalized_soft_skill_counts"] == []

    state["normalized_soft_skill_counts"] = soft_entries
    tech_names = {entry["skill_name"] for entry in state["normalized_skill_counts"]}
    soft_names = {entry["skill_name"] for entry in state["normalized_soft_skill_counts"]}
    assert tech_names == {"SQL", "Python"}
    assert soft_names == {"Communication", "Problem Solving"}
    assert tech_names.isdisjoint(soft_names)


# ---------------------------------------------------------------------------
# 5. Degraded-Zero State Behaviour
# ---------------------------------------------------------------------------


def test_degraded_zero_state_preserves_empty_stats_and_skills() -> None:
    state = create_initial_state(
        {
            "role": "Rust Developer",
            "location": "Indore",
            "effective_role": "Rust Developer",
            "effective_location": "Indore",
            "api_total_count": 0,
            "retry_count": 2,
            "analysis_mode": "degraded_zero",
            "degraded_mode": True,
            "overall_confidence": "LOW",
            "run_status": "degraded_completed",
            "data_limitations": ["0 relevant postings retained after 2 broadening retries."],
        }
    )

    assert state["analysis_mode"] == "degraded_zero"
    assert state["degraded_mode"] is True
    assert state["overall_confidence"] == "LOW"
    assert state["run_status"] == "degraded_completed"
    assert state["extracted_posting_skills"] == []
    assert state["normalized_skill_counts"] == []
    assert state["normalized_soft_skill_counts"] == []
    assert state["skill_batches_total"] == 0
    assert state["skill_batches_completed"] == 0
    assert state["demand_stats"] is None
    assert state["compensation_stats"] is None


# ---------------------------------------------------------------------------
# 6. Forward-Compatible Snapshot & TypeAdapter Validation
# ---------------------------------------------------------------------------


def test_forward_compatible_snapshot_contracts_and_pydantic_validation() -> None:
    now = datetime(2026, 12, 13, 0, 0, tzinfo=timezone.utc)
    adapter = TypeAdapter(AgentState)

    search_plan: SearchPlanSnapshot = {
        "primary_query": "data analyst",
        "title_variants": ["Data Analyst"],
        "country_code": "in",
        "location_filter": "Bangalore",
        "target_posting_count": 50,
        "results_per_page": 50,
        "broadening_attempt": 0,
    }
    posting: PostingRecordSnapshot = {
        "posting_id": "101",
        "source": "adzuna",
        "title": "Data Analyst",
        "description_truncated": True,
        "salary_period": "annual",
        "salary_is_predicted": False,
        "created_at": now,
    }
    demand: DemandStatsSnapshot = {
        "raw_retrieved_count": 10,
        "duplicates_removed_count": 1,
        "irrelevant_removed_count": 0,
        "analysed_postings_count": 9,
        "oldest_posting_at": now,
        "newest_posting_at": "2026-12-13T00:00:00Z",
        "top_employers": [],
        "missing_company_count": 0,
    }
    comp: CompensationStatsSnapshot = {
        "reporting_currency": "INR",
        "salary_period": "annual",
        "total_postings_analysed": 9,
        "salary_available_count": 5,
        "disclosed_salary_count": 5,
        "predicted_salary_count": 0,
        "unknown_classification_salary_count": 0,
        "unknown_period_excluded_count": 0,
        "disclosure_pct": 55.6,
        "predicted_share_pct": 0.0,
        "median_salary": 1200000.0,
        "salary_basis_note": "Disclosed annual INR salaries only.",
    }
    brief: TalentMarketBriefSnapshot = {
        "role": "Data Analyst",
        "location": "Bangalore",
        "generated_at": now,
        "analysis_mode": "normal",
        "overall_confidence": "LOW",
        "summary": "Market summary.",
        "demand_and_volume": demand,
        "compensation": comp,
        "skills": [],
        "soft_skills": [],
        "insights": [],
        "recommendations": {},
        "hiring_outlook": "COMPETITIVE",
        "hiring_outlook_justification": "Multiple employers competing.",
        "run_notes": {},
    }

    snapshot_state = create_initial_state(
        {
            "search_plan": search_plan,
            "raw_retrieval_batches": {"r0_q0_p1": [posting]},
            "demand_stats": demand,
            "compensation_stats": comp,
            "market_brief": brief,
        }
    )
    validated = adapter.validate_python(snapshot_state)
    assert validated["search_plan"]["primary_query"] == "data analyst"  # type: ignore[index]
    assert validated["market_brief"]["generated_at"] == now  # type: ignore[index]
