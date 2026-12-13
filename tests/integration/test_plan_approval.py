"""Offline unit & integration tests for FR-25 search-plan approval HITL (Task 68)."""

from __future__ import annotations

from typing import Any

import pytest

from talent_scout.graph import (
    build_thread_config,
    compile_graph,
    get_thread_state,
    invoke_with_thread,
    resume_clarification,
    resume_search_approval,
)
from talent_scout.nodes.search_approval import (
    build_search_approval_interrupt_payload,
    normalize_plan_approval_resume_payload,
    search_approval_node,
)
from talent_scout.schemas.search import SearchPlan
from talent_scout.schemas.state import create_initial_state
from talent_scout.services.filtering import EssentialConstraints
from talent_scout.services.runner import TalentMarketScoutRunner
from talent_scout.tools.adzuna_client import AdzunaClient
from tests.integration.test_hitl_mocked_e2e import build_mock_harness, make_test_settings


def _sample_plan() -> SearchPlan:
    return SearchPlan(
        primary_query="data analyst",
        title_variants=["Data Analyst"],
        country_code="in",
        location_filter="Bangalore",
        max_days_old=None,
        target_posting_count=50,
        results_per_page=50,
        work_mode_filter=None,
        seniority_filter="Mid-level",
        broadening_attempt=0,
        broadening_strategy=None,
    )


def test_normalize_plan_approval_validates_payload_and_essential_constraints() -> None:
    plan = _sample_plan()

    approved_same = normalize_plan_approval_resume_payload({"approved": True}, plan)
    assert approved_same.approved is True
    assert approved_same.updated_plan == plan
    assert approved_same.modifications == []

    cancelled = normalize_plan_approval_resume_payload({"approved": False}, plan)
    assert cancelled.approved is False
    assert cancelled.modifications == []

    # Omitting results_per_page aligns it to the selected target_posting_count
    partial_edit_dict = plan.model_dump()
    partial_edit_dict.pop("results_per_page")
    partial_edit_dict.update(
        {
            "primary_query": "senior data analyst",
            "max_days_old": 30,
            "target_posting_count": 25,
        }
    )
    edited = normalize_plan_approval_resume_payload(
        {
            "approved": True,
            "edited_plan": partial_edit_dict,
        },
        plan,
    )
    assert edited.approved is True
    assert edited.updated_plan.primary_query == "senior data analyst"
    assert edited.updated_plan.max_days_old == 30
    assert edited.updated_plan.target_posting_count == 25
    assert edited.updated_plan.results_per_page == 25
    params = AdzunaClient(settings=make_test_settings()).build_request_params(edited.updated_plan)
    assert params["results_per_page"] == 25
    assert any("primary_query:" in m for m in edited.modifications)
    assert any("max_days_old:" in m for m in edited.modifications)
    assert any("target_posting_count:" in m for m in edited.modifications)
    assert any("results_per_page:" in m for m in edited.modifications)

    # Read-only country_code cannot be changed
    with pytest.raises(ValueError, match="country_code is read-only"):
        normalize_plan_approval_resume_payload(
            {"approved": True, "edited_plan": {**plan.model_dump(), "country_code": "us"}},
            plan,
        )

    # Essential constraints: locked location, keyword, work mode
    locked = EssentialConstraints(
        lock_location=True,
        lock_exact_tech_or_role=True,
        lock_work_mode=True,
        required_keywords=("python",),
        required_work_mode="remote",
    )
    constrained_plan = plan.model_copy(
        update={"primary_query": "python data analyst", "work_mode_filter": "remote"}
    )
    with pytest.raises(ValueError, match="location is locked"):
        normalize_plan_approval_resume_payload(
            {
                "approved": True,
                "edited_plan": {**constrained_plan.model_dump(), "location_filter": "Mumbai"},
            },
            constrained_plan,
            constraints=locked,
        )
    with pytest.raises(ValueError, match="mandatory keyword 'python'"):
        normalize_plan_approval_resume_payload(
            {
                "approved": True,
                "edited_plan": {**constrained_plan.model_dump(), "primary_query": "data analyst"},
            },
            constrained_plan,
            constraints=locked,
        )
    with pytest.raises(ValueError, match="work_mode_filter"):
        normalize_plan_approval_resume_payload(
            {
                "approved": True,
                "edited_plan": {**constrained_plan.model_dump(), "work_mode_filter": "hybrid"},
            },
            constrained_plan,
            constraints=locked,
        )

    # Malformed payloads rejected cleanly
    with pytest.raises(TypeError, match="must be a mapping"):
        normalize_plan_approval_resume_payload("yes", plan)
    with pytest.raises(ValueError, match="Unexpected key"):
        normalize_plan_approval_resume_payload({"approved": True, "extra": 1}, plan)
    with pytest.raises(ValueError, match="boolean 'approved'"):
        normalize_plan_approval_resume_payload({"approved": "yes"}, plan)
    with pytest.raises(ValueError, match="Invalid edited SearchPlan"):
        normalize_plan_approval_resume_payload(
            {"approved": True, "edited_plan": {**plan.model_dump(), "target_posting_count": 100}},
            plan,
        )


