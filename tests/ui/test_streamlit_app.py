"""Offline Streamlit AppTest suite for Talent Market Scout UI (Task 67, FR-24)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
import uuid

import pytest
from streamlit.testing.v1 import AppTest

from talent_scout.config.settings import ConfigError
from talent_scout.schemas.analytics import (
    CompensationStats,
    DemandStats,
    EmployerCount,
    NormalizedSkillFrequency,
)
from talent_scout.schemas.brief import (
    DEFAULT_ADZUNA_ATTRIBUTION,
    INSUFFICIENT_DISCLOSED_SALARY_TEXT,
    EvidenceReference,
    HiringRecommendations,
    MarketInsight,
    RunNotes,
    SearchExpansion,
    TalentMarketBrief,
)
from talent_scout.services.renderer import render_brief
from talent_scout.services.runner import BriefExecutionResult, TalentMarketScoutRunner
from talent_scout.ui import app as ui_app
from talent_scout.ui.components import (
    TAB_EVIDENCE_AUDIT,
    TAB_EXPORT,
    TAB_MARKET_BRIEF,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
APP_FILE = str(REPO_ROOT / "app.py")


def _make_sample_brief(
    *,
    role: str = "Data Analyst",
    location: str = "Bangalore",
    analysis_mode: str = "normal",
    overall_confidence: str = "MEDIUM",
    with_disclosed_salary: bool = True,
    with_soft_skills: bool = True,
    with_expansions: bool = False,
    questions_asked: list[str] | None = None,
    user_answers: dict[str, str] | None = None,
    assumptions: list[str] | None = None,
) -> TalentMarketBrief:
    analysed = 0 if analysis_mode == "degraded_zero" else (6 if analysis_mode == "degraded_sparse" else 24)
    if analysis_mode == "degraded_zero":
        demand = DemandStats(
            api_total_count=0,
            raw_retrieved_count=0,
            duplicates_removed_count=0,
            irrelevant_removed_count=0,
            analysed_postings_count=0,
            top_employers=[],
            missing_company_count=0,
        )
        comp = CompensationStats(
            reporting_currency=None,
            salary_period="unknown",
            total_postings_analysed=0,
            salary_available_count=0,
            disclosed_salary_count=0,
            predicted_salary_count=0,
            unknown_classification_salary_count=0,
            unknown_period_excluded_count=0,
            disclosure_pct=0.0,
            predicted_share_pct=0.0,
            median_salary=None,
            p25_salary=None,
            p75_salary=None,
            salary_basis_note="Zero relevant postings analysed; no salary data available.",
        )
        skills: list[NormalizedSkillFrequency] = []
        soft_skills: list[NormalizedSkillFrequency] = []
        insights = [
            MarketInsight(
                finding="Zero relevant postings retrieved after bounded broadening.",
                confidence="LOW",
                supporting_postings_count=0,
                evidence_references=[],
            )
        ]
        recs = HiringRecommendations(
            suggested_job_title=role,
            recommended_salary_band=INSUFFICIENT_DISCLOSED_SALARY_TEXT,
            skills_to_emphasize=[],
        )
        outlook = "COMPETITIVE"
        justification = "Zero postings retrieved after retries; insufficient evidence (LOW confidence)."
    else:
        demand = DemandStats(
            api_total_count=180,
            raw_retrieved_count=analysed + 6,
            duplicates_removed_count=4,
            irrelevant_removed_count=2,
            analysed_postings_count=analysed,
            oldest_posting_at=datetime(2026, 11, 20, 10, 0, tzinfo=timezone.utc),
            newest_posting_at=datetime(2026, 12, 12, 16, 0, tzinfo=timezone.utc),
            recent_postings_share_pct=75.0,
            top_employers=[
                EmployerCount(employer="Acme Analytics", posting_count=4, share_pct=round(400 / analysed, 2)),
            ],
            missing_company_count=1,
        )
        if with_disclosed_salary:
            comp = CompensationStats(
                reporting_currency="INR",
                salary_period="annual",
                total_postings_analysed=analysed,
                salary_available_count=analysed - 4,
                disclosed_salary_count=12 if analysed >= 20 else 3,
                predicted_salary_count=6 if analysed >= 20 else 2,
                unknown_classification_salary_count=2 if analysed >= 20 else 0,
                unknown_period_excluded_count=1,
                disclosure_pct=50.0,
                predicted_share_pct=25.0,
                median_salary=1200000.0,
                p25_salary=900000.0,
                p75_salary=1600000.0,
                salary_basis_note="Computed from verified employer-disclosed closed ranges in INR (annual).",
            )
            band_text = "INR 900,000 - 1,600,000 per annum"
        else:
            comp = CompensationStats(
                reporting_currency="USD",
                salary_period="unknown",
                total_postings_analysed=analysed,
                salary_available_count=analysed,
                disclosed_salary_count=0,
                predicted_salary_count=analysed,
                unknown_classification_salary_count=0,
                unknown_period_excluded_count=0,
                disclosure_pct=0.0,
                predicted_share_pct=100.0,
                median_salary=None,
                p25_salary=None,
                p75_salary=None,
                salary_basis_note="100% Adzuna predicted estimates; excluded from verified medians.",
            )
            band_text = INSUFFICIENT_DISCLOSED_SALARY_TEXT

        skills = [
            NormalizedSkillFrequency(
                skill_name="SQL",
                merged_variants=["sql", "PostgreSQL"],
                posting_count=analysed,
                posting_share_pct=100.0,
            ),
            NormalizedSkillFrequency(
                skill_name="Power BI",
                merged_variants=["PowerBI", "power-bi"],
                posting_count=max(1, analysed // 2),
                posting_share_pct=50.0,
            ),
        ]
        soft_skills = (
            [
                NormalizedSkillFrequency(
                    skill_name="Communication",
                    merged_variants=["communication"],
                    posting_count=max(1, analysed // 3),
                    posting_share_pct=33.3,
                )
            ]
            if with_soft_skills
            else []
        )
        insights = [
            MarketInsight(
                finding=f"SQL appears across {analysed} unique postings in {location}.",
                confidence=overall_confidence,  # type: ignore[arg-type]
                supporting_postings_count=analysed,
                evidence_references=[
                    EvidenceReference(
                        posting_id="adz-101",
                        title=f"{role} I",
                        company="Acme Analytics",
                        redirect_url="https://www.adzuna.in/jobs/details/101",
                    )
                ],
            )
        ]
        recs = HiringRecommendations(
            suggested_job_title=role,
            recommended_salary_band=band_text,
            skills_to_emphasize=["SQL", "Power BI"],
        )
        outlook = "COMPETITIVE"
        justification = f"Moderate employer demand across {analysed} postings ({overall_confidence} confidence)."

    expansions = [
        SearchExpansion(
            attempt=0,
            query=role.lower(),
            location_filter=location,
            strategy=None,
            reason=None,
            results_returned=analysed,
        )
    ]
    if with_expansions:
        expansions.append(
            SearchExpansion(
                attempt=1,
                query=f"{role.lower()} specialist",
                location_filter=location,
                strategy="broaden_synonyms",
                reason="Initial postings below sufficiency threshold",
                results_returned=analysed,
            )
        )

    return TalentMarketBrief(
        role=role,
        location=location,
        generated_at=datetime(2026, 12, 13, 9, 0, tzinfo=timezone.utc),
        analysis_mode=analysis_mode,  # type: ignore[arg-type]
        overall_confidence=overall_confidence,  # type: ignore[arg-type]
        summary=f"Market overview for {role} in {location} across {analysed} unique postings.",
        demand_and_volume=demand,
        compensation=comp,
        skills=skills,
        soft_skills=soft_skills,
        insights=insights,
        recommendations=recs,
        hiring_outlook=outlook,  # type: ignore[arg-type]
        hiring_outlook_justification=justification,
        run_notes=RunNotes(
            questions_asked=questions_asked or [],
            user_answers=user_answers or {},
            postings_analysed_summary=f"Analysed {analysed} unique postings.",
            search_expansions=expansions,
            assumptions=assumptions or [],
            data_limitations=["75.0% of descriptions were truncated snippets."],
            data_source_attribution=DEFAULT_ADZUNA_ATTRIBUTION,
        ),
    )


def _make_sample_postings() -> list[dict[str, Any]]:
    return [
        {
            "posting_id": "adz-101",
            "title": "Data Analyst I",
            "company": "Acme Analytics",
            "location_display": "Bangalore",
            "salary_min": 900000.0,
            "salary_max": 1500000.0,
            "salary_is_predicted": False,
            "salary_currency": "INR",
            "salary_period": "annual",
            "redirect_url": "https://www.adzuna.in/jobs/details/101",
        },
        {
            "posting_id": "adz-102",
            "title": "BI Analyst",
            "company": "Beta Corp",
            "location_display": "Bangalore",
            "salary_min": None,
            "salary_max": None,
            "salary_is_predicted": None,
            "salary_currency": None,
            "salary_period": "unknown",
            "redirect_url": "https://www.adzuna.in/jobs/details/102",
        },
    ]


@dataclass
class FakeRunner:
    """Controllable offline runner mock implementing ``TalentMarketScoutRunner`` surface."""

    start_calls: list[dict[str, Any]] = field(default_factory=list)
    resume_calls: list[dict[str, Any]] = field(default_factory=list)
    inspect_calls: list[str] = field(default_factory=list)
    next_start_result: BriefExecutionResult | None = None
    next_resume_result: BriefExecutionResult | None = None
    snapshot_values: dict[str, Any] = field(default_factory=dict)
    snapshot_next: tuple[str, ...] = ()
    start_exception: Exception | None = None
    resume_exception: Exception | None = None

    def start_run(
        self,
        *,
        thread_id: str,
        raw_request: dict[str, Any],
        initial_overrides: dict[str, Any] | None = None,
    ) -> BriefExecutionResult:
        self.start_calls.append(
            {
                "thread_id": thread_id,
                "raw_request": dict(raw_request),
                "initial_overrides": initial_overrides,
            }
        )
        if self.start_exception is not None:
            raise self.start_exception
        assert self.next_start_result is not None
        if self.next_start_result.interrupted:
            self.snapshot_values = {
                "role": raw_request.get("role", ""),
                "location": raw_request.get("location", ""),
                "clarification_questions": list(
                    (self.next_start_result.interrupt_payload or {}).get("questions", [])
                ),
            }
            self.snapshot_next = ("clarification",)
        else:
            self.snapshot_values = dict(self.next_start_result.state)
            self.snapshot_next = ()
        return BriefExecutionResult(
            thread_id=thread_id,
            interrupted=self.next_start_result.interrupted,
            interrupt_payload=self.next_start_result.interrupt_payload,
            state=self.next_start_result.state,
            market_brief=self.next_start_result.market_brief,
            brief_json=self.next_start_result.brief_json,
            brief_markdown=self.next_start_result.brief_markdown,
        )

    def resume_run(
        self,
        *,
        thread_id: str,
        resume_payload: Any,
    ) -> BriefExecutionResult:
        self.resume_calls.append({"thread_id": thread_id, "resume_payload": resume_payload})
        if self.resume_exception is not None:
            raise self.resume_exception
        assert self.next_resume_result is not None
        self.snapshot_values = dict(self.next_resume_result.state)
        self.snapshot_next = ()
        return BriefExecutionResult(
            thread_id=thread_id,
            interrupted=self.next_resume_result.interrupted,
            interrupt_payload=self.next_resume_result.interrupt_payload,
            state=self.next_resume_result.state,
            market_brief=self.next_resume_result.market_brief,
            brief_json=self.next_resume_result.brief_json,
            brief_markdown=self.next_resume_result.brief_markdown,
        )

    def inspect_state(self, *, thread_id: str) -> SimpleNamespace:
        self.inspect_calls.append(thread_id)
        return SimpleNamespace(values=self.snapshot_values, next=self.snapshot_next)


def _completed_result(
    brief: TalentMarketBrief,
    *,
    thread_id: str = "t-1",
    trunc_pct: float = 75.0,
    retry_count: int = 0,
    api_requests_made: int = 1,
    filtered_postings: list[dict[str, Any]] | None = None,
) -> BriefExecutionResult:
    rendered = render_brief(brief)
    postings = filtered_postings if filtered_postings is not None else _make_sample_postings()
    return BriefExecutionResult(
        thread_id=thread_id,
        interrupted=False,
        interrupt_payload=None,
        state={
            "run_status": "degraded_completed" if brief.analysis_mode != "normal" else "completed",
            "api_requests_made": api_requests_made,
            "retry_count": retry_count,
            "truncated_description_pct": trunc_pct,
            "confidence_factors": {
                "evidence_quantity": brief.demand_and_volume.analysed_postings_count,
                "salary_disclosure_pct": brief.compensation.disclosure_pct,
                "description_truncated_pct": trunc_pct,
                "consistency_note": "Demand=moderate; Compensation=strong; Skills=moderate.",
                "recommended_baseline_confidence": brief.overall_confidence,
            },
            "filtered_postings": postings,
            "warnings": ["75.0% truncated snippet warning"],
            "data_limitations": list(brief.run_notes.data_limitations),
        },
        market_brief=brief,
        brief_json=rendered.brief_json,
        brief_markdown=rendered.brief_markdown,
    )


def _clarification_result(
    *,
    role: str = "Engineer",
    location: str = "Texas",
    questions: list[str] | None = None,
) -> BriefExecutionResult:
    qs = questions or [
        "Which engineering discipline should we research instead of broad 'Engineer'?",
        "Should we focus on a specific city/metro area within texas?",
    ]
    return BriefExecutionResult(
        thread_id="t-clarify",
        interrupted=True,
        interrupt_payload={
            "interrupt_type": "clarification_required",
            "clarification_required": True,
            "rationale": "Clarification required because role 'Engineer' is too broad; and location 'Texas' is a broad multi-market region.",
            "questions": qs,
            "original_request": {
                "role": role,
                "location": location,
                "seniority": None,
                "work_mode": None,
                "currency": None,
                "additional_requirements": None,
            },
            "clarification_round": 1,
        },
        state={"run_status": "awaiting_clarification", "api_requests_made": 0},
        market_brief=None,
        brief_json=None,
        brief_markdown=None,
    )


def _patch_runner(monkeypatch: pytest.MonkeyPatch, runner: FakeRunner) -> None:
    monkeypatch.setattr(ui_app, "build_default_runner", lambda: runner)


def test_initial_rendering_and_zero_api_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    runner = FakeRunner()
    _patch_runner(monkeypatch, runner)

    at = AppTest.from_file(APP_FILE).run()

    assert not at.exception
    assert at.session_state["ui_run_status"] == "initialized"
    thread_id = at.session_state["ui_thread_id"]
    uuid.UUID(thread_id)
    assert len(runner.start_calls) == 0
    assert len(at.title) == 1 and "Talent Market Scout" in at.title[0].value
    main_md = "\n".join(m.value for m in at.main.markdown)
    assert "Evidence-backed hiring market intelligence." in main_md

    # Simplified sidebar assertions
    sidebar_md = "\n".join(m.value for m in at.sidebar.markdown)
    sidebar_captions = "\n".join(cap.value for cap in at.sidebar.caption)
    sidebar_texts = "\n".join(t.value for t in at.sidebar.text)
    assert "Talent Market Scout" in sidebar_md
    assert "Ready" in sidebar_md
    assert "Market Intelligence" in sidebar_captions
    assert "Job data via Adzuna" in sidebar_captions
    assert thread_id[:8] not in sidebar_texts
    assert "Adzuna Requests" not in sidebar_texts
    assert "SESSION STATUS" not in sidebar_md
    assert "DATA ATTRIBUTION" not in sidebar_md
    assert len(at.sidebar.button) >= 1
    assert len(at.sidebar.checkbox) == 1
    assert at.sidebar.checkbox[0].label == "Review search plan before fetching"
    assert at.sidebar.checkbox[0].value is True
    assert at.session_state["ui_plan_approval_enabled"] is True
    assert [b.label for b in at.main.button] == ["Run Market Scout"]
    assert not any("Starter examples" in cap.value for cap in at.main.caption)
    assert len(at.tabs) == 0


def test_blank_and_invalid_inputs_rejected_with_zero_runner_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runner = FakeRunner()
    _patch_runner(monkeypatch, runner)

    at = AppTest.from_file(APP_FILE).run()
    # Submit completely blank form
    at.form_submit_button[0].click().run()
    assert len(runner.start_calls) == 0
    assert len(at.error) >= 2

    # Submit invalid ISO currency code
    at.text_input(key="intake_role").set_value("Data Analyst")
    at.text_input(key="intake_location").set_value("Bangalore")
    at.text_input(key="intake_currency").set_value("ZZZ")
    at.form_submit_button[0].click().run()
    assert len(runner.start_calls) == 0
    assert any("ISO-4217" in err.value for err in at.error)


def test_valid_clear_request_execution_renders_all_three_tabs_and_downloads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    brief = _make_sample_brief(
        role="Data Analyst",
        location="Bangalore",
        with_disclosed_salary=True,
        with_soft_skills=True,
        with_expansions=True,
    )
    runner = FakeRunner(
        next_start_result=_completed_result(brief, trunc_pct=75.0, retry_count=1, api_requests_made=2)
    )
    _patch_runner(monkeypatch, runner)

    at = AppTest.from_file(APP_FILE).run()
    initial_thread_id = at.session_state["ui_thread_id"]

    at.text_input(key="intake_role").set_value("Data Analyst")
    at.text_input(key="intake_location").set_value("Bangalore")
    at.text_input(key="intake_currency").set_value("INR")
    at.form_submit_button[0].click().run()

    assert not at.exception
    assert len(runner.start_calls) == 1
    assert runner.start_calls[0]["thread_id"] == initial_thread_id
    assert at.session_state["ui_run_status"] == "completed"

    # Verify exact Task 24 tab labels
    tab_labels = [t.label for t in at.tabs]
    assert tab_labels == [TAB_MARKET_BRIEF, TAB_EVIDENCE_AUDIT, TAB_EXPORT]

    # Tab 1 content checks
    md_text = "\n".join(m.value for m in at.markdown)
    assert "OUTLOOK: COMPETITIVE" in md_text
    assert "CONFIDENCE: MEDIUM" in md_text
    assert "Description Truncation Warning" in md_text
    assert "Search Sufficiency &amp; Broadening Applied" in md_text
    assert "Non-Technical / Soft Skills" in "\n".join(e.label for e in at.expander)

    # Tab 2 Evidence & Audit Trail content checks
    metric_labels = [m.label for m in at.metric]
    assert "Adzuna Index Total" in metric_labels
    assert "= Analysed" in metric_labels
    assert any("Adzuna Jobs API" in t.value for t in at.markdown)
    assert len(at.dataframe) >= 4  # employers, compensation, skills, expansions, postings

    # Tab 3 Export download buttons & rerun safety
    assert len(at.download_button) == 2
    md_btn = at.get_by_key("download_brief_md")
    json_btn = at.get_by_key("download_brief_json")
    assert md_btn is not None and json_btn is not None
    assert md_btn.label == "Download Markdown (.md)"
    assert json_btn.label == "Download JSON (.json)"

    # Clicking download triggers rerun with zero extra runner calls
    md_btn.click().run()
    json_btn.click().run()
    assert len(runner.start_calls) == 1
    assert len(runner.resume_calls) == 0


def test_clarification_interrupt_and_same_thread_resume(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    brief = _make_sample_brief(
        role="Software Engineer",
        location="Austin, TX",
        overall_confidence="LOW",
        with_disclosed_salary=False,
        questions_asked=[
            "Which engineering discipline should we research instead of broad 'Engineer'?",
            "Should we focus on a specific city/metro area within texas?",
        ],
        user_answers={
            "Which engineering discipline should we research instead of broad 'Engineer'?": "Software Engineer",
            "Should we focus on a specific city/metro area within texas?": "Austin, TX",
        },
    )
    runner = FakeRunner(
        next_start_result=_clarification_result(),
        next_resume_result=_completed_result(brief, trunc_pct=100.0, api_requests_made=1),
    )
    _patch_runner(monkeypatch, runner)

    at = AppTest.from_file(APP_FILE).run()
    thread_id = at.session_state["ui_thread_id"]

    at.text_input(key="intake_role").set_value("Engineer")
    at.text_input(key="intake_location").set_value("Texas")
    at.form_submit_button[0].click().run()

    assert at.session_state["ui_run_status"] == "awaiting_clarification"
    assert at.session_state["ui_thread_id"] == thread_id
    assert len(runner.start_calls) == 1
    assert "Clarification Required" in [t.value for t in at.title]
    md_text = "\n".join(m.value for m in at.markdown)
    assert "Why clarification helps" in md_text
    assert "Engineer" in md_text and "Texas" in md_text

    # Answer questions and resume same thread
    at.text_input(key="clarify_q_1").set_value("Software Engineer")
    at.text_input(key="clarify_q_2").set_value("Austin, TX")
    at.form_submit_button[0].click().run()

    assert not at.exception
    assert len(runner.resume_calls) == 1
    assert runner.resume_calls[0]["thread_id"] == thread_id
    assert len(runner.inspect_calls) >= 1
    assert at.session_state["ui_thread_id"] == thread_id
    assert at.session_state["ui_run_status"] == "completed"

    # Insufficient disclosed salary rule preserved
    completed_md = "\n".join(m.value for m in at.markdown)
    assert "Insufficient verified employer-disclosed salary data" in completed_md


def test_vague_clarification_answers_resume_cleanly_with_assumptions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    brief = _make_sample_brief(
        role="Engineer",
        location="Texas",
        analysis_mode="degraded_sparse",
        overall_confidence="LOW",
        with_disclosed_salary=False,
        questions_asked=["Which engineering discipline?"],
        user_answers={"Which engineering discipline?": ""},
        assumptions=["Unresolved role ambiguity due to empty/blank answer; proceeding with 'Engineer'."],
    )
    runner = FakeRunner(
        next_start_result=_clarification_result(questions=["Which engineering discipline?"]),
        next_resume_result=_completed_result(brief, trunc_pct=94.0),
    )
    _patch_runner(monkeypatch, runner)

    at = AppTest.from_file(APP_FILE).run()
    at.text_input(key="intake_role").set_value("Engineer")
    at.text_input(key="intake_location").set_value("Texas")
    at.form_submit_button[0].click().run()

    # Submit blank answer without crashing or re-asking
    at.text_input(key="clarify_q_1").set_value("")
    at.form_submit_button[0].click().run()

    assert len(runner.resume_calls) == 1
    assert at.session_state["ui_run_status"] == "degraded_completed"
    all_md = "\n".join(m.value for m in at.markdown)
    assert "Sparse Market Sample" in all_md
    assert "Unresolved role ambiguity due to empty/blank answer" in all_md


def test_revise_request_from_clarification_starts_fresh_thread(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runner = FakeRunner(next_start_result=_clarification_result())
    _patch_runner(monkeypatch, runner)

    at = AppTest.from_file(APP_FILE).run()
    first_thread = at.session_state["ui_thread_id"]
    at.text_input(key="intake_role").set_value("Engineer")
    at.text_input(key="intake_location").set_value("Texas")
    at.form_submit_button[0].click().run()

    assert at.session_state["ui_run_status"] == "awaiting_clarification"
    at.button(key="clarify_revise_request").click().run()

    assert at.session_state["ui_run_status"] == "initialized"
    assert at.session_state["ui_thread_id"] != first_thread
    assert at.text_input(key="intake_role").value == "Engineer"
    assert at.text_input(key="intake_location").value == "Texas"
    assert len(runner.resume_calls) == 0


def test_duplicate_submit_and_non_paused_resume_guards(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    brief = _make_sample_brief()
    runner = FakeRunner(next_start_result=_completed_result(brief))
    _patch_runner(monkeypatch, runner)

    at = AppTest.from_file(APP_FILE).run()
    thread_id = at.session_state["ui_thread_id"]

    # Simulate already-submitted thread guard
    at.session_state["ui_submitted_thread_id"] = thread_id
    at.text_input(key="intake_role").set_value("Data Analyst")
    at.text_input(key="intake_location").set_value("Bangalore")
    at.form_submit_button[0].click().run()
    assert len(runner.start_calls) == 0

    # Reset and test non-paused resume guard
    at.button(key="sidebar_new_search").click().run()
    runner.next_start_result = _clarification_result(questions=["Which engineering discipline?"])
    at.text_input(key="intake_role").set_value("Engineer")
    at.text_input(key="intake_location").set_value("Texas")
    at.form_submit_button[0].click().run()

    # Duplicate-resume guard for already-resumed active_interrupt_id
    at.session_state["ui_resumed_interrupt_id"] = at.session_state["ui_active_interrupt_id"]
    at.text_input(key="clarify_q_1").set_value("Software Engineer")
    at.form_submit_button[0].click().run()
    assert len(runner.resume_calls) == 0

    # Clear idempotency token and verify non-paused checkpoint guard
    at.session_state["ui_resumed_interrupt_id"] = None
    runner.snapshot_next = ()
    runner.snapshot_values = {"role": "Engineer", "location": "Texas"}
    at.text_input(key="clarify_q_1").set_value("Software Engineer")
    at.form_submit_button[0].click().run()
    assert len(runner.resume_calls) == 0


def test_lost_checkpoint_and_sidebar_reset_confirmation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runner = FakeRunner(next_start_result=_clarification_result())
    _patch_runner(monkeypatch, runner)

    at = AppTest.from_file(APP_FILE).run()
    first_thread = at.session_state["ui_thread_id"]

    at.text_input(key="intake_role").set_value("Engineer")
    at.text_input(key="intake_location").set_value("Texas")
    at.form_submit_button[0].click().run()

    # Sidebar New Search asks for confirmation mid-interrupt
    at.button(key="sidebar_new_search").click().run()
    assert at.session_state["ui_confirm_reset"] is True
    assert at.session_state["ui_thread_id"] == first_thread

    at.button(key="sidebar_keep_search").click().run()
    assert at.session_state["ui_confirm_reset"] is False
    assert at.session_state["ui_run_status"] == "awaiting_clarification"

    # Simulate MemorySaver RAM checkpoint loss on rerun
    runner.snapshot_values = {}
    runner.snapshot_next = ()
    at.run()

    assert at.session_state["ui_run_status"] == "initialized"
    assert at.session_state["ui_thread_id"] != first_thread
    assert any("expired after an app restart" in m.value for m in at.markdown)


def test_config_error_and_fatal_secret_redacted_error_handling(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1. ConfigError on lazy runner build
    def _raise_config() -> TalentMarketScoutRunner:
        raise ConfigError("Missing required environment variable(s): ADZUNA_APP_ID")

    monkeypatch.setattr(ui_app, "build_default_runner", _raise_config)
    at = AppTest.from_file(APP_FILE).run()
    at.text_input(key="intake_role").set_value("Data Analyst")
    at.text_input(key="intake_location").set_value("Bangalore")
    at.form_submit_button[0].click().run()

    assert at.session_state["ui_run_status"] == "failed"
    err_text = "\n".join(e.value for e in at.error)
    assert "Configuration error" in err_text
    assert ".env" in err_text

    # 2. Fatal runtime exception containing sensitive query token is redacted
    failing_runner = FakeRunner(
        start_exception=RuntimeError("Upstream failed app_key=super_secret_123&app_id=id_999")
    )
    _patch_runner(monkeypatch, failing_runner)

    at2 = AppTest.from_file(APP_FILE).run()
    at2.text_input(key="intake_role").set_value("Data Analyst")
    at2.text_input(key="intake_location").set_value("Bangalore")
    at2.form_submit_button[0].click().run()

    assert at2.session_state["ui_run_status"] == "failed"
    err2_text = "\n".join(e.value for e in at2.error)
    assert "super_secret_123" not in err2_text
    assert "id_999" not in err2_text
    assert "[REDACTED]" in err2_text


def test_degraded_zero_brief_renders_without_fabricated_metrics(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    zero_brief = _make_sample_brief(
        role="Rust Developer",
        location="Indore",
        analysis_mode="degraded_zero",
        overall_confidence="LOW",
        with_expansions=True,
    )
    runner = FakeRunner(
        next_start_result=_completed_result(
            zero_brief,
            trunc_pct=0.0,
            retry_count=2,
            api_requests_made=3,
            filtered_postings=[],
        )
    )
    _patch_runner(monkeypatch, runner)

    at = AppTest.from_file(APP_FILE).run()
    at.text_input(key="intake_role").set_value("Rust Developer")
    at.text_input(key="intake_location").set_value("Indore")
    at.form_submit_button[0].click().run()

    assert at.session_state["ui_run_status"] == "degraded_completed"
    md_text = "\n".join(m.value for m in at.markdown)
    info_text = "\n".join(i.value for i in at.info)
    assert "Zero Relevant Postings Retrieved" in md_text
    assert "Insufficient verified employer-disclosed salary data" in md_text
    assert "0 relevant postings analysed — skill extraction skipped." in info_text


def test_end_to_end_real_runner_with_offline_mock_nodes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Drive the real ``TalentMarketScoutRunner`` + ``MemorySaver`` graph offline via AppTest."""
    from talent_scout.schemas.posting import AdzunaSearchResult, PostingRecord

    def _fake_job_fetcher(state: Any) -> dict[str, object]:
        plan = state["search_plan"]
        postings = [
            PostingRecord(
                posting_id="real-1",
                title="Software Engineer",
                company="Austin Tech",
                location_display="Austin, TX",
                description="Python SQL Docker Kubernetes",
                description_truncated=False,
                salary_min=130000.0,
                salary_max=160000.0,
                salary_is_predicted=False,
                salary_currency="USD",
                salary_period="annual",
                redirect_url="https://www.adzuna.com/jobs/details/real-1",
                created_at=datetime(2026, 12, 10, tzinfo=timezone.utc),
            )
            for _ in range(1)
        ] + [
            PostingRecord(
                posting_id=f"real-{i}",
                title="Software Engineer",
                company=f"Company {i}",
                location_display="Austin, TX",
                description="Python SQL Docker",
                description_truncated=False,
                salary_min=120000.0,
                salary_max=150000.0,
                salary_is_predicted=False,
                salary_currency="USD",
                salary_period="annual",
                redirect_url=f"https://www.adzuna.com/jobs/details/real-{i}",
                created_at=datetime(2026, 12, 11, tzinfo=timezone.utc),
            )
            for i in range(2, 13)
        ]
        result = AdzunaSearchResult(
            country_code=getattr(plan, "country_code", "us"),
            query=getattr(plan, "primary_query", "software engineer"),
            location_filter=getattr(plan, "location_filter", "Austin, TX"),
            page=1,
            results_per_page=50,
            api_total_count=120,
            postings=postings,
        )
        return {
            "current_stage": "job_fetcher",
            "raw_retrieval_batches": {"r0_q0_p1": result.postings},
            "api_requests_made": 1,
            "pages_fetched": 1,
            "api_total_count": 120,
            "search_queries_executed": [
                {
                    "retrieval_key": "r0_q0_p1",
                    "query": result.query,
                    "country_code": result.country_code,
                    "location_filter": result.location_filter,
                    "page": 1,
                    "retry_count": 0,
                    "api_total_count": 120,
                    "results_returned": len(result.postings),
                    "outcome": "ok",
                }
            ],
        }

    def _fake_skill_extractor(state: Any) -> dict[str, object]:
        extractions = [
            {
                "posting_id": p.posting_id,
                "raw_skills": ["Python", "SQL", "Docker"],
                "extraction_status": "ok",
            }
            for p in state["filtered_postings"]
        ]
        return {
            "current_stage": "skill_extractor",
            "extracted_posting_skills": extractions,
            "skill_batches_total": 1,
            "skill_batches_completed": 1,
        }

    real_runner = TalentMarketScoutRunner(
        job_fetcher=_fake_job_fetcher,
        skill_extractor=_fake_skill_extractor,
    )
    monkeypatch.setattr(ui_app, "build_default_runner", lambda: real_runner)

    at = AppTest.from_file(APP_FILE).run()
    thread_id = at.session_state["ui_thread_id"]

    # Ambiguous request -> real clarity_evaluator + real clarification_node interrupt
    at.text_input(key="intake_role").set_value("Engineer")
    at.text_input(key="intake_location").set_value("Texas")
    at.form_submit_button[0].click().run()

    assert at.session_state["ui_run_status"] == "awaiting_clarification"
    snap = real_runner.inspect_state(thread_id=thread_id)
    assert "clarification" in snap.next

    # Answer clarification questions -> resumes same thread through real analytics + brief + renderer
    q_count = len(at.session_state["ui_interrupt_payload"]["questions"])
    at.text_input(key="clarify_q_1").set_value("Software Engineer")
    if q_count >= 2:
        at.text_input(key="clarify_q_2").set_value("Austin, TX")
    if q_count >= 3:
        at.text_input(key="clarify_q_3").set_value("Senior")
    at.form_submit_button[0].click().run()

    # Gate 1 complete -> Gate 2: search_approval interrupt on the same thread
    assert not at.exception
    assert at.session_state["ui_run_status"] == "awaiting_plan_approval"
    assert at.session_state["ui_thread_id"] == thread_id
    snap2 = real_runner.inspect_state(thread_id=thread_id)
    assert "search_approval" in snap2.next
    assert at.text_input(key="plan_country_code_readonly").value == "US"
    assert at.text_input(key="plan_country_code_readonly").disabled is True

    # Edit recency window and approve Gate 2
    at.number_input(key="plan_max_days_old").set_value(14)
    approve_btn = next(
        btn for btn in at.form_submit_button if btn.label == "Approve & Fetch Postings"
    )
    approve_btn.click().run()

    assert not at.exception
    assert at.session_state["ui_run_status"] == "completed"
    assert at.session_state["ui_thread_id"] == thread_id
    last_res = at.session_state["ui_last_result"]
    assert last_res["market_brief"].role == "Software Engineer"
    assert last_res["market_brief"].location == "Austin, TX"
    assert json.loads(last_res["brief_json"])["demand_and_volume"]["analysed_postings_count"] == 12
    assert any(
        "[plan_modification]" in a
        for a in last_res["market_brief"].run_notes.assumptions
    )


