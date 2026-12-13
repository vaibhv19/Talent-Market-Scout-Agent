"""End-to-end Phase 6 integration tests covering Tasks 49-56 with MemorySaver & mocked LLMs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from talent_scout.prompts.brief_synthesis import MarketSummaryOutput
from talent_scout.schemas.brief import INSUFFICIENT_DISCLOSED_SALARY_TEXT
from talent_scout.schemas.skills import BatchSkillExtraction, PostingSkillExtraction
from talent_scout.services.runner import TalentMarketScoutRunner, export_brief_artifacts

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ADZUNA_CACHE = PROJECT_ROOT / "tests" / "fixtures" / "adzuna"


class _FakeSkillModel:
    def with_structured_output(self, schema: Any, *, include_raw: bool = False) -> Any:
        assert schema is BatchSkillExtraction
        assert include_raw is True

        class _Runner:
            def invoke(self, messages: list[Any]) -> dict[str, Any]:
                rows = json.loads(messages[1].content.split(":\n", 1)[1])
                items = [
                    PostingSkillExtraction(
                        posting_id=row["posting_id"],
                        raw_skills=["Python", "powerbi", "SQL", "Communication", "TF"],
                        extraction_status="ok",
                    )
                    for row in rows
                ]
                return {"raw": None, "parsed": BatchSkillExtraction(items=items), "parsing_error": None}

        return _Runner()


class _FakeSummaryModel:
    def __init__(self, summary_text: str | None = None, *, fail: bool = False) -> None:
        self._text = summary_text
        self._fail = fail

    def with_structured_output(self, schema: Any, *, include_raw: bool = False) -> Any:
        assert schema is MarketSummaryOutput
        assert include_raw is True
        text = self._text
        fail = self._fail

        class _Runner:
            def invoke(self, _messages: list[Any]) -> dict[str, Any]:
                if fail:
                    return {"raw": "bad", "parsed": None, "parsing_error": ValueError("malformed JSON")}
                return {
                    "raw": None,
                    "parsed": MarketSummaryOutput(summary=text or ""),
                    "parsing_error": None,
                }

        return _Runner()


def test_end_to_end_clear_request_with_disclosed_and_predicted_mix_and_artifact_export(
    tmp_path: Path,
) -> None:
    def _mock_fetcher(_state: Any) -> dict[str, object]:
        postings = [
            {
                "posting_id": f"blore-{i}",
                "source": "adzuna",
                "title": "Data Analyst",
                "company": f"Bengaluru Analytics {i}",
                "location_display": "Bengaluru, India",
                "description": f"Need SQL, Python, PowerBI, and Communication ({i})",
                "description_truncated": False,
                "salary_min": 800000 + i * 20000,
                "salary_max": 1200000 + i * 20000,
                "salary_is_predicted": i > 12,  # 12 disclosed, 4 predicted (25.0% <= 25%)
                "inferred_currency": "INR",
                "salary_period": "annual",
                "redirect_url": f"https://www.adzuna.in/details/blore-{i}",
                "created_at": "2026-12-10T09:00:00+00:00",
            }
            for i in range(1, 17)
        ]
        return {
            "current_stage": "job_fetcher",
            "api_total_count": 634,
            "api_requests_made": 1,
            "raw_retrieval_batches": {"r0_data_analyst_bengaluru": postings},
        }

    summary_llm = _FakeSummaryModel(
        "Research across 16 unique Data Analyst postings in Bengaluru shows steady employer hiring. "
        "Employer-disclosed INR pay centers on verified closed-range postings while SQL leads skill demand."
    )
    runner = TalentMarketScoutRunner(
        job_fetcher=_mock_fetcher,
        skill_extractor_llm=_FakeSkillModel(),
        brief_generator_llm=summary_llm,
    )

    result = runner.start_run(
        thread_id="e2e-clear-1",
        raw_request={"role": "Data Analyst", "location": "Bengaluru", "currency": "INR"},
    )
    assert result.interrupted is False
    assert result.market_brief is not None
    brief = result.market_brief
    assert brief.overall_confidence == "MEDIUM"
    assert brief.demand_and_volume.analysed_postings_count == 16
    assert brief.demand_and_volume.api_total_count == 634
    assert brief.compensation.disclosed_salary_count == 12
    assert brief.compensation.predicted_salary_count == 4
    assert "INR" in brief.recommendations.recommended_salary_band
    assert brief.recommendations.suggested_job_title == "Data Analyst"
    assert set(brief.recommendations.skills_to_emphasize) == {"SQL", "Python", "Power BI"}
    assert "Communication" not in brief.recommendations.skills_to_emphasize
    assert any(s.skill_name == "Communication" for s in brief.soft_skills)
    assert all(
        ref.posting_id.startswith("blore-") and ref.redirect_url == f"https://www.adzuna.in/details/{ref.posting_id}"
        for ins in brief.insights
        for ref in ins.evidence_references
    )
    assert "Adzuna Jobs API" in brief.run_notes.data_source_attribution

    json_path, md_path = export_brief_artifacts(result, tmp_path)
    assert json.loads(json_path.read_text(encoding="utf-8"))["role"] == "Data Analyst"
    md_text = md_path.read_text(encoding="utf-8")
    assert "## A. Summary" in md_text
    assert "## H. Run Notes" in md_text


def test_end_to_end_hitl_clarification_resume_austin_predicted_heavy_and_malformed_summary() -> None:
    austin_payload = json.loads((ADZUNA_CACHE / "us_software_engineer_austin.json").read_text(encoding="utf-8"))
    # Re-use real cached Austin postings (92% predicted salaries, missing salary_period)
    raw_austin = austin_payload["results"][:20]
    from talent_scout.schemas.search import SearchPlan
    from talent_scout.tools.adzuna_client import parse_adzuna_search_response

    parsed_austin = parse_adzuna_search_response(
        {"count": austin_payload["count"], "results": raw_austin},
        plan=SearchPlan(primary_query="Software Engineer", country_code="us", location_filter="Austin, TX"),
        retrieval_key="r0_austin",
    )

    def _mock_austin_fetcher(_state: Any) -> dict[str, object]:
        return {
            "current_stage": "job_fetcher",
            "api_total_count": parsed_austin.api_total_count,
            "api_requests_made": 1,
            "raw_retrieval_batches": {"r0_austin": parsed_austin.postings},
        }

    runner = TalentMarketScoutRunner(
        job_fetcher=_mock_austin_fetcher,
        skill_extractor_llm=_FakeSkillModel(),
        brief_generator_llm=_FakeSummaryModel(fail=True),  # trigger deterministic summary fallback
    )

    paused = runner.start_run(
        thread_id="hitl-austin-1",
        raw_request={"role": "Engineer", "location": "Texas"},
    )
    assert paused.interrupted is True
    questions = paused.interrupt_payload["questions"]
    assert 1 <= len(questions) <= 3

    resumed = runner.resume_run(
        thread_id="hitl-austin-1",
        resume_payload={
            questions[0]: "Software Engineer",
            questions[1]: "Austin, TX",
            questions[2]: "Senior",
        },
    )
    assert resumed.interrupted is False
    brief = resumed.market_brief
    assert brief is not None
    assert brief.role == "Software Engineer"
    assert brief.location == "Austin, TX"
    assert brief.recommendations.suggested_job_title == "Software Engineer"
    assert brief.recommendations.recommended_salary_band == INSUFFICIENT_DISCLOSED_SALARY_TEXT
    assert brief.compensation.predicted_salary_count > 0
    assert brief.run_notes.questions_asked == questions
    assert brief.run_notes.user_answers[questions[0]] == "Software Engineer"
    assert any("[clarification_d07]" in a for a in brief.run_notes.assumptions)
    assert any("parsing_error" in lim for lim in brief.run_notes.data_limitations)


def test_end_to_end_degraded_zero_bypasses_analytics_yet_produces_valid_brief_and_renders() -> None:
    def _mock_zero_fetcher(_state: Any) -> dict[str, object]:
        return {
            "current_stage": "job_fetcher",
            "api_total_count": 0,
            "api_requests_made": 1,
            "raw_retrieval_batches": {"r0_zero": []},
        }

    runner = TalentMarketScoutRunner(
        job_fetcher=_mock_zero_fetcher,
        skill_extractor_llm=_FakeSkillModel(),
        brief_generator_llm=_FakeSummaryModel("Should never be used for 0 postings."),
    )
    outcome = runner.start_run(
        thread_id="zero-indore-1",
        raw_request={"role": "Rust Developer", "location": "Indore"},
    )
    assert outcome.interrupted is False
    assert outcome.state["run_status"] == "degraded_completed"
    brief = outcome.market_brief
    assert brief is not None
    assert brief.analysis_mode == "degraded_zero"
    assert brief.overall_confidence == "LOW"
    assert brief.hiring_outlook == "COMPETITIVE"
    assert brief.recommendations.recommended_salary_band == INSUFFICIENT_DISCLOSED_SALARY_TEXT
    assert brief.recommendations.skills_to_emphasize == []
    assert brief.skills == []
    assert brief.soft_skills == []
    assert brief.insights[0].supporting_postings_count == 0
    assert brief.insights[0].evidence_references == []
    assert outcome.brief_json is not None and outcome.brief_markdown is not None
    assert "Zero relevant job postings" in brief.summary