def test_search_approval_preserves_preseeded_stub_compatibility_and_payload_structure() -> None:
    plan = _sample_plan()
    state = create_initial_state(
        {
            "role": "Data Analyst",
            "location": "Bangalore",
            "effective_role": "Data Analyst",
            "effective_location": "Bangalore",
            "search_plan": plan,
            "plan_approval_enabled": True,
        }
    )
    payload = build_search_approval_interrupt_payload(state)
    assert payload["interrupt_type"] == "search_plan_approval"
    assert payload["plan_approval_required"] is True
    assert payload["search_plan"]["country_code"] == "in"
    assert payload["api_requests_made"] == 0

    pre_rejected = create_initial_state({"plan_approval_enabled": True, "plan_approved": False})
    assert search_approval_node(pre_rejected)["run_status"] == "cancelled"

    pre_approved = create_initial_state({"plan_approval_enabled": True, "plan_approved": True})
    assert search_approval_node(pre_approved)["run_status"] == "running"


def test_default_off_skips_search_approval_and_preserves_existing_behavior() -> None:
    harness = build_mock_harness()
    result = harness.runner.start_run(
        thread_id="plan-default-off",
        raw_request={"role": "Data Analyst", "location": "Bangalore", "currency": "INR"},
    )
    assert result.interrupted is False
    assert result.market_brief is not None
    assert result.state["plan_approved"] is None
    assert result.state["run_status"] == "completed"
    harness.assert_single_execution_calls()


def test_plan_approval_cancel_spends_zero_adzuna_or_llm_calls() -> None:
    harness = build_mock_harness()
    paused = harness.runner.start_run(
        thread_id="plan-cancel-thread",
        raw_request={"role": "Data Analyst", "location": "Bangalore", "currency": "INR"},
        initial_overrides={"plan_approval_enabled": True},
    )
    assert paused.interrupted is True
    assert paused.interrupt_payload["interrupt_type"] == "search_plan_approval"
    harness.assert_zero_mock_calls()

    snap = harness.runner.inspect_state(thread_id="plan-cancel-thread")
    assert "search_approval" in snap.next

    cancelled = harness.runner.resume_run(
        thread_id="plan-cancel-thread",
        resume_payload={"approved": False},
    )
    assert cancelled.interrupted is False
    assert cancelled.market_brief is None
    assert cancelled.state["plan_approved"] is False
    assert cancelled.state["run_status"] == "cancelled"
    assert cancelled.state["api_requests_made"] == 0
    harness.assert_zero_mock_calls()


def test_plan_approval_edit_and_resume_records_modifications_and_runs_edited_query() -> None:
    harness = build_mock_harness()
    paused = harness.runner.start_run(
        thread_id="plan-edit-thread",
        raw_request={"role": "Data Analyst", "location": "Bangalore", "currency": "INR"},
        initial_overrides={"plan_approval_enabled": True},
    )
    assert paused.interrupted is True
    plan_dict = dict(paused.interrupt_payload["search_plan"])

    edited = {
        **plan_dict,
        "primary_query": "senior data analyst",
        "title_variants": ["Senior Data Analyst", "BI Analyst"],
        "max_days_old": 21,
        "target_posting_count": 25,
        "results_per_page": 25,
    }
    completed = harness.runner.resume_run(
        thread_id="plan-edit-thread",
        resume_payload={"approved": True, "edited_plan": edited},
    )
    assert completed.interrupted is False
    assert completed.market_brief is not None
    assert completed.state["plan_approved"] is True
    assert completed.state["search_plan"].primary_query == "senior data analyst"
    assert completed.state["search_plan"].max_days_old == 21
    assert completed.state["search_plan"].target_posting_count == 25
    assert completed.state["search_plan"].results_per_page == 25
    assert (
        AdzunaClient(settings=harness.settings).build_request_params(
            completed.state["search_plan"]
        )["results_per_page"]
        == 25
    )
    assert any("primary_query:" in mod for mod in completed.state["plan_modifications"])
    assert any(
        "[plan_modification]" in a and "senior data analyst" in a
        for a in completed.market_brief.run_notes.assumptions
    )
    # Verify Adzuna mock received edited query, recency window, and results_per_page
    assert harness.http_get.call_count == 1
    sent_params = harness.http_get.calls[0]["params"]
    assert sent_params["what"] == "senior data analyst"
    assert sent_params["max_days_old"] == "21" or sent_params["max_days_old"] == 21
    assert sent_params["results_per_page"] == "25" or sent_params["results_per_page"] == 25