def _plan_approval_interrupt_result(
    *,
    primary_query: str = "rust developer",
    location_filter: str = "Bangalore",
    country_code: str = "in",
    constraints: dict[str, Any] | None = None,
) -> BriefExecutionResult:
    return BriefExecutionResult(
        thread_id="t-plan",
        interrupted=True,
        interrupt_payload={
            "interrupt_type": "search_plan_approval",
            "plan_approval_required": True,
            "message": (
                "Review planned Adzuna search before fetching live postings. "
                "No Adzuna API requests have been made yet."
            ),
            "why_parameters": f"Targeting role '{primary_query}' in '{location_filter}', mapped to Adzuna endpoint '{country_code}'.",
            "api_requests_made": 0,
            "search_plan": {
                "primary_query": primary_query,
                "title_variants": [primary_query.title()],
                "country_code": country_code,
                "location_filter": location_filter,
                "max_days_old": None,
                "target_posting_count": 50,
                "results_per_page": 50,
                "work_mode_filter": None,
                "seniority_filter": None,
                "broadening_attempt": 0,
                "broadening_strategy": None,
            },
            "constraints": constraints or {},
        },
        state={"run_status": "awaiting_plan_approval", "api_requests_made": 0},
        market_brief=None,
        brief_json=None,
        brief_markdown=None,
    )


