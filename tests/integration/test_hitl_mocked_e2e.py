"""Offline end-to-end HITL pause/resume integration tests with mocked LLM and Adzuna."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from langchain_core.messages import AIMessage
from langgraph.types import Command
from pydantic import SecretStr
import pytest

from talent_scout.config.settings import Settings
from talent_scout.graph import (
    build_memory_checkpointer,
    build_thread_config,
    compile_graph,
    get_thread_state,
    invoke_with_thread,
    resume_clarification,
)
from talent_scout.prompts.brief_synthesis import MarketSummaryOutput
from talent_scout.schemas.brief import TalentMarketBrief
from talent_scout.schemas.skills import (
    BatchSkillExtraction,
    PostingSkillExtraction,
)
from talent_scout.schemas.state import create_initial_state
from talent_scout.services.evidence import assert_brief_evidence_integrity
from talent_scout.services.runner import TalentMarketScoutRunner, export_brief_artifacts
from talent_scout.tools import (
    ADZUNA_SEARCH_TOOL_NAME,
    AdzunaClient,
    create_adzuna_search_tool,
)


PROJECT_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_PATHS: dict[str, Path] = {
    "in": PROJECT_ROOT / "tests" / "fixtures" / "adzuna" / "in_data_analyst_bangalore.json",
    "us": PROJECT_ROOT / "tests" / "fixtures" / "adzuna" / "us_software_engineer_austin.json",
}


def make_test_settings() -> Settings:
    """Create isolated settings without reading .env files."""
    return Settings(
        adzuna_app_id=SecretStr("test-adzuna-app-id"),
        adzuna_app_key=SecretStr("test-adzuna-app-key"),
        gemini_api_key=SecretStr("test-gemini-api-key"),
        gemini_model="gemini-2.5-flash",
    )


@dataclass
class _MockHttpResponse:
    status_code: int
    payload: dict[str, Any]
    text: str = ""

    def json(self) -> dict[str, Any]:
        return self.payload


@dataclass
class MockAdzunaHttpGet:
    """Deterministic offline HTTP transport returning cached Adzuna fixtures."""

    fixture_paths: dict[str, Path] = field(default_factory=lambda: dict(FIXTURE_PATHS))
    calls: list[dict[str, Any]] = field(default_factory=list)

    @property
    def call_count(self) -> int:
        return len(self.calls)

    def __call__(self, url: str, params: dict[str, Any] | None = None, **kwargs: Any) -> _MockHttpResponse:
        parsed = urlparse(url)
        path_parts = [part for part in parsed.path.split("/") if part]
        country = "us"
        if "jobs" in path_parts:
            idx = path_parts.index("jobs")
            if idx + 1 < len(path_parts):
                country = path_parts[idx + 1].lower()

        query_params = dict(params or {})
        if parsed.query:
            for key, values in parse_qs(parsed.query).items():
                if key not in query_params and values:
                    query_params[key] = values[0]

        self.calls.append({"url": url, "country": country, "params": query_params})
        fixture_path = self.fixture_paths.get(country, self.fixture_paths["us"])
        payload = json.loads(fixture_path.read_text(encoding="utf-8"))
        return _MockHttpResponse(status_code=200, payload=payload)


def _parse_prompt_fields(prompt_text: str) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for line in prompt_text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("- ") or ":" not in stripped:
            continue
        key, value = stripped[2:].split(":", 1)
        parsed[key.strip()] = value.strip()
    return parsed


@dataclass
class FakeBoundToolCallingModel:
    """Offline mock for Gemini tool-calling bound_model."""

    calls: list[dict[str, Any]] = field(default_factory=list)

    @property
    def call_count(self) -> int:
        return len(self.calls)

    def invoke(self, messages: list[Any], **kwargs: Any) -> AIMessage:
        content = ""
        if messages:
            last_msg = messages[-1]
            content = str(getattr(last_msg, "content", last_msg))
        fields = _parse_prompt_fields(content)

        max_days_raw = fields.get("max_days_old", "omit")
        args: dict[str, Any] = {
            "country_code": fields.get("country_code", "us"),
            "primary_query": fields.get("primary_query", "Software Engineer"),
            "location_filter": fields.get("location_filter", "Austin, TX"),
            "results_per_page": int(fields.get("results_per_page", "50")),
            "page": int(fields.get("page", "1")),
            "retrieval_key": fields.get("retrieval_key", "default-key"),
        }
        if max_days_raw != "omit":
            args["max_days_old"] = int(max_days_raw)

        call_id = f"call_adzuna_{len(self.calls) + 1}"
        self.calls.append({"fields": fields, "args": args, "call_id": call_id})
        return AIMessage(
            content="",
            tool_calls=[
                {
                    "name": ADZUNA_SEARCH_TOOL_NAME,
                    "args": args,
                    "id": call_id,
                    "type": "tool_call",
                }
            ],
        )


class _FakeSkillStructuredRunnable:
    def __init__(self, parent: FakeSkillExtractorLLM) -> None:
        self._parent = parent

    def invoke(self, messages: list[Any], **kwargs: Any) -> dict[str, Any]:
        payload_msg = messages[1] if len(messages) > 1 else messages[-1]
        text = str(getattr(payload_msg, "content", payload_msg))
        raw_json = text.split(":\n", 1)[1] if ":\n" in text else text
        rows = json.loads(raw_json)

        items: list[PostingSkillExtraction] = []
        for idx, row in enumerate(rows):
            title_lower = str(row.get("title", "")).lower()
            if "analyst" in title_lower or "analytics" in title_lower:
                skills = ["SQL", "Python", "Tableau"] if idx % 2 == 0 else ["SQL", "Excel", "Power BI"]
            else:
                skills = ["Python", "AWS", "Docker"] if idx % 2 == 0 else ["Python", "SQL", "Kubernetes"]
            items.append(
                PostingSkillExtraction(
                    posting_id=str(row["posting_id"]),
                    raw_skills=skills,
                    extraction_status="ok",
                )
            )

        parsed = BatchSkillExtraction(items=items)
        self._parent.calls.append({"posting_count": len(rows)})
        return {
            "raw": AIMessage(content="ok"),
            "parsed": parsed,
            "parsing_error": None,
        }


@dataclass
class FakeSkillExtractorLLM:
    """Offline structured-output mock for per-posting skill extraction."""

    calls: list[dict[str, Any]] = field(default_factory=list)

    @property
    def call_count(self) -> int:
        return len(self.calls)

    def with_structured_output(self, schema: Any, *, include_raw: bool = True, **kwargs: Any) -> _FakeSkillStructuredRunnable:
        assert schema is BatchSkillExtraction
        assert include_raw is True
        return _FakeSkillStructuredRunnable(self)


class _FakeSummaryStructuredRunnable:
    def __init__(self, parent: FakeBriefSummaryLLM) -> None:
        self._parent = parent

    def invoke(self, messages: list[Any], **kwargs: Any) -> dict[str, Any]:
        self._parent.calls.append({"message_count": len(messages)})
        parsed = MarketSummaryOutput(
            summary=(
                "Analysed deduplicated job postings show consistent employer demand and "
                "clear technical skill clustering across the target market. Verified "
                "compensation statistics and confidence tags reflect observed evidence."
            )
        )
        return {
            "raw": AIMessage(content="ok"),
            "parsed": parsed,
            "parsing_error": None,
        }


@dataclass
class FakeBriefSummaryLLM:
    """Offline structured-output mock for executive market summary generation."""

    calls: list[dict[str, Any]] = field(default_factory=list)

    @property
    def call_count(self) -> int:
        return len(self.calls)

    def with_structured_output(self, schema: Any, *, include_raw: bool = True, **kwargs: Any) -> _FakeSummaryStructuredRunnable:
        assert schema is MarketSummaryOutput
        assert include_raw is True
        return _FakeSummaryStructuredRunnable(self)


@dataclass
class MockGraphHarness:
    """Reusable wired mock boundary bundle for compiled graph and runner E2E tests."""

    settings: Settings
    http_get: MockAdzunaHttpGet
    bound_model: FakeBoundToolCallingModel
    skill_extractor_llm: FakeSkillExtractorLLM
    brief_generator_llm: FakeBriefSummaryLLM
    checkpointer: MemorySaver
    compiled_graph: Any
    runner: TalentMarketScoutRunner

    def assert_zero_mock_calls(self) -> None:
        assert self.bound_model.call_count == 0
        assert self.http_get.call_count == 0
        assert self.skill_extractor_llm.call_count == 0
        assert self.brief_generator_llm.call_count == 0

    def assert_single_execution_calls(self) -> None:
        assert self.bound_model.call_count == 1
        assert self.http_get.call_count == 1
        assert self.skill_extractor_llm.call_count == 1
        assert self.brief_generator_llm.call_count == 1


def build_mock_harness() -> MockGraphHarness:
    """Assemble the real compiled graph and runner with offline mocks."""
    settings = make_test_settings()
    http_get = MockAdzunaHttpGet()
    adzuna_client = AdzunaClient(settings=settings, http_get=http_get)
    adzuna_tool = create_adzuna_search_tool(client=adzuna_client)
    bound_model = FakeBoundToolCallingModel()
    skill_extractor_llm = FakeSkillExtractorLLM()
    brief_generator_llm = FakeBriefSummaryLLM()
    checkpointer = build_memory_checkpointer()

    compiled_graph = compile_graph(
        checkpointer=checkpointer,
        bound_model=bound_model,
        adzuna_tool=adzuna_tool,
        skill_extractor_llm=skill_extractor_llm,
        brief_generator_llm=brief_generator_llm,
    )
    runner = TalentMarketScoutRunner(
        checkpointer=checkpointer,
        bound_model=bound_model,
        adzuna_tool=adzuna_tool,
        skill_extractor_llm=skill_extractor_llm,
        brief_generator_llm=brief_generator_llm,
    )
    return MockGraphHarness(
        settings=settings,
        http_get=http_get,
        bound_model=bound_model,
        skill_extractor_llm=skill_extractor_llm,
        brief_generator_llm=brief_generator_llm,
        checkpointer=checkpointer,
        compiled_graph=compiled_graph,
        runner=runner,
    )


def _count_verified_disclosed(filtered_postings: list[Any]) -> int:
    count = 0
    for posting in filtered_postings:
        salary_is_predicted = (
            posting.get("salary_is_predicted")
            if isinstance(posting, dict)
            else getattr(posting, "salary_is_predicted", None)
        )
        salary_period = (
            posting.get("salary_period")
            if isinstance(posting, dict)
            else getattr(posting, "salary_period", None)
        )
        salary_min = (
            posting.get("salary_min")
            if isinstance(posting, dict)
            else getattr(posting, "salary_min", None)
        )
        salary_max = (
            posting.get("salary_max")
            if isinstance(posting, dict)
            else getattr(posting, "salary_max", None)
        )
        if (
            salary_is_predicted is False
            and salary_period != "unknown"
            and salary_min is not None
            and salary_max is not None
        ):
            count += 1
    return count


def test_scenario_a_clear_request_direct_execution(tmp_path: Path) -> None:
    """Clear request skips clarification and completes in one mocked pass."""
    harness = build_mock_harness()
    thread_id = "hitl-e2e-clear-bangalore"

    raw_request = {"role": "Data Analyst", "location": "Bangalore", "currency": "INR"}
    result = harness.runner.start_run(
        thread_id=thread_id,
        raw_request=raw_request,
    )

    assert result.interrupted is False
    assert isinstance(result.market_brief, TalentMarketBrief)
    harness.assert_single_execution_calls()

    snapshot = harness.runner.inspect_state(thread_id=thread_id)
    assert snapshot.next == ()
    assert snapshot.values["clarification_round_count"] == 0
    assert snapshot.values["clarification_questions"] == []
    assert snapshot.values["clarification_answers"] == {}
    assert snapshot.values["effective_role"] == "Data Analyst"
    assert snapshot.values["effective_location"] == "Bangalore"

    brief = result.market_brief
    assert brief.run_notes.questions_asked == []
    assert brief.run_notes.user_answers == {}
    assert "Adzuna" in brief.run_notes.data_source_attribution
    assert brief.demand_and_volume.analysed_postings_count > 0

    filtered_postings = snapshot.values["filtered_postings"]
    assert_brief_evidence_integrity(
        brief,
        filtered_postings,
        verified_disclosed_salary_count=_count_verified_disclosed(filtered_postings),
    )

    json_path, md_path = export_brief_artifacts(result, tmp_path)
    assert json_path.exists()
    assert md_path.exists()

    parsed_brief = TalentMarketBrief.model_validate_json(json_path.read_text(encoding="utf-8"))
    assert parsed_brief.role == brief.role
    assert parsed_brief.location == brief.location
    assert parsed_brief.hiring_outlook == brief.hiring_outlook

    markdown_text = md_path.read_text(encoding="utf-8")
    assert "Data Analyst" in markdown_text
    assert "Bangalore" in markdown_text
    assert "Adzuna" in markdown_text


def test_scenario_b_ambiguous_request_pause_and_command_resume() -> None:
    """Ambiguous request pauses at clarification with zero calls, then resumes cleanly via Command."""
    harness = build_mock_harness()
    thread_id = "hitl-e2e-ambiguous-texas"

    raw_request = {"role": "Engineer", "location": "Texas", "currency": "USD"}
    paused_state = invoke_with_thread(
        harness.compiled_graph,
        create_initial_state({"raw_request": raw_request}),
        thread_id=thread_id,
    )

    harness.assert_zero_mock_calls()
    snapshot = get_thread_state(harness.compiled_graph, thread_id=thread_id)
    assert snapshot.next == ("clarification",)
    assert snapshot.values["role"] == "Engineer"
    assert snapshot.values["location"] == "Texas"
    assert snapshot.values["raw_request"] == raw_request
    assert snapshot.values["clarification_round_count"] == 0
    assert paused_state["clarification_questions"]

    interrupt_payload = snapshot.tasks[0].interrupts[0].value
    assert interrupt_payload["interrupt_type"] == "clarification_required"
    assert interrupt_payload["clarification_required"] is True
    assert len(interrupt_payload["questions"]) == 3

    final_state = harness.compiled_graph.invoke(
        Command(resume=["Software Engineer", "Austin, TX", "Senior"]),
        config=build_thread_config(thread_id),
    )

    harness.assert_single_execution_calls()

    final_snapshot = get_thread_state(harness.compiled_graph, thread_id=thread_id)
    assert final_snapshot.next == ()
    assert final_state["run_status"] == "completed"
    assert final_state["role"] == "Engineer"
    assert final_state["location"] == "Texas"
    assert final_state["raw_request"] == raw_request
    assert final_state["effective_role"] == "Software Engineer"
    assert final_state["effective_location"] == "Austin, TX"
    assert final_state["seniority"] == "Senior"
    assert final_state["clarification_round_count"] == 1
    assert len(final_state["clarification_answers"]) == 3

    brief = final_state["market_brief"]
    assert isinstance(brief, TalentMarketBrief)
    assert len(brief.run_notes.questions_asked) == 3
    assert set(brief.run_notes.user_answers.values()) == {"Software Engineer", "Austin, TX", "Senior"}
    assert len(brief.run_notes.assumptions) == len(set(brief.run_notes.assumptions))
    assert len(final_state["clarification_assumptions"]) == len(set(final_state["clarification_assumptions"]))
    serialized_notes = [json.dumps(note, sort_keys=True, default=str) for note in final_state["run_notes"]]
    assert len(serialized_notes) == len(set(serialized_notes))
    assert any("[clarification_d07]" in item for item in brief.run_notes.assumptions)

    filtered_postings = final_state["filtered_postings"]
    assert_brief_evidence_integrity(
        brief,
        filtered_postings,
        verified_disclosed_salary_count=_count_verified_disclosed(filtered_postings),
    )


def test_scenario_c_mixed_and_vague_answers_preserve_bounds_and_assumptions() -> None:
    """Mixed meaningful and vague answers preserve original scope and record deterministic assumptions."""
    harness = build_mock_harness()
    thread_id = "hitl-e2e-vague-texas"

    paused = harness.runner.start_run(
        thread_id=thread_id,
        raw_request={"role": "Engineer", "location": "Texas", "currency": "USD"},
    )
    assert paused.interrupted is True
    assert paused.interrupt_payload is not None
    assert len(paused.interrupt_payload["questions"]) == 3
    harness.assert_zero_mock_calls()

    resumed = harness.runner.resume_run(
        thread_id=thread_id,
        resume_payload=["Software Engineer", "I don't know", "No preference"],
    )

    assert resumed.interrupted is False
    assert isinstance(resumed.market_brief, TalentMarketBrief)
    harness.assert_single_execution_calls()

    snapshot = harness.runner.inspect_state(thread_id=thread_id)
    assert snapshot.next == ()
    assert snapshot.values["clarification_round_count"] == 1
    assert snapshot.values["effective_role"] == "Software Engineer"
    assert snapshot.values["effective_location"] == "Texas"
    assert snapshot.values["seniority"] is None

    assumptions_text = "\n".join(resumed.market_brief.run_notes.assumptions)
    assert "[system_assumption]" in assumptions_text
    assert "[clarification_d07]" in assumptions_text

    filtered_postings = snapshot.values["filtered_postings"]
    assert_brief_evidence_integrity(
        resumed.market_brief,
        filtered_postings,
        verified_disclosed_salary_count=_count_verified_disclosed(filtered_postings),
    )


def test_scenario_d_resume_safety_and_thread_isolation() -> None:
    """Validate wrong-thread rejection, malformed Command safety, completed-thread guard, and thread isolation."""
    harness = build_mock_harness()

    # 1. Wrong-thread rejection
    with pytest.raises(ValueError):
        resume_clarification(
            harness.compiled_graph,
            ["Software Engineer", "Austin, TX", "Senior"],
            thread_id="missing-thread-id",
        )
    harness.assert_zero_mock_calls()

    # 2a. Raw malformed direct Command(resume=...) raises, records task error, and blocks same-thread recovery
    malformed_tid = "hitl-e2e-malformed-resume"
    invoke_with_thread(
        harness.compiled_graph,
        create_initial_state({"raw_request": {"role": "Engineer", "location": "Texas", "currency": "USD"}}),
        thread_id=malformed_tid,
    )
    harness.assert_zero_mock_calls()

    with pytest.raises(ValueError, match="unexpected_key"):
        harness.compiled_graph.invoke(
            Command(resume={"unexpected_key": 123}),
            config=build_thread_config(malformed_tid),
        )

    preserved = get_thread_state(harness.compiled_graph, thread_id=malformed_tid)
    assert preserved.next == ("clarification",)
    assert preserved.values["clarification_round_count"] == 0
    assert preserved.tasks[0].error is not None
    assert "unexpected_key" in preserved.tasks[0].error
    harness.assert_zero_mock_calls()

    with pytest.raises(ValueError, match="unexpected_key"):
        resume_clarification(
            harness.compiled_graph,
            ["Software Engineer", "Austin, TX", "Senior"],
            thread_id=malformed_tid,
        )
    harness.assert_zero_mock_calls()

    # 2b. Validated helper path fails before checkpoint mutation and recovers on the same thread
    helper_malformed_tid = "hitl-e2e-helper-malformed-resume"
    invoke_with_thread(
        harness.compiled_graph,
        create_initial_state({"raw_request": {"role": "Engineer", "location": "Texas", "currency": "USD"}}),
        thread_id=helper_malformed_tid,
    )
    harness.assert_zero_mock_calls()

    with pytest.raises(ValueError, match="unexpected_key"):
        resume_clarification(
            harness.compiled_graph,
            {"unexpected_key": 123},
            thread_id=helper_malformed_tid,
        )

    helper_preserved = get_thread_state(harness.compiled_graph, thread_id=helper_malformed_tid)
    assert helper_preserved.next == ("clarification",)
    assert helper_preserved.values["clarification_round_count"] == 0
    assert helper_preserved.tasks[0].error is None
    harness.assert_zero_mock_calls()

    recovered_state = resume_clarification(
        harness.compiled_graph,
        ["Software Engineer", "Austin, TX", "Senior"],
        thread_id=helper_malformed_tid,
    )
    assert recovered_state["run_status"] == "completed"
    harness.assert_single_execution_calls()
    recovered_brief = recovered_state["market_brief"]
    assert isinstance(recovered_brief, TalentMarketBrief)
    recovered_postings = recovered_state["filtered_postings"]
    assert_brief_evidence_integrity(
        recovered_brief,
        recovered_postings,
        verified_disclosed_salary_count=_count_verified_disclosed(recovered_postings),
    )

    # 3. Completed-thread resume rejection via resume_clarification()
    completed_tid = "hitl-e2e-completed-thread"
    invoke_with_thread(
        harness.compiled_graph,
        create_initial_state({"raw_request": {"role": "Engineer", "location": "Texas", "currency": "USD"}}),
        thread_id=completed_tid,
    )
    completed_state = resume_clarification(
        harness.compiled_graph,
        ["Software Engineer", "Austin, TX", "Senior"],
        thread_id=completed_tid,
    )
    assert completed_state["run_status"] == "completed"
    assert harness.bound_model.call_count == 2
    assert harness.http_get.call_count == 2

    with pytest.raises(ValueError):
        resume_clarification(
            harness.compiled_graph,
            ["Data Analyst", "Bangalore", "Mid"],
            thread_id=completed_tid,
        )
    assert harness.bound_model.call_count == 2
    assert harness.http_get.call_count == 2
    assert harness.skill_extractor_llm.call_count == 2
    assert harness.brief_generator_llm.call_count == 2

    # 4. Concurrent paused threads remain isolated under shared MemorySaver
    tid_us = "hitl-e2e-concurrent-us"
    tid_in = "hitl-e2e-concurrent-in"

    invoke_with_thread(
        harness.compiled_graph,
        create_initial_state({"raw_request": {"role": "Engineer", "location": "Texas", "currency": "USD"}}),
        thread_id=tid_us,
    )
    invoke_with_thread(
        harness.compiled_graph,
        create_initial_state({"raw_request": {"role": "Analyst", "location": "India", "currency": "INR"}}),
        thread_id=tid_in,
    )
    assert harness.bound_model.call_count == 2
    assert harness.http_get.call_count == 2

    snap_us_paused = get_thread_state(harness.compiled_graph, thread_id=tid_us)
    snap_in_paused = get_thread_state(harness.compiled_graph, thread_id=tid_in)
    assert snap_us_paused.next == ("clarification",)
    assert snap_in_paused.next == ("clarification",)
    assert snap_us_paused.values["role"] == "Engineer"
    assert snap_in_paused.values["role"] == "Analyst"

    # Resume thread IN first; verify thread US stays paused and untouched
    resumed_in = resume_clarification(
        harness.compiled_graph,
        ["Data Analyst", "Bangalore", "Mid"],
        thread_id=tid_in,
    )
    assert resumed_in["run_status"] == "completed"
    assert resumed_in["effective_role"] == "Data Analyst"
    assert resumed_in["effective_location"] == "Bangalore"

    snap_us_still_paused = get_thread_state(harness.compiled_graph, thread_id=tid_us)
    assert snap_us_still_paused.next == ("clarification",)
    assert snap_us_still_paused.values["role"] == "Engineer"
    assert snap_us_still_paused.values["location"] == "Texas"
    assert snap_us_still_paused.values["clarification_round_count"] == 0

    # Resume thread US second; verify exact single execution per completed thread
    resumed_us = resume_clarification(
        harness.compiled_graph,
        ["Software Engineer", "Austin, TX", "Senior"],
        thread_id=tid_us,
    )
    assert resumed_us["run_status"] == "completed"
    assert resumed_us["effective_role"] == "Software Engineer"
    assert resumed_us["effective_location"] == "Austin, TX"

    snap_in_final = get_thread_state(harness.compiled_graph, thread_id=tid_in)
    assert snap_in_final.values["effective_role"] == "Data Analyst"
    assert snap_in_final.values["effective_location"] == "Bangalore"

    # Total calls across the entire test: 1 (helper_malformed_tid) + 1 (completed_tid) + 1 (tid_in) + 1 (tid_us) = 4
    assert harness.bound_model.call_count == 4
    assert harness.http_get.call_count == 4
    assert harness.skill_extractor_llm.call_count == 4
    assert harness.brief_generator_llm.call_count == 4