def test_two_sequential_hitl_checkpoints_on_same_thread() -> None:
    harness = build_mock_harness()
    thread_id = "two-gate-hitl-thread"

    # Gate 1: Ambiguous request pauses at clarification
    gate1 = harness.runner.start_run(
        thread_id=thread_id,
        raw_request={"role": "Engineer", "location": "Texas"},
        initial_overrides={"plan_approval_enabled": True},
    )
    assert gate1.interrupted is True
    assert gate1.interrupt_payload["interrupt_type"] == "clarification_required"
    harness.assert_zero_mock_calls()

    # Resume Gate 1 -> proceeds through search_planner -> pauses at Gate 2 (search_approval)
    questions = gate1.interrupt_payload["questions"]
    answers = {questions[0]: "Software Engineer", questions[1]: "Austin, TX"}
    if len(questions) > 2:
        answers[questions[2]] = "Senior"

    gate2 = harness.runner.resume_run(thread_id=thread_id, resume_payload=answers)
    assert gate2.interrupted is True
    assert gate2.interrupt_payload["interrupt_type"] == "search_plan_approval"
    assert gate2.interrupt_payload["search_plan"]["country_code"] == "us"
    assert gate2.interrupt_payload["search_plan"]["location_filter"] == "Austin, TX"
    harness.assert_zero_mock_calls()

    # Resume Gate 2 with minor edit -> completes brief on same thread
    plan_dict = dict(gate2.interrupt_payload["search_plan"])
    plan_dict["max_days_old"] = 14
    final = harness.runner.resume_run(
        thread_id=thread_id,
        resume_payload={"approved": True, "edited_plan": plan_dict},
    )
    assert final.interrupted is False
    assert final.market_brief is not None
    assert final.market_brief.role == "Software Engineer"
    assert final.market_brief.location == "Austin, TX"
    assert len(final.market_brief.run_notes.questions_asked) == len(questions)
    assert any("[plan_modification]" in a for a in final.market_brief.run_notes.assumptions)
    harness.assert_single_execution_calls()


def test_resume_search_approval_rejects_invalid_checkpoints_and_double_resumes() -> None:
    def _noop_fetcher(_state: Any) -> dict[str, object]:
        return {"current_stage": "job_fetcher", "raw_retrieval_batches": {"r0": []}, "api_requests_made": 1}

    compiled = compile_graph(job_fetcher=_noop_fetcher)

    # Non-existent thread
    with pytest.raises(ValueError, match="not currently paused at 'search_approval'"):
        resume_search_approval(compiled, {"approved": True}, thread_id="missing-thread")

    # Thread paused at clarification cannot be resumed via resume_search_approval
    invoke_with_thread(
        compiled,
        create_initial_state(
            {"raw_request": {"role": "Engineer", "location": "Texas"}, "plan_approval_enabled": True}
        ),
        thread_id="wrong-gate-thread",
    )
    with pytest.raises(ValueError, match="not currently paused at 'search_approval'"):
        resume_search_approval(compiled, {"approved": True}, thread_id="wrong-gate-thread")

    # Complete Gate 1 -> Gate 2 -> cancel -> second resume rejected
    snap1 = get_thread_state(compiled, thread_id="wrong-gate-thread")
    qs = snap1.values["clarification_questions"]
    resume_clarification(
        compiled,
        ["Software Engineer", "Austin, TX", "Mid-level"][: len(qs)],
        thread_id="wrong-gate-thread",
    )
    resume_search_approval(compiled, {"approved": False}, thread_id="wrong-gate-thread")
    with pytest.raises(ValueError, match="not currently paused at 'search_approval'"):
        resume_search_approval(compiled, {"approved": True}, thread_id="wrong-gate-thread")

    # Runner rejects wrong payload type or completed thread
    runner = TalentMarketScoutRunner(compiled_graph=compiled)
    with pytest.raises(ValueError, match="not currently paused"):
        runner.resume_run(thread_id="wrong-gate-thread", resume_payload={"approved": True})
