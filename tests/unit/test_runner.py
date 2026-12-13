"""Offline unit tests for TalentMarketScoutRunner and export_brief_artifacts (Task 64)."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from talent_scout.schemas.analytics import CompensationStats, DemandStats
from talent_scout.schemas.brief import (
    DEFAULT_ADZUNA_ATTRIBUTION,
    INSUFFICIENT_DISCLOSED_SALARY_TEXT,
    HiringRecommendations,
    MarketInsight,
    RunNotes,
    TalentMarketBrief,
)
from talent_scout.services.runner import (
    BriefExecutionResult,
    TalentMarketScoutRunner,
    _parse_execution_outcome,
    export_brief_artifacts,
)


def _sample_brief() -> TalentMarketBrief:
    return TalentMarketBrief(
        role="Data Analyst",
        location="Bengaluru",
        generated_at=datetime(2026, 12, 13, 0, 0, tzinfo=timezone.utc),
        analysis_mode="degraded_zero",
        overall_confidence="LOW",
        summary=(
            "Zero postings retrieved for Data Analyst in Bengaluru. "
            "No compensation or skill benchmarks are available."
        ),
        demand_and_volume=DemandStats(analysed_postings_count=0),
        compensation=CompensationStats(
            total_postings_analysed=0,
            salary_period="unknown",
            salary_basis_note="None available",
        ),
        skills=[],
        soft_skills=[],
        insights=[
            MarketInsight(
                finding="Zero postings retrieved after broadening.",
                confidence="LOW",
                supporting_postings_count=0,
                evidence_references=[],
            )
        ],
        recommendations=HiringRecommendations(
            suggested_job_title="Data Analyst",
            recommended_salary_band=INSUFFICIENT_DISCLOSED_SALARY_TEXT,
            skills_to_emphasize=[],
        ),
        hiring_outlook="COMPETITIVE",
        hiring_outlook_justification="Zero postings retrieved; insufficient evidence (LOW confidence).",
        run_notes=RunNotes(
            postings_analysed_summary="Analysed: 0.",
            data_source_attribution=DEFAULT_ADZUNA_ATTRIBUTION,
        ),
    )


def test_parse_execution_outcome_handles_interrupts_models_and_dict_briefs() -> None:
    interrupted_wrapped = _parse_execution_outcome(
        "t-int-1",
        {"__interrupt__": [SimpleNamespace(value={"questions": ["Q1?"]})]},
    )
    assert interrupted_wrapped.interrupted is True
    assert interrupted_wrapped.interrupt_payload == {"questions": ["Q1?"]}
    assert interrupted_wrapped.market_brief is None

    interrupted_raw = _parse_execution_outcome(
        "t-int-2",
        {"__interrupt__": [{"questions": ["Q2?"]}]},
    )
    assert interrupted_raw.interrupted is True
    assert interrupted_raw.interrupt_payload == {"questions": ["Q2?"]}

    brief = _sample_brief()
    completed_from_dict = _parse_execution_outcome(
        "t-done-1",
        {
            "market_brief": brief.model_dump(),
            "brief_json": brief.model_dump_json(),
            "brief_markdown": "# Brief",
        },
    )
    assert completed_from_dict.interrupted is False
    assert isinstance(completed_from_dict.market_brief, TalentMarketBrief)
    assert completed_from_dict.brief_json is not None
    assert completed_from_dict.brief_markdown == "# Brief"


def test_export_brief_artifacts_guards_and_writes_files(tmp_path: Path) -> None:
    incomplete_result = BriefExecutionResult(
        thread_id="t-1",
        interrupted=True,
        interrupt_payload={"questions": ["Q?"]},
        state={},
        market_brief=None,
        brief_json=None,
        brief_markdown=None,
    )
    with pytest.raises(ValueError, match="Cannot export brief artifacts"):
        export_brief_artifacts(incomplete_result, tmp_path)

    brief = _sample_brief()
    missing_rendered = BriefExecutionResult(
        thread_id="t-2",
        interrupted=False,
        interrupt_payload=None,
        state={},
        market_brief=brief,
        brief_json="",
        brief_markdown="# Md",
    )
    with pytest.raises(ValueError, match="Cannot export brief artifacts"):
        export_brief_artifacts(missing_rendered, tmp_path)

    ready = BriefExecutionResult(
        thread_id="t-3",
        interrupted=False,
        interrupt_payload=None,
        state={},
        market_brief=brief,
        brief_json=brief.model_dump_json(indent=2),
        brief_markdown="# Market Brief\n\nAdzuna Jobs API",
    )
    nested_dir = tmp_path / "artifacts" / "out"
    json_path, md_path = export_brief_artifacts(ready, nested_dir)
    assert json_path.name == "data_analyst_bengaluru.json"
    assert md_path.name == "data_analyst_bengaluru.md"
    assert json.loads(json_path.read_text(encoding="utf-8"))["role"] == "Data Analyst"
    assert "Adzuna Jobs API" in md_path.read_text(encoding="utf-8")

    custom_json, custom_md = export_brief_artifacts(ready, nested_dir, filename_stem="custom_brief")
    assert custom_json.name == "custom_brief.json"
    assert custom_md.name == "custom_brief.md"


def test_runner_inspect_state_returns_thread_checkpoint_snapshot() -> None:
    def _empty_fetcher(_state: Any) -> dict[str, object]:
        return {
            "current_stage": "job_fetcher",
            "api_total_count": 0,
            "api_requests_made": 1,
            "raw_retrieval_batches": {"r0": []},
        }

    runner = TalentMarketScoutRunner(job_fetcher=_empty_fetcher)
    paused = runner.start_run(
        thread_id="runner-unit-inspect",
        raw_request={"role": "Engineer", "location": "Texas"},
    )
    assert paused.interrupted is True
    snapshot = runner.inspect_state(thread_id="runner-unit-inspect")
    assert snapshot.values["role"] == "Engineer"
    assert "clarification" in snapshot.next


def test_runner_resume_run_dispatches_search_approval_and_cancel() -> None:
    fetch_calls = 0

    def _counting_fetcher(_state: Any) -> dict[str, object]:
        nonlocal fetch_calls
        fetch_calls += 1
        return {
            "current_stage": "job_fetcher",
            "api_total_count": 0,
            "api_requests_made": 1,
            "raw_retrieval_batches": {"r0": []},
        }

    runner = TalentMarketScoutRunner(job_fetcher=_counting_fetcher)
    paused = runner.start_run(
        thread_id="runner-plan-cancel",
        raw_request={"role": "Data Analyst", "location": "Bangalore"},
        initial_overrides={"plan_approval_enabled": True},
    )
    assert paused.interrupted is True
    assert paused.interrupt_payload["interrupt_type"] == "search_plan_approval"
    assert fetch_calls == 0

    cancelled = runner.resume_plan_approval(
        thread_id="runner-plan-cancel",
        decision={"approved": False},
    )
    assert cancelled.interrupted is False
    assert cancelled.state["run_status"] == "cancelled"
    assert fetch_calls == 0