def test_plan_approval_toggle_off_passes_false_override(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    brief = _make_sample_brief()
    runner = FakeRunner(next_start_result=_completed_result(brief))
    _patch_runner(monkeypatch, runner)

    at = AppTest.from_file(APP_FILE).run()
    at.checkbox(key="sidebar_plan_approval_toggle").uncheck().run()
    assert at.session_state["ui_plan_approval_enabled"] is False

    at.text_input(key="intake_role").set_value("Data Analyst")
    at.text_input(key="intake_location").set_value("Bangalore")
    at.form_submit_button[0].click().run()

    assert len(runner.start_calls) == 1
    assert runner.start_calls[0]["initial_overrides"] == {"plan_approval_enabled": False}
    assert at.session_state["ui_run_status"] == "completed"


def test_plan_approval_invalid_edit_rejected_locally_and_valid_edit_resumes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    brief = _make_sample_brief(role="Rust Developer", location="Bangalore")
    runner = FakeRunner(
        next_start_result=_plan_approval_interrupt_result(
            constraints={
                "lock_location": True,
                "lock_exact_tech_or_role": True,
                "lock_work_mode": False,
                "required_keywords": ["rust"],
                "required_work_mode": None,
            }
        ),
        next_resume_result=_completed_result(brief, api_requests_made=1),
    )
    _patch_runner(monkeypatch, runner)

    at = AppTest.from_file(APP_FILE).run()
    thread_id = at.session_state["ui_thread_id"]
    at.text_input(key="intake_role").set_value("Rust Developer")
    at.text_input(key="intake_location").set_value("Bangalore")
    at.form_submit_button[0].click().run()

    assert at.session_state["ui_run_status"] == "awaiting_plan_approval"
    assert any("No Adzuna API requests have been made yet." in m.value for m in at.markdown)
    assert at.text_input(key="plan_country_code_readonly").disabled is True
    assert at.text_input(key="plan_location_filter").disabled is True

    # Set checkpoint state to search_approval for resume inspection
    runner.snapshot_next = ("search_approval",)
    runner.snapshot_values = {"role": "Rust Developer", "location": "Bangalore"}

    # Invalid edit: strip mandatory keyword 'rust' -> rejected with 0 resume calls
    at.text_input(key="plan_primary_query").set_value("backend developer")
    approve_btn = next(
        btn for btn in at.form_submit_button if btn.label == "Approve & Fetch Postings"
    )
    approve_btn.click().run()
    assert len(runner.resume_calls) == 0
    assert any("mandatory keyword" in err.value for err in at.error)

    # Valid edit preserving 'rust' and selecting target count 25
    at.text_input(key="plan_primary_query").set_value("senior rust developer")
    at.number_input(key="plan_max_days_old").set_value(30)
    at.number_input(key="plan_target_count").set_value(25)
    approve_btn = next(
        btn for btn in at.form_submit_button if btn.label == "Approve & Fetch Postings"
    )
    approve_btn.click().run()

    assert len(runner.resume_calls) == 1
    assert runner.resume_calls[0]["thread_id"] == thread_id
    payload = runner.resume_calls[0]["resume_payload"]
    assert payload["approved"] is True
    assert payload["edited_plan"]["primary_query"] == "senior rust developer"
    assert payload["edited_plan"]["max_days_old"] == 30
    assert payload["edited_plan"]["target_posting_count"] == 25
    assert payload["edited_plan"]["results_per_page"] == 25
    assert payload["edited_plan"]["country_code"] == "in"
    assert at.session_state["ui_run_status"] == "completed"


def test_plan_approval_cancel_spends_zero_api_calls_and_allows_reset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cancelled_result = BriefExecutionResult(
        thread_id="t-plan",
        interrupted=False,
        interrupt_payload=None,
        state={"run_status": "cancelled", "api_requests_made": 0},
        market_brief=None,
        brief_json=None,
        brief_markdown=None,
    )
    runner = FakeRunner(
        next_start_result=_plan_approval_interrupt_result(),
        next_resume_result=cancelled_result,
    )
    _patch_runner(monkeypatch, runner)

    at = AppTest.from_file(APP_FILE).run()
    thread_id = at.session_state["ui_thread_id"]
    at.text_input(key="intake_role").set_value("Rust Developer")
    at.text_input(key="intake_location").set_value("Bangalore")
    at.form_submit_button[0].click().run()

    runner.snapshot_next = ("search_approval",)
    runner.snapshot_values = {"role": "Rust Developer", "location": "Bangalore"}

    cancel_btn = next(
        btn
        for btn in at.form_submit_button
        if btn.label == "Cancel Search (Spend 0 Adzuna Calls)"
    )
    cancel_btn.click().run()

    assert len(runner.resume_calls) == 1
    assert runner.resume_calls[0]["thread_id"] == thread_id
    assert runner.resume_calls[0]["resume_payload"] == {"approved": False}
    assert at.session_state["ui_run_status"] == "cancelled"
    assert "Search Cancelled" in [t.value for t in at.title]
    assert any(
        "Search cancelled before retrieval. 0 Adzuna API calls used." in m.value
        for m in at.markdown
    )

    at.button(key="cancelled_reset_btn").click().run()
    assert at.session_state["ui_run_status"] == "initialized"
    assert at.session_state["ui_thread_id"] != thread_id


def test_plan_approval_duplicate_resume_and_lost_checkpoint_guards(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runner = FakeRunner(next_start_result=_plan_approval_interrupt_result())
    _patch_runner(monkeypatch, runner)

    at = AppTest.from_file(APP_FILE).run()
    first_thread = at.session_state["ui_thread_id"]
    at.text_input(key="intake_role").set_value("Rust Developer")
    at.text_input(key="intake_location").set_value("Bangalore")
    at.form_submit_button[0].click().run()

    runner.snapshot_next = ("search_approval",)
    runner.snapshot_values = {"role": "Rust Developer", "location": "Bangalore"}

    # Duplicate-resume idempotency guard blocks second resume for same interrupt_id
    at.session_state["ui_resumed_interrupt_id"] = at.session_state["ui_active_interrupt_id"]
    approve_btn = next(
        btn for btn in at.form_submit_button if btn.label == "Approve & Fetch Postings"
    )
    approve_btn.click().run()
    assert len(runner.resume_calls) == 0

    # Non-paused snapshot.next guard blocks resume
    at.session_state["ui_resumed_interrupt_id"] = None
    runner.snapshot_next = ()
    approve_btn = next(
        btn for btn in at.form_submit_button if btn.label == "Approve & Fetch Postings"
    )
    approve_btn.click().run()
    assert len(runner.resume_calls) == 0

    # Sidebar New Search asks for confirmation mid-plan-approval
    at.button(key="sidebar_new_search").click().run()
    assert at.session_state["ui_confirm_reset"] is True
    at.button(key="sidebar_keep_search").click().run()
    assert at.session_state["ui_confirm_reset"] is False

    # Lost MemorySaver checkpoint resets gracefully
    runner.snapshot_values = {}
    at.run()
    assert at.session_state["ui_run_status"] == "initialized"
    assert at.session_state["ui_thread_id"] != first_thread
    assert any("expired after an app restart" in m.value for m in at.markdown)


def test_public_deployment_access_code_and_run_quota_guards(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ui_app.reset_process_live_run_counter()
    brief = _make_sample_brief()
    runner = FakeRunner(next_start_result=_completed_result(brief))
    _patch_runner(monkeypatch, runner)

    # 1. Production mode without APP_ACCESS_CODE fails closed with 0 runner calls
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("APP_ACCESS_CODE", raising=False)
    monkeypatch.delenv("ALLOW_UNAUTHENTICATED_PUBLIC_RUNS", raising=False)

    at_unprot = AppTest.from_file(APP_FILE).run()
    at_unprot.text_input(key="intake_role").set_value("Data Analyst")
    at_unprot.text_input(key="intake_location").set_value("Bangalore")
    at_unprot.form_submit_button[0].click().run()
    assert len(runner.start_calls) == 0
    assert at_unprot.session_state["ui_run_status"] == "initialized"
    assert any("APP_ACCESS_CODE" in m.value for m in at_unprot.markdown)

    # 2. APP_ACCESS_CODE + MAX_LIVE_RUNS_PER_SESSION=1 + MAX_LIVE_RUNS_TOTAL=1
    monkeypatch.setenv("APP_ACCESS_CODE", "joveo-demo-123")
    monkeypatch.setenv("MAX_LIVE_RUNS_PER_SESSION", "1")
    monkeypatch.setenv("MAX_LIVE_RUNS_TOTAL", "1")

    at = AppTest.from_file(APP_FILE).run()
    # Wrong passcode blocks execution
    at.sidebar.text_input(key="ui_access_code_input").set_value("wrong-code")
    at.text_input(key="intake_role").set_value("Data Analyst")
    at.text_input(key="intake_location").set_value("Bangalore")
    at.form_submit_button[0].click().run()
    assert len(runner.start_calls) == 0

    # Valid passcode unlocks and completes 1 run (consuming 1/1 quota)
    at.sidebar.text_input(key="ui_access_code_input").set_value("joveo-demo-123")
    at.text_input(key="intake_role").set_value("Data Analyst")
    at.text_input(key="intake_location").set_value("Bangalore")
    at.form_submit_button[0].click().run()
    assert len(runner.start_calls) == 1
    assert at.session_state["ui_run_status"] == "completed"
    assert at.session_state["ui_session_live_runs"] == 1
    assert ui_app.get_process_live_runs() == 1

    # Second run in session is blocked at 0 API calls by MAX_LIVE_RUNS_PER_SESSION
    at.button(key="top_new_search").click().run()
    at.text_input(key="intake_role").set_value("Data Analyst")
    at.text_input(key="intake_location").set_value("Bangalore")
    at.form_submit_button[0].click().run()
    assert len(runner.start_calls) == 1
    assert any("Session live-run limit" in m.value for m in at.markdown)

    # Separate session is also blocked by process-wide MAX_LIVE_RUNS_TOTAL=1
    at_other = AppTest.from_file(APP_FILE).run()
    at_other.sidebar.text_input(key="ui_access_code_input").set_value("joveo-demo-123")
    at_other.text_input(key="intake_role").set_value("Data Analyst")
    at_other.text_input(key="intake_location").set_value("Bangalore")
    at_other.form_submit_button[0].click().run()
    assert len(runner.start_calls) == 1
    assert any("Instance live-run limit" in m.value for m in at_other.markdown)
    ui_app.reset_process_live_run_counter()


def test_live_api_kill_switch_and_cancel_does_not_spend_run_quota(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ui_app.reset_process_live_run_counter()
    cancelled_result = BriefExecutionResult(
        thread_id="t-plan",
        interrupted=False,
        interrupt_payload=None,
        state={"run_status": "cancelled", "api_requests_made": 0},
        market_brief=None,
        brief_json=None,
        brief_markdown=None,
    )
    runner = FakeRunner(
        next_start_result=_plan_approval_interrupt_result(),
        next_resume_result=cancelled_result,
    )
    _patch_runner(monkeypatch, runner)
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("APP_ACCESS_CODE", "joveo-demo-123")
    monkeypatch.setenv("MAX_LIVE_RUNS_PER_SESSION", "1")
    monkeypatch.setenv("MAX_LIVE_RUNS_TOTAL", "1")

    # Interrupt + Cancel Search does NOT increment session or process quota
    at = AppTest.from_file(APP_FILE).run()
    at.sidebar.text_input(key="ui_access_code_input").set_value("joveo-demo-123")
    at.text_input(key="intake_role").set_value("Rust Developer")
    at.text_input(key="intake_location").set_value("Bangalore")
    at.form_submit_button[0].click().run()
    assert ui_app.get_process_live_runs() == 0

    runner.snapshot_next = ("search_approval",)
    runner.snapshot_values = {"role": "Rust Developer", "location": "Bangalore"}
    cancel_btn = next(
        btn
        for btn in at.form_submit_button
        if btn.label == "Cancel Search (Spend 0 Adzuna Calls)"
    )
    cancel_btn.click().run()
    assert at.session_state["ui_run_status"] == "cancelled"
    assert at.session_state["ui_session_live_runs"] == 0
    assert ui_app.get_process_live_runs() == 0

    # LIVE_API_ENABLED=false kill switch blocks execution immediately
    monkeypatch.setenv("LIVE_API_ENABLED", "false")
    at.button(key="cancelled_reset_btn").click().run()
    at.text_input(key="intake_role").set_value("Data Analyst")
    at.text_input(key="intake_location").set_value("Bangalore")
    at.form_submit_button[0].click().run()
    assert len(runner.start_calls) == 1
    assert any("LIVE_API_ENABLED=false" in m.value for m in at.markdown)
    ui_app.reset_process_live_run_counter()


def test_quota_accounting_exception_retention_and_pre_api_release(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ui_app.reset_process_live_run_counter()
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("APP_ACCESS_CODE", "joveo-demo-123")
    monkeypatch.setenv("LIVE_API_ENABLED", "true")
    monkeypatch.setenv("MAX_LIVE_RUNS_PER_SESSION", "2")
    monkeypatch.setenv("MAX_LIVE_RUNS_TOTAL", "1")

    # 1. Pre-API ConfigError during lazy runner creation releases process slot and keeps session=0.
    def _broken_build_runner() -> Any:
        raise ui_app.ConfigError("Missing required environment variable(s): GEMINI_API_KEY")

    monkeypatch.setattr(ui_app, "build_default_runner", _broken_build_runner)
    at_cfg = AppTest.from_file(APP_FILE).run()
    at_cfg.sidebar.text_input(key="ui_access_code_input").set_value("joveo-demo-123")
    at_cfg.text_input(key="intake_role").set_value("Data Analyst")
    at_cfg.text_input(key="intake_location").set_value("Bangalore")
    at_cfg.form_submit_button[0].click().run()
    assert at_cfg.session_state["ui_run_status"] == "failed"
    assert at_cfg.session_state["ui_session_live_runs"] == 0
    assert ui_app.get_process_live_runs() == 0

    # 2. Pre-API fatal intake result releases process slot and keeps session=0.
    intake_error_result = BriefExecutionResult(
        thread_id="t-intake-err",
        interrupted=False,
        interrupt_payload=None,
        state={
            "current_stage": "intake",
            "run_status": "failed",
            "is_fatal_error": True,
            "api_requests_made": 0,
            "errors": ["Invalid hiring request"],
        },
        market_brief=None,
        brief_json=None,
        brief_markdown=None,
    )
    runner_intake = FakeRunner(next_start_result=intake_error_result)
    _patch_runner(monkeypatch, runner_intake)
    at_intake = AppTest.from_file(APP_FILE).run()
    at_intake.sidebar.text_input(key="ui_access_code_input").set_value("joveo-demo-123")
    at_intake.text_input(key="intake_role").set_value("Data Analyst")
    at_intake.text_input(key="intake_location").set_value("Bangalore")
    at_intake.form_submit_button[0].click().run()
    assert at_intake.session_state["ui_run_status"] == "failed"
    assert at_intake.session_state["ui_session_live_runs"] == 0
    assert ui_app.get_process_live_runs() == 0

    # 3. Unexpected exception inside start_run retains process slot and increments session runs.
    class _ExplodingStartRunner(FakeRunner):
        def start_run(self, **kwargs: Any) -> BriefExecutionResult:
            self.start_calls.append(kwargs)
            raise RuntimeError("Downstream failure after API dispatch")

    _patch_runner(monkeypatch, _ExplodingStartRunner())
    at_boom = AppTest.from_file(APP_FILE).run()
    at_boom.sidebar.text_input(key="ui_access_code_input").set_value("joveo-demo-123")
    at_boom.text_input(key="intake_role").set_value("Data Analyst")
    at_boom.text_input(key="intake_location").set_value("Bangalore")
    at_boom.form_submit_button[0].click().run()
    assert at_boom.session_state["ui_run_status"] == "failed"
    assert at_boom.session_state["ui_session_live_runs"] == 1
    assert ui_app.get_process_live_runs() == 1

    # Next session is now blocked by retained process-local slot.
    at_next = AppTest.from_file(APP_FILE).run()
    at_next.sidebar.text_input(key="ui_access_code_input").set_value("joveo-demo-123")
    at_next.text_input(key="intake_role").set_value("Data Analyst")
    at_next.text_input(key="intake_location").set_value("Bangalore")
    at_next.form_submit_button[0].click().run()
    assert any("Instance live-run limit" in m.value for m in at_next.markdown)

    ui_app.reset_process_live_run_counter()


def test_quota_accounting_resume_exception_and_kill_switch_on_resume(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ui_app.reset_process_live_run_counter()
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("APP_ACCESS_CODE", "joveo-demo-123")
    monkeypatch.setenv("LIVE_API_ENABLED", "true")
    monkeypatch.setenv("MAX_LIVE_RUNS_PER_SESSION", "2")
    monkeypatch.setenv("MAX_LIVE_RUNS_TOTAL", "1")

    # 1. LIVE_API_ENABLED toggled to false mid-interrupt blocks approve resume, still allows cancel.
    cancelled_result = BriefExecutionResult(
        thread_id="t-plan",
        interrupted=False,
        interrupt_payload=None,
        state={"run_status": "cancelled", "api_requests_made": 0},
        market_brief=None,
        brief_json=None,
        brief_markdown=None,
    )
    runner_pause = FakeRunner(
        next_start_result=_plan_approval_interrupt_result(),
        next_resume_result=cancelled_result,
    )
    _patch_runner(monkeypatch, runner_pause)
    at = AppTest.from_file(APP_FILE).run()
    at.sidebar.text_input(key="ui_access_code_input").set_value("joveo-demo-123")
    at.text_input(key="intake_role").set_value("Rust Developer")
    at.text_input(key="intake_location").set_value("Bangalore")
    at.form_submit_button[0].click().run()
    assert ui_app.get_process_live_runs() == 0

    runner_pause.snapshot_next = ("search_approval",)
    runner_pause.snapshot_values = {"role": "Rust Developer", "location": "Bangalore"}
    monkeypatch.setenv("LIVE_API_ENABLED", "false")

    approve_btn = next(
        btn for btn in at.form_submit_button if btn.label == "Approve & Fetch Postings"
    )
    approve_btn.click().run()
    assert len(runner_pause.resume_calls) == 0
    assert any("LIVE_API_ENABLED=false" in m.value for m in at.markdown)

    cancel_btn = next(
        btn
        for btn in at.form_submit_button
        if btn.label == "Cancel Search (Spend 0 Adzuna Calls)"
    )
    cancel_btn.click().run()
    assert len(runner_pause.resume_calls) == 1
    assert at.session_state["ui_run_status"] == "cancelled"
    assert ui_app.get_process_live_runs() == 0

    # 2. Unexpected exception during approve resume retains process slot and increments session=1.
    class _ExplodingResumeRunner(FakeRunner):
        def resume_run(self, **kwargs: Any) -> BriefExecutionResult:
            self.resume_calls.append(kwargs)
            raise RuntimeError("Adzuna/LLM resume error mid-execution")

    monkeypatch.setenv("LIVE_API_ENABLED", "true")
    runner_boom = _ExplodingResumeRunner(next_start_result=_plan_approval_interrupt_result())
    _patch_runner(monkeypatch, runner_boom)
    at2 = AppTest.from_file(APP_FILE).run()
    at2.sidebar.text_input(key="ui_access_code_input").set_value("joveo-demo-123")
    at2.text_input(key="intake_role").set_value("Rust Developer")
    at2.text_input(key="intake_location").set_value("Bangalore")
    at2.form_submit_button[0].click().run()
    assert ui_app.get_process_live_runs() == 0

    runner_boom.snapshot_next = ("search_approval",)
    runner_boom.snapshot_values = {"role": "Rust Developer", "location": "Bangalore"}
    approve_btn2 = next(
        btn for btn in at2.form_submit_button if btn.label == "Approve & Fetch Postings"
    )
    approve_btn2.click().run()
    assert at2.session_state["ui_run_status"] == "failed"
    assert at2.session_state["ui_session_live_runs"] == 1
    assert ui_app.get_process_live_runs() == 1
    ui_app.reset_process_live_run_counter()
