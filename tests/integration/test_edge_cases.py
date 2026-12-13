"""Phase 7 edge-case integration and robustness tests (Tasks 57-63)."""

from __future__ import annotations

import json
from typing import Any

from talent_scout.prompts.brief_synthesis import MarketSummaryOutput
from talent_scout.schemas.skills import BatchSkillExtraction, PostingSkillExtraction
from talent_scout.services.batching import DEFAULT_EXTRACTION_BATCH_SIZE, MAX_UNBATCHED_POSTINGS
from talent_scout.services.evidence import assert_brief_evidence_integrity
from talent_scout.services.runner import TalentMarketScoutRunner
from talent_scout.services.skill_normalization import (
    count_normalized_skills,
    merge_skill_extraction_batches,
)


class _SummaryStubLLM:
    def __init__(self, text: str) -> None:
        self._text = text

    def with_structured_output(self, schema: Any, *, include_raw: bool = False) -> Any:
        assert schema is MarketSummaryOutput
        assert include_raw is True
        text = self._text

        class _Runnable:
            def invoke(self, _messages: list[Any]) -> dict[str, Any]:
                return {
                    "raw": None,
                    "parsed": MarketSummaryOutput(summary=text),
                    "parsing_error": None,
                }

        return _Runnable()


# ---------------------------------------------------------------------------
# Task 57 — More Than 200 Postings
# ---------------------------------------------------------------------------


def test_task57_end_to_end_over_200_postings_batched_extraction_merging_and_analytics() -> None:
    assert MAX_UNBATCHED_POSTINGS == 200
    assert DEFAULT_EXTRACTION_BATCH_SIZE == 50

    unique_count = 251  # 5 full batches of 50 + 1 partial batch of 1
    base_postings = [
        {
            "posting_id": f"bulk-{i:03d}",
            "source": "adzuna",
            "title": f"Data Analyst #{i}",
            "company": f"Employer {(i % 25) + 1}",
            "location_display": "Bengaluru, India",
            "description": "Python, SQL, and Power BI required.",
            "description_truncated": i <= 50,  # 50/251 truncated (~19.92%)
            "salary_min": 800000 + (i % 10) * 50000,
            "salary_max": 1200000 + (i % 10) * 50000,
            "salary_is_predicted": False,
            "inferred_currency": "INR",
            "salary_period": "annual",
            "redirect_url": f"https://www.adzuna.in/details/bulk-{i:03d}",
            "created_at": "2026-12-10T10:00:00+00:00",
        }
        for i in range(1, unique_count + 1)
    ]
    # Include 5 duplicates to confirm dedup + no duplicate IDs enter batching.
    raw_with_dups = [*base_postings, *base_postings[:5]]

    batch_sizes_seen: list[int] = []

    class _BatchTrackingSkillLLM:
        def with_structured_output(self, schema: Any, *, include_raw: bool = False) -> Any:
            assert schema is BatchSkillExtraction
            assert include_raw is True

            class _Runnable:
                def invoke(self, messages: list[Any]) -> dict[str, Any]:
                    rows = json.loads(messages[1].content.split(":\n", 1)[1])
                    batch_sizes_seen.append(len(rows))
                    items: list[PostingSkillExtraction] = []
                    for row in rows:
                        idx = int(row["posting_id"].split("-")[1])
                        # Vary variants across batches + ensure partial final batch (#251) contributes.
                        skills = ["SQL", "python3" if idx > 200 else "Python"]
                        if idx % 2 == 0 or idx == 251:
                            skills.append("powerbi" if idx > 150 else "Power BI")
                        items.append(
                            PostingSkillExtraction(
                                posting_id=row["posting_id"],
                                raw_skills=skills,
                                extraction_status="ok",
                            )
                        )
                    return {
                        "raw": None,
                        "parsed": BatchSkillExtraction(items=items),
                        "parsing_error": None,
                    }

            return _Runnable()

    def _mock_fetcher(_state: Any) -> dict[str, object]:
        return {
            "current_stage": "job_fetcher",
            "api_total_count": 256,
            "api_requests_made": 1,  # bounded retrieval preserved (D-04)
            "raw_retrieval_batches": {"r0_bulk": raw_with_dups},
        }

    runner = TalentMarketScoutRunner(
        job_fetcher=_mock_fetcher,
        skill_extractor_llm=_BatchTrackingSkillLLM(),
        brief_generator_llm=_SummaryStubLLM(
            "Analysis across 251 unique Data Analyst postings in Bengaluru highlights strong SQL and Python demand. "
            "Employer-disclosed INR closed-range compensation shows consistent market bands across employers."
        ),
    )

    result = runner.start_run(
        thread_id="task57-over-200",
        raw_request={"role": "Data Analyst", "location": "Bengaluru", "currency": "INR"},
    )
    assert result.interrupted is False
    assert result.market_brief is not None

    state = result.state
    assert state["api_requests_made"] == 1
    assert state["duplicates_removed_count"] == 5
    assert state["batch_mode_required"] is True
    assert state["skill_batches_total"] == 6
    assert state["skill_batches_completed"] == 6
    assert batch_sizes_seen == [50, 50, 50, 50, 50, 1]

    extracted_ids = [item.posting_id for item in state["extracted_posting_skills"]]
    assert len(extracted_ids) == 251
    assert len(set(extracted_ids)) == 251

    brief = result.market_brief
    assert brief.demand_and_volume.analysed_postings_count == 251
    assert brief.demand_and_volume.duplicates_removed_count == 5
    assert state["truncated_description_count"] == 50
    assert abs(float(state["truncated_description_pct"]) - round(50 / 251 * 100.0, 2)) < 0.05

    skills_by_name = {s.skill_name: s for s in brief.skills}
    assert skills_by_name["SQL"].posting_count == 251
    assert skills_by_name["Python"].posting_count == 251
    assert skills_by_name["Python"].merged_variants == ["Python", "python3"]
    # Even indices in 1..250 (125 postings) + #251 (partial final batch) = 126
    assert skills_by_name["Power BI"].posting_count == 126
    assert skills_by_name["Power BI"].merged_variants == ["Power BI", "powerbi"]

    assert brief.compensation.disclosed_salary_count == 251
    assert brief.compensation.median_salary is not None
    assert brief.overall_confidence == "HIGH"
    assert_brief_evidence_integrity(
        brief,
        state["filtered_postings"],
        verified_disclosed_salary_count=brief.compensation.disclosed_salary_count,
    )

    # Batch order independence: reversed batch processing merges identically.
    batches = [
        [
            PostingSkillExtraction(
                posting_id=f"bulk-{i:03d}",
                raw_skills=["SQL", "python3" if i > 200 else "Python"],
                extraction_status="ok",
            )
            for i in range(start, min(start + 50, unique_count + 1))
        ]
        for start in range(1, unique_count + 1, 50)
    ]
    forward_merged, _ = merge_skill_extraction_batches(batches)
    reversed_merged, _ = merge_skill_extraction_batches(list(reversed(batches)))
    forward_norm = count_normalized_skills(forward_merged, total_postings_analysed=unique_count)
    reversed_norm = count_normalized_skills(reversed_merged, total_postings_analysed=unique_count)
    assert forward_norm.skills == reversed_norm.skills
    assert forward_norm.variant_merges == reversed_norm.variant_merges


# ---------------------------------------------------------------------------
# Task 58 — Niche Role or Small Location
# ---------------------------------------------------------------------------


def test_task58_niche_role_small_city_broadening_preserves_intent_and_competitive_outlook() -> None:
    from langchain_core.messages import AIMessage
    from pydantic import SecretStr

    from talent_scout.config.settings import Settings
    from talent_scout.schemas.brief import INSUFFICIENT_DISCLOSED_SALARY_TEXT
    from talent_scout.tools import ADZUNA_SEARCH_TOOL_NAME, AdzunaClient, create_adzuna_search_tool

    class _EchoPlanModel:
        def invoke(self, messages: Any) -> AIMessage:
            text = str(messages[-1].content)
            vals = {}
            for line in text.splitlines():
                if line.strip().startswith("- ") and ": " in line:
                    k, v = line.strip()[2:].split(": ", 1)
                    vals[k.strip()] = v.strip()
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": ADZUNA_SEARCH_TOOL_NAME,
                        "args": {
                            "country_code": vals["country_code"],
                            "primary_query": vals["primary_query"],
                            "location_filter": vals["location_filter"],
                            "results_per_page": int(vals["results_per_page"]),
                            "max_days_old": None if vals["max_days_old"] == "omit" else int(vals["max_days_old"]),
                            "page": 1,
                            "retrieval_key": vals["retrieval_key"],
                        },
                        "id": f"call_{vals['retrieval_key']}",
                        "type": "tool_call",
                    }
                ],
            )

    calls: list[dict[str, Any]] = []

    def fake_get(url: str, *, params: dict[str, Any], timeout: float) -> Any:
        calls.append({"url": url, **params})
        idx = len(calls)
        payloads = {
            1: {
                "count": 1,
                "results": [
                    {
                        "id": "niche-1",
                        "title": "Embedded Rust Firmware Engineer",
                        "company": {"display_name": "Kochi Silicon"},
                        "location": {"display_name": "Kochi, Kerala"},
                        "description": "Rust and Embedded Systems firmware development.",
                        "redirect_url": "https://www.adzuna.in/details/niche-1",
                        "created": "2026-12-10T08:00:00Z",
                    }
                ],
            },
            2: {
                "count": 1,
                "results": [
                    {
                        "id": "niche-2",
                        "title": "Rust Systems Engineer",
                        "company": {"display_name": "Coastal Robotics"},
                        "location": {"display_name": "Kochi, Kerala"},
                        "description": "Low-level Rust systems software and RTOS.",
                        "redirect_url": "https://www.adzuna.in/details/niche-2",
                        "created": "2026-12-11T08:00:00Z",
                    }
                ],
            },
            3: {
                "count": 1,
                "results": [
                    {
                        "id": "niche-3",
                        "title": "Embedded Systems Engineer",
                        "company": {"display_name": "Kerala Micro"},
                        "location": {"display_name": "Thiruvananthapuram, Kerala"},
                        "description": "Embedded firmware in C++ and Rust.",
                        "redirect_url": "https://www.adzuna.in/details/niche-3",
                        "created": "2026-12-12T08:00:00Z",
                    }
                ],
            },
        }
        data = payloads[idx]

        class _Resp:
            status_code = 200
            reason = "OK"
            text = ""

            def json(self) -> Any:
                return data

        return _Resp()

    settings = Settings(
        adzuna_app_id=SecretStr("niche_id_1111"),
        adzuna_app_key=SecretStr("niche_key_2222"),
        gemini_api_key=SecretStr("niche_gem_3333"),
    )
    tool = create_adzuna_search_tool(client=AdzunaClient(settings=settings, http_get=fake_get))

    class _NicheSkillLLM:
        def with_structured_output(self, schema: Any, *, include_raw: bool = False) -> Any:
            class _Runnable:
                def invoke(self, messages: list[Any]) -> dict[str, Any]:
                    rows = json.loads(messages[1].content.split(":\n", 1)[1])
                    items = [
                        PostingSkillExtraction(
                            posting_id=row["posting_id"],
                            raw_skills=["Rust", "Embedded Systems"],
                            extraction_status="ok",
                        )
                        for row in rows
                    ]
                    return {"raw": None, "parsed": BatchSkillExtraction(items=items), "parsing_error": None}

            return _Runnable()

    runner = TalentMarketScoutRunner(
        bound_model=_EchoPlanModel(),
        adzuna_tool=tool,
        skill_extractor_llm=_NicheSkillLLM(),
        brief_generator_llm=_SummaryStubLLM(
            "Only 3 relevant postings were found for Embedded Rust Firmware Engineer near Kochi after two broadening retries. "
            "Small sample size and omitted salaries require directional caution."
        ),
    )

    result = runner.start_run(
        thread_id="task58-niche-kochi",
        raw_request={"role": "Embedded Rust Firmware Engineer", "location": "Kochi"},
    )
    assert result.interrupted is False
    assert result.market_brief is not None

    state = result.state
    assert len(calls) == 3  # Initial + Retry 1 synonym + Retry 2 parent/state
    assert calls[0]["what"] == "embedded rust firmware engineer"
    assert calls[0]["where"] == "Kochi"
    assert calls[1]["what"] == "rust systems engineer"
    assert calls[1]["where"] == "Kochi"
    assert calls[2]["what"] == "embedded systems engineer"
    assert calls[2]["where"] == "Kerala"
    assert all("/in/search/1" in c["url"] for c in calls)

    assert state["retry_count"] == 2
    assert state["analysis_mode"] == "degraded_sparse"
    assert state["degraded_mode"] is True

    brief = result.market_brief
    assert brief.role == "Embedded Rust Firmware Engineer"
    assert brief.location == "Kochi"
    assert brief.demand_and_volume.analysed_postings_count == 3
    assert brief.overall_confidence == "LOW"
    assert brief.hiring_outlook == "COMPETITIVE"
    assert "LOW confidence" in brief.hiring_outlook_justification
    assert brief.recommendations.recommended_salary_band == INSUFFICIENT_DISCLOSED_SALARY_TEXT
    assert len(brief.run_notes.search_expansions) == 3
    assert any("sparse" in lim.lower() or "insufficient" in lim.lower() or "broadening" in lim.lower() for lim in brief.run_notes.data_limitations)
    assert_brief_evidence_integrity(brief, state["filtered_postings"], verified_disclosed_salary_count=0)


def test_task58_role_without_safe_synonym_and_unlisted_location_fail_safely() -> None:
    fetch_calls = 0

    def _sparse_no_synonym_fetcher(_state: Any) -> dict[str, object]:
        nonlocal fetch_calls
        fetch_calls += 1
        return {
            "current_stage": "job_fetcher",
            "api_total_count": 2,
            "api_requests_made": 1,
            "raw_retrieval_batches": {
                "r0_qch": [
                    {
                        "posting_id": "qch-1",
                        "source": "adzuna",
                        "title": "Quantum Cryogenic Hardware Specialist",
                        "company": "Bhopal Quantum Lab",
                        "location_display": "Bhopal, Madhya Pradesh",
                        "description": "Cryogenic dilution refrigerators.",
                        "redirect_url": "https://www.adzuna.in/details/qch-1",
                    },
                    {
                        "posting_id": "qch-2",
                        "source": "adzuna",
                        "title": "Quantum Cryogenic Hardware Specialist",
                        "company": "MP Cryo",
                        "location_display": "Bhopal, Madhya Pradesh",
                        "description": "Superconducting resonators.",
                        "redirect_url": "https://www.adzuna.in/details/qch-2",
                    },
                ]
            },
        }

    runner = TalentMarketScoutRunner(
        job_fetcher=_sparse_no_synonym_fetcher,
        brief_generator_llm=_SummaryStubLLM(
            "Only 2 postings matched Quantum Cryogenic Hardware Specialist in Bhopal and no curated synonym exists. "
            "Treat demand signals cautiously due to narrow volume."
        ),
    )
    res_no_syn = runner.start_run(
        thread_id="task58-no-synonym",
        raw_request={"role": "Quantum Cryogenic Hardware Specialist", "location": "Bhopal"},
    )
    assert fetch_calls == 1  # No speculative role or Retry 2 substitution
    assert res_no_syn.market_brief is not None
    assert res_no_syn.state["retry_count"] == 0
    assert res_no_syn.state["analysis_mode"] == "degraded_sparse"
    assert res_no_syn.market_brief.overall_confidence == "LOW"
    assert res_no_syn.market_brief.hiring_outlook == "COMPETITIVE"

    # Unlisted small location halts safely in search_planner with 0 API calls.
    unlisted_calls = 0

    def _never_fetch(_state: Any) -> dict[str, object]:
        nonlocal unlisted_calls
        unlisted_calls += 1
        return {}

    unlisted_runner = TalentMarketScoutRunner(job_fetcher=_never_fetch)
    res_unlisted = unlisted_runner.start_run(
        thread_id="task58-unlisted-loc",
        raw_request={"role": "Data Analyst", "location": "Malgudi"},
    )
    assert unlisted_calls == 0
    assert res_unlisted.state["is_fatal_error"] is True
    assert res_unlisted.state["run_status"] == "failed"
    assert res_unlisted.market_brief is None


# ---------------------------------------------------------------------------
# Task 59 — Zero Results or Unsupported Country
# ---------------------------------------------------------------------------


def test_task59_supported_country_zero_results_end_to_end_and_node_safety() -> None:
    from pathlib import Path

    from langchain_core.messages import AIMessage
    from pydantic import SecretStr

    from talent_scout.config.settings import Settings
    from talent_scout.nodes.analytics import analytics_node
    from talent_scout.nodes.brief_generator import make_brief_generator_node
    from talent_scout.nodes.post_filter import post_filter_node
    from talent_scout.nodes.report_renderer import report_renderer_node
    from talent_scout.nodes.search_broadener import search_broadener_node
    from talent_scout.nodes.skill_extractor import make_skill_extractor_node
    from talent_scout.schemas.brief import INSUFFICIENT_DISCLOSED_SALARY_TEXT
    from talent_scout.schemas.state import create_initial_state
    from talent_scout.services.summary import count_sentences
    from talent_scout.tools import ADZUNA_SEARCH_TOOL_NAME, AdzunaClient, create_adzuna_search_tool

    cache_file = (
        Path(__file__).resolve().parents[2]
        / "tests"
        / "fixtures"
        / "adzuna"
        / "in_rust_developer_indore.json"
    )
    indore_zero = json.loads(cache_file.read_text(encoding="utf-8"))

    # Every downstream node handles 0 postings cleanly without crashing.
    zero_state = create_initial_state(
        {
            "role": "Rust Developer",
            "location": "Indore",
            "effective_role": "Rust Developer",
            "effective_location": "Indore",
            "analysis_mode": "degraded_zero",
            "degraded_mode": True,
            "api_requests_made": 3,
            "filtered_postings": [],
        }
    )
    assert post_filter_node(zero_state)["filtered_postings"] == []
    assert search_broadener_node({**zero_state, "retry_count": 2})["analysis_mode"] == "degraded_zero"  # type: ignore[arg-type]
    assert make_skill_extractor_node(object())(zero_state) == {"current_stage": "skill_extractor"}
    zero_analytics = analytics_node(zero_state)
    assert zero_analytics["overall_confidence"] == "LOW"
    assert zero_analytics["normalized_skill_counts"] == []
    zero_brief_out = make_brief_generator_node(None)({**zero_state, **zero_analytics})  # type: ignore[arg-type]
    assert report_renderer_node({**zero_state, **zero_brief_out})["run_status"] == "degraded_completed"  # type: ignore[arg-type]

    class _EchoModel:
        def invoke(self, messages: Any) -> AIMessage:
            text = str(messages[-1].content)
            vals = {}
            for line in text.splitlines():
                if line.strip().startswith("- ") and ": " in line:
                    k, v = line.strip()[2:].split(": ", 1)
                    vals[k.strip()] = v.strip()
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": ADZUNA_SEARCH_TOOL_NAME,
                        "args": {
                            "country_code": vals["country_code"],
                            "primary_query": vals["primary_query"],
                            "location_filter": vals["location_filter"],
                            "results_per_page": int(vals["results_per_page"]),
                            "max_days_old": None if vals["max_days_old"] == "omit" else int(vals["max_days_old"]),
                            "page": 1,
                            "retrieval_key": vals["retrieval_key"],
                        },
                        "id": f"call_{vals['retrieval_key']}",
                        "type": "tool_call",
                    }
                ],
            )

    def fake_get(*_a: Any, **_kw: Any) -> Any:
        class _Resp:
            status_code = 200
            reason = "OK"
            text = ""

            def json(self) -> Any:
                return indore_zero

        return _Resp()

    settings = Settings(
        adzuna_app_id=SecretStr("zero_id_1111"),
        adzuna_app_key=SecretStr("zero_key_2222"),
        gemini_api_key=SecretStr("zero_gem_3333"),
    )
    tool = create_adzuna_search_tool(client=AdzunaClient(settings=settings, http_get=fake_get))

    class _EmptySummaryModel:
        def with_structured_output(self, schema: Any, *, include_raw: bool = False) -> Any:
            class _Runnable:
                def invoke(self, _messages: list[Any]) -> dict[str, Any]:
                    # Force deterministic fallback summary in degraded_zero
                    return {"raw": "", "parsed": None, "parsing_error": ValueError("empty response")}

            return _Runnable()

    runner = TalentMarketScoutRunner(
        bound_model=_EchoModel(),
        adzuna_tool=tool,
        brief_generator_llm=_EmptySummaryModel(),
    )
    res = runner.start_run(
        thread_id="task59-indore-zero",
        raw_request={"role": "Rust Developer", "location": "Indore", "seniority": "Senior", "currency": "INR"},
    )
    assert res.interrupted is False
    assert res.market_brief is not None
    brief = res.market_brief
    assert brief.analysis_mode == "degraded_zero"
    assert res.state["run_status"] == "degraded_completed"
    assert brief.overall_confidence == "LOW"
    assert brief.demand_and_volume.analysed_postings_count == 0
    assert brief.demand_and_volume.top_employers == []
    assert brief.skills == []
    assert brief.soft_skills == []
    assert brief.compensation.median_salary is None
    assert brief.compensation.p25_salary is None
    assert brief.compensation.p75_salary is None
    assert brief.recommendations.recommended_salary_band == INSUFFICIENT_DISCLOSED_SALARY_TEXT
    assert brief.recommendations.skills_to_emphasize == []
    assert brief.hiring_outlook == "COMPETITIVE"
    assert "zero relevant postings" in brief.hiring_outlook_justification.lower()
    assert 2 <= count_sentences(brief.summary) <= 3
    assert len(brief.insights) == 1
    assert brief.insights[0].supporting_postings_count == 0
    assert brief.insights[0].evidence_references == []
    assert "adzuna" in brief.run_notes.data_source_attribution.lower()
    assert_brief_evidence_integrity(brief, [])

    assert res.brief_json is not None
    assert res.brief_markdown is not None
    parsed_json = json.loads(res.brief_json)
    assert "adzuna" in parsed_json["run_notes"]["data_source_attribution"].lower()
    assert "Adzuna" in res.brief_markdown


def test_task59_unsupported_country_and_unsupported_currency_rejected_safely() -> None:
    from pydantic import SecretStr, ValidationError

    from talent_scout.config.settings import Settings
    from talent_scout.schemas.search import SearchPlan
    from talent_scout.tools import AdzunaClient

    fetch_calls = 0

    def _never_called(_state: Any) -> dict[str, object]:
        nonlocal fetch_calls
        fetch_calls += 1
        return {}

    runner = TalentMarketScoutRunner(job_fetcher=_never_called)

    # Unsupported country with matching local currency -> rejected in search_planner before Adzuna.
    res_jp = runner.start_run(
        thread_id="task59-unsupported-japan",
        raw_request={"role": "Software Engineer", "location": "Tokyo, Japan", "currency": "JPY"},
    )
    assert fetch_calls == 0
    assert res_jp.state["is_fatal_error"] is True
    assert res_jp.state["run_status"] == "failed"
    assert res_jp.market_brief is None
    assert any("not an adzuna-supported country" in e.lower() for e in res_jp.state["errors"])

    # Unlisted city with non-Adzuna currency -> never silently guesses US/IN.
    res_kyoto = runner.start_run(
        thread_id="task59-unsupported-kyoto-jpy",
        raw_request={"role": "Software Engineer", "location": "Kyoto", "currency": "JPY"},
    )
    assert fetch_calls == 0
    assert res_kyoto.state["is_fatal_error"] is True
    assert res_kyoto.state["run_status"] == "failed"

    # Non-ISO / unsupported currency code -> rejected cleanly at request_intake.
    res_bad_fx = runner.start_run(
        thread_id="task59-bad-currency",
        raw_request={"role": "Data Analyst", "location": "Bengaluru", "currency": "ZZZ"},
    )
    assert fetch_calls == 0
    assert res_bad_fx.state["is_fatal_error"] is True
    assert res_bad_fx.state["run_status"] == "failed"
    assert any("iso-4217" in e.lower() for e in res_bad_fx.state["errors"])

    # SearchPlan & AdzunaClient both reject unsupported Adzuna country codes pre-HTTP.
    try:
        SearchPlan(primary_query="engineer", country_code="jp", location_filter="Tokyo")
        raise AssertionError("Expected ValidationError for unsupported country_code='jp'")
    except ValidationError:
        pass

    http_called = False

    def _fail_http(*_a: Any, **_kw: Any) -> Any:
        nonlocal http_called
        http_called = True
        raise AssertionError("HTTP must not be called")

    client = AdzunaClient(
        settings=Settings(
            adzuna_app_id=SecretStr("x_1111"),
            adzuna_app_key=SecretStr("y_2222"),
            gemini_api_key=SecretStr("z_3333"),
        ),
        http_get=_fail_http,
    )
    try:
        client.search_postings(country_code="jp", query="engineer", location="Tokyo")
        raise AssertionError("Expected error for unsupported country_code='jp'")
    except Exception:
        pass
    assert http_called is False


# ---------------------------------------------------------------------------
# Task 60 — Vague Request or Vague Clarification Answer
# ---------------------------------------------------------------------------


def test_task60_clarification_lifecycle_vague_partial_nopref_malformed_and_thread_isolation() -> None:
    import pytest

    from talent_scout.nodes.clarification import MAX_CLARIFICATION_ROUNDS, clarification_node
    from talent_scout.schemas.state import create_initial_state

    def _clear_fetcher(_state: Any) -> dict[str, object]:
        postings = [
            {
                "posting_id": f"tx-{i}",
                "source": "adzuna",
                "title": "Software Engineer",
                "company": f"Texas Tech {i}",
                "location_display": "Austin, TX",
                "description": "Python and SQL backend systems.",
                "salary_min": 110000,
                "salary_max": 140000,
                "salary_is_predicted": False,
                "inferred_currency": "USD",
                "salary_period": "annual",
                "redirect_url": f"https://www.adzuna.com/details/tx-{i}",
            }
            for i in range(1, 12)
        ]
        return {
            "current_stage": "job_fetcher",
            "api_total_count": 11,
            "api_requests_made": 1,
            "raw_retrieval_batches": {"r0_tx": postings},
        }

    runner = TalentMarketScoutRunner(
        job_fetcher=_clear_fetcher,
        brief_generator_llm=_SummaryStubLLM(
            "Market research across 11 postings reflects verified demand in the target US scope. "
            "Employer-disclosed USD closed-range pay supports directional budgeting cleanly."
        ),
    )

    # 1. Clear request skips clarification cleanly without interrupt.
    clear_res = runner.start_run(
        thread_id="task60-clear",
        raw_request={"role": "Software Engineer", "location": "Austin, TX", "currency": "USD"},
    )
    assert clear_res.interrupted is False
    assert clear_res.state["clarification_round_count"] == 0
    assert clear_res.market_brief is not None

    # 2. Vague initial request pauses with 1-3 questions and original context.
    t1 = runner.start_run(
        thread_id="task60-vague-1",
        raw_request={"role": "Engineer", "location": "Texas", "currency": "USD"},
    )
    t2 = runner.start_run(
        thread_id="task60-vague-2",
        raw_request={"role": "Engineer", "location": "Texas", "seniority": "Senior"},
    )
    assert t1.interrupted is True
    assert t2.interrupted is True
    q1 = t1.interrupt_payload["questions"]
    assert 1 <= len(q1) <= 3
    assert t1.interrupt_payload["original_request"]["role"] == "Engineer"
    assert t1.interrupt_payload["original_request"]["location"] == "Texas"

    # 3. Wrong thread ID rejected safely.
    with pytest.raises(ValueError, match="not currently paused"):
        runner.resume_run(thread_id="task60-wrong-thread", resume_payload=["Software Engineer", "Austin, TX", "Senior"])

    # 4. Malformed resume payloads rejected without corrupting paused thread checkpoint.
    for bad_payload in (
        None,
        {},
        ["only-one-answer"],
        {"unknown_key": "Software Engineer"},
        {"answers": ["Software Engineer", "Austin", "Senior"], "unexpected": True},
        [123, "Austin, TX", "Senior"],
    ):
        with pytest.raises((ValueError, TypeError)):
            runner.resume_run(thread_id="task60-vague-1", resume_payload=bad_payload)

    # Checkpoint for task60-vague-1 remains intact after malformed resume attempts.
    assert "clarification" in runner.inspect_state(thread_id="task60-vague-1").next

    # 5. Resume thread 1 with empty, whitespace, and vague/no_preference answers.
    res1 = runner.resume_run(
        thread_id="task60-vague-1",
        resume_payload=["", "No preference", "   "],
    )
    assert res1.interrupted is False
    assert res1.market_brief is not None
    assert res1.state["role"] == "Engineer"
    assert res1.state["location"] == "Texas"
    assert res1.state["effective_role"] == "Engineer"
    assert res1.state["effective_location"] == "Texas"
    assert res1.state["seniority"] is None
    assert res1.state["clarification_round_count"] == 1
    assert len(res1.state["clarification_assumptions"]) >= 3
    assert any("empty/blank answer" in a.lower() for a in res1.state["clarification_assumptions"])
    assert any("no-preference" in a.lower() for a in res1.state["clarification_assumptions"])
    assert len(res1.market_brief.run_notes.questions_asked) == 3
    assert len(res1.market_brief.run_notes.assumptions) >= 3

    # 6. Repeated resume attempt on finished thread rejected safely.
    with pytest.raises(ValueError, match="not currently paused"):
        runner.resume_run(thread_id="task60-vague-1", resume_payload=["Software Engineer", "Austin", "Senior"])

    # 7. Thread isolation: thread 2 remained independently paused and resolves with partial + meaningful answers.
    assert "clarification" in runner.inspect_state(thread_id="task60-vague-2").next
    q2 = t2.interrupt_payload["questions"]
    ans2 = ["software", "Austin, TX"] if len(q2) == 2 else ["software", "Austin, TX", "I don't know"]
    res2 = runner.resume_run(thread_id="task60-vague-2", resume_payload=ans2)
    assert res2.interrupted is False
    assert res2.state["effective_role"] == "Software Engineer"
    assert res2.state["seniority"] == "Senior"
    assert res2.state["effective_location"] == "Austin, TX"
    assert res2.state["clarification_round_count"] == 1

    # 8. Attempted second clarification round halted cleanly under D-07 single-round cap.
    second_round_out = clarification_node(
        create_initial_state(
            {
                "role": "Engineer",
                "location": "Texas",
                "clarification_questions": q1,
                "clarification_round_count": MAX_CLARIFICATION_ROUNDS,
            }
        )
    )
    assert "clarification_round_count" not in second_round_out
    assert any("maximum clarification round cap" in a.lower() for a in second_round_out["clarification_assumptions"])


# ---------------------------------------------------------------------------
# Task 61 — Missing, Hourly, Single-Bound, Mixed FX, and Estimated Salaries
# ---------------------------------------------------------------------------


def test_task61_below_three_disclosed_with_single_bound_predicted_unknown_and_invalid_values() -> None:
    from talent_scout.schemas.brief import INSUFFICIENT_DISCLOSED_SALARY_TEXT

    def _mixed_salary_fetcher(_state: Any) -> dict[str, object]:
        postings = [
            # 2 valid closed-range disclosed annual postings (< 3 minimum!)
            {
                "posting_id": "sal-closed-1",
                "source": "adzuna",
                "title": "Data Engineer",
                "company": "Co 1",
                "location_display": "Austin, TX",
                "description": "Python and SQL.",
                "salary_min": 110000,
                "salary_max": 130000,
                "salary_is_predicted": False,
                "salary_currency": "USD",
                "salary_period": "annual",
                "redirect_url": "https://www.adzuna.com/details/sal-closed-1",
            },
            {
                "posting_id": "sal-closed-2",
                "source": "adzuna",
                "title": "Data Engineer",
                "company": "Co 2",
                "location_display": "Austin, TX",
                "description": "Python and SQL.",
                "salary_min": 130000,
                "salary_max": 150000,
                "salary_is_predicted": False,
                "salary_currency": "USD",
                "salary_period": "annual",
                "redirect_url": "https://www.adzuna.com/details/sal-closed-2",
            },
            # Min-only and max-only single-bound disclosed (retained as postings, excluded from percentiles)
            {
                "posting_id": "sal-min-only",
                "source": "adzuna",
                "title": "Data Engineer",
                "company": "Co 3",
                "location_display": "Austin, TX",
                "description": "Python and SQL.",
                "salary_min": 100000,
                "salary_max": None,
                "salary_is_predicted": False,
                "salary_currency": "USD",
                "salary_period": "annual",
                "redirect_url": "https://www.adzuna.com/details/sal-min-only",
            },
            {
                "posting_id": "sal-max-only",
                "source": "adzuna",
                "title": "Data Engineer",
                "company": "Co 4",
                "location_display": "Austin, TX",
                "description": "Python and SQL.",
                "salary_min": None,
                "salary_max": 180000,
                "salary_is_predicted": False,
                "salary_currency": "USD",
                "salary_period": "annual",
                "redirect_url": "https://www.adzuna.com/details/sal-max-only",
            },
            # Disclosed with unknown salary_period
            {
                "posting_id": "sal-unknown-period",
                "source": "adzuna",
                "title": "Data Engineer",
                "company": "Co 5",
                "location_display": "Austin, TX",
                "description": "Python and SQL.",
                "salary_min": 90000,
                "salary_max": 110000,
                "salary_is_predicted": False,
                "salary_currency": "USD",
                "salary_period": "unknown",
                "redirect_url": "https://www.adzuna.com/details/sal-unknown-period",
            },
            # Mixed foreign currency (GBP) & invalid explicit FX ("XYZ")
            {
                "posting_id": "sal-gbp",
                "source": "adzuna",
                "title": "Data Engineer",
                "company": "Co 6",
                "location_display": "Austin, TX",
                "description": "Python and SQL.",
                "salary_min": 70000,
                "salary_max": 90000,
                "salary_is_predicted": False,
                "salary_currency": "GBP",
                "salary_period": "annual",
                "redirect_url": "https://www.adzuna.com/details/sal-gbp",
            },
            {
                "posting_id": "sal-bad-fx",
                "source": "adzuna",
                "title": "Data Engineer",
                "company": "Co 7",
                "location_display": "Austin, TX",
                "description": "Python and SQL.",
                "salary_min": 95000,
                "salary_max": 115000,
                "salary_is_predicted": False,
                "salary_currency": "XYZ",
                "salary_period": "annual",
                "redirect_url": "https://www.adzuna.com/details/sal-bad-fx",
            },
            # Invalid numeric / non-positive / missing salaries
            {
                "posting_id": "sal-zero",
                "source": "adzuna",
                "title": "Data Engineer",
                "company": "Co 8",
                "location_display": "Austin, TX",
                "description": "Python and SQL.",
                "salary_min": 0,
                "salary_max": 100000,
                "salary_is_predicted": False,
                "salary_currency": "USD",
                "salary_period": "annual",
                "redirect_url": "https://www.adzuna.com/details/sal-zero",
            },
            {
                "posting_id": "sal-missing",
                "source": "adzuna",
                "title": "Data Engineer",
                "company": "Co 9",
                "location_display": "Austin, TX",
                "description": "Python and SQL.",
                "salary_min": None,
                "salary_max": None,
                "salary_is_predicted": None,
                "redirect_url": "https://www.adzuna.com/details/sal-missing",
            },
            # Unknown classification (salary_is_predicted=None)
            {
                "posting_id": "sal-unk-cls",
                "source": "adzuna",
                "title": "Data Engineer",
                "company": "Co 10",
                "location_display": "Austin, TX",
                "description": "Python and SQL.",
                "salary_min": 200000,
                "salary_max": 300000,
                "salary_is_predicted": None,
                "salary_currency": "USD",
                "salary_period": "annual",
                "redirect_url": "https://www.adzuna.com/details/sal-unk-cls",
            },
            # Predicted estimates excluded from primary median/IQR
            *[
                {
                    "posting_id": f"sal-pred-{i}",
                    "source": "adzuna",
                    "title": "Data Engineer",
                    "company": f"Co {10 + i}",
                    "location_display": "Austin, TX",
                    "description": "Python and SQL.",
                    "salary_min": 400000,
                    "salary_max": 500000,
                    "salary_is_predicted": True,
                    "inferred_currency": "USD",
                    "salary_period": "annual",
                    "redirect_url": f"https://www.adzuna.com/details/sal-pred-{i}",
                }
                for i in range(1, 5)
            ],
        ]
        return {
            "current_stage": "job_fetcher",
            "api_total_count": len(postings),
            "api_requests_made": 1,
            "raw_retrieval_batches": {"r0_mixed_sal": postings},
        }

    runner = TalentMarketScoutRunner(
        job_fetcher=_mixed_salary_fetcher,
        brief_generator_llm=_SummaryStubLLM(
            "Analysis across 14 Data Engineer postings in Austin found only 2 eligible employer-disclosed closed ranges. "
            "Predicted estimates, single-bound records, unknown periods, and foreign-currency rows were excluded from primary pay bands."
        ),
    )
    res = runner.start_run(
        thread_id="task61-mixed-salary",
        raw_request={"role": "Data Engineer", "location": "Austin, TX", "currency": "USD"},
    )
    assert res.interrupted is False
    assert res.market_brief is not None

    brief = res.market_brief
    assert brief.demand_and_volume.analysed_postings_count == 14
    # Only the 2 verified USD closed-range annual postings enter median/P25/P75 (midpoints 120k and 140k)
    assert brief.compensation.median_salary == 130000.0
    assert brief.compensation.p25_salary == 125000.0
    assert brief.compensation.p75_salary == 135000.0
    assert brief.compensation.predicted_salary_count == 4
    assert brief.compensation.unknown_classification_salary_count == 1
    assert brief.compensation.unknown_period_excluded_count == 1
    assert brief.recommendations.recommended_salary_band == INSUFFICIENT_DISCLOSED_SALARY_TEXT
    assert brief.hiring_outlook == "COMPETITIVE"
    comp_insight = [ins for ins in brief.insights if "compensation" in ins.finding.lower() or "salary" in ins.finding.lower()][0]
    assert comp_insight.confidence == "LOW"
    assert comp_insight.supporting_postings_count == 2
    assert_brief_evidence_integrity(brief, res.state["filtered_postings"], verified_disclosed_salary_count=2)


def test_task61_multi_period_disclosed_normalization_unlocks_salary_band_at_three_or_more() -> None:
    def _multi_period_fetcher(_state: Any) -> dict[str, object]:
        postings = [
            # Hourly: $50-$70/hr -> midpoint $60 * 2080 = $124,800/yr
            {
                "posting_id": "mp-hr",
                "source": "adzuna",
                "title": "Data Engineer",
                "company": "Hourly Co",
                "location_display": "Austin, TX",
                "description": "Python and SQL.",
                "salary_min": 50,
                "salary_max": 70,
                "salary_is_predicted": False,
                "salary_currency": "USD",
                "salary_period": "hourly",
                "redirect_url": "https://www.adzuna.com/details/mp-hr",
            },
            # Monthly: $9k-$11k/mo -> midpoint $10k * 12 = $120,000/yr
            {
                "posting_id": "mp-mo",
                "source": "adzuna",
                "title": "Data Engineer",
                "company": "Monthly Co",
                "location_display": "Austin, TX",
                "description": "Python and SQL.",
                "salary_min": 9000,
                "salary_max": 11000,
                "salary_is_predicted": False,
                "salary_currency": "USD",
                "salary_period": "monthly",
                "redirect_url": "https://www.adzuna.com/details/mp-mo",
            },
            # Daily: $450-$550/day -> midpoint $500 * 260 = $130,000/yr
            {
                "posting_id": "mp-day",
                "source": "adzuna",
                "title": "Data Engineer",
                "company": "Daily Co",
                "location_display": "Austin, TX",
                "description": "Python and SQL.",
                "salary_min": 450,
                "salary_max": 550,
                "salary_is_predicted": False,
                "salary_currency": "USD",
                "salary_period": "daily",
                "redirect_url": "https://www.adzuna.com/details/mp-day",
            },
            # Weekly: $2k-$3k/wk -> midpoint $2.5k * 52 = $130,000/yr
            {
                "posting_id": "mp-wk",
                "source": "adzuna",
                "title": "Data Engineer",
                "company": "Weekly Co",
                "location_display": "Austin, TX",
                "description": "Python and SQL.",
                "salary_min": 2000,
                "salary_max": 3000,
                "salary_is_predicted": False,
                "salary_currency": "USD",
                "salary_period": "weekly",
                "redirect_url": "https://www.adzuna.com/details/mp-wk",
            },
            *[
                {
                    "posting_id": f"mp-base-{i}",
                    "source": "adzuna",
                    "title": "Data Engineer",
                    "company": f"Annual Co {i}",
                    "location_display": "Austin, TX",
                    "description": "Python and SQL.",
                    "salary_min": None,
                    "salary_max": None,
                    "salary_is_predicted": None,
                    "redirect_url": f"https://www.adzuna.com/details/mp-base-{i}",
                }
                for i in range(1, 7)
            ],
        ]
        return {
            "current_stage": "job_fetcher",
            "api_total_count": 10,
            "api_requests_made": 1,
            "raw_retrieval_batches": {"r0_mp": postings},
        }

    runner = TalentMarketScoutRunner(
        job_fetcher=_multi_period_fetcher,
        brief_generator_llm=_SummaryStubLLM(
            "Analysis across 10 Data Engineer postings normalized hourly, daily, weekly, and monthly disclosed ranges to annual USD. "
            "Verified employer-disclosed median compensation provides an initial market band."
        ),
    )
    res = runner.start_run(
        thread_id="task61-multi-period",
        raw_request={"role": "Data Engineer", "location": "Austin, TX", "currency": "USD"},
    )
    assert res.market_brief is not None
    comp = res.market_brief.compensation
    assert comp.disclosed_salary_count == 4
    # Values: [120000.0, 124800.0, 130000.0, 130000.0] -> median 127400.0
    assert comp.median_salary == 127400.0
    assert comp.salary_period == "annual"
    assert "USD" in res.market_brief.recommendations.recommended_salary_band
    assert "per year" in res.market_brief.recommendations.recommended_salary_band
    assert_brief_evidence_integrity(res.market_brief, res.state["filtered_postings"], verified_disclosed_salary_count=4)


# ---------------------------------------------------------------------------
# Task 62 — API Rate Limit, Timeout, or Error
# ---------------------------------------------------------------------------


def test_task62_graph_handles_api_429_timeout_auth_malformed_and_partial_retry_failure_safely() -> None:
    from langchain_core.messages import AIMessage
    from pydantic import SecretStr
    import pytest
    import requests

    from talent_scout.config.settings import ConfigError, Settings, load_settings
    from talent_scout.tools import ADZUNA_SEARCH_TOOL_NAME, AdzunaClient, create_adzuna_search_tool

    secret_app_id = "secret_app_id_9988"
    secret_app_key = "secret_app_key_7766"
    secret_gemini_key = "secret_gemini_key_5544"

    class _EchoToolModel:
        def invoke(self, messages: Any) -> AIMessage:
            text = str(messages[-1].content)
            vals = {}
            for line in text.splitlines():
                if line.strip().startswith("- ") and ": " in line:
                    k, v = line.strip()[2:].split(": ", 1)
                    vals[k.strip()] = v.strip()
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": ADZUNA_SEARCH_TOOL_NAME,
                        "args": {
                            "country_code": vals["country_code"],
                            "primary_query": vals["primary_query"],
                            "location_filter": vals["location_filter"],
                            "results_per_page": int(vals["results_per_page"]),
                            "max_days_old": None if vals["max_days_old"] == "omit" else int(vals["max_days_old"]),
                            "page": 1,
                            "retrieval_key": vals["retrieval_key"],
                        },
                        "id": f"call_{vals['retrieval_key']}",
                        "type": "tool_call",
                    }
                ],
            )

    def _run_with_http(http_fn: Any, *, max_retries: int = 0, thread_id: str) -> Any:
        settings = Settings(
            adzuna_app_id=SecretStr(secret_app_id),
            adzuna_app_key=SecretStr(secret_app_key),
            gemini_api_key=SecretStr(secret_gemini_key),
        )
        client = AdzunaClient(
            settings=settings,
            http_get=http_fn,
            max_retries=max_retries,
            sleep_fn=lambda _s: None,
        )
        tool = create_adzuna_search_tool(client=client)
        runner = TalentMarketScoutRunner(bound_model=_EchoToolModel(), adzuna_tool=tool)
        return runner.start_run(
            thread_id=thread_id,
            raw_request={"role": "Data Analyst", "location": "Bengaluru", "currency": "INR"},
        )

    class _Resp:
        def __init__(self, status_code: int, *, json_data: Any = None, json_err: Exception | None = None, text: str = "") -> None:
            self.status_code = status_code
            self.reason = "Error" if status_code != 200 else "OK"
            self._json_data = json_data
            self._json_err = json_err
            self.text = text

        def json(self) -> Any:
            if self._json_err is not None:
                raise self._json_err
            return self._json_data

    # 1. Persistent 429 rate limit exhausts max_retries=2 cleanly without fabricating brief or leaking secrets.
    calls_429 = 0

    def _always_429(*_a: Any, **_kw: Any) -> _Resp:
        nonlocal calls_429
        calls_429 += 1
        return _Resp(429, text=f"429 throttled app_id={secret_app_id}&app_key={secret_app_key}")

    res_429 = _run_with_http(_always_429, max_retries=2, thread_id="task62-429")
    assert calls_429 == 3  # 1 initial + 2 retries max
    assert res_429.state["is_fatal_error"] is True
    assert res_429.state["run_status"] == "failed"
    assert res_429.market_brief is None
    assert res_429.state["filtered_postings"] == []
    joined_err = " ".join(res_429.state["errors"])
    assert secret_app_id not in joined_err
    assert secret_app_key not in joined_err

    # 2. Auth 401 never retries even with max_retries=3.
    calls_401 = 0

    def _always_401(*_a: Any, **_kw: Any) -> _Resp:
        nonlocal calls_401
        calls_401 += 1
        return _Resp(401, text=f"bad key {secret_app_key}")

    res_401 = _run_with_http(_always_401, max_retries=3, thread_id="task62-401")
    assert calls_401 == 1
    assert res_401.state["is_fatal_error"] is True
    assert res_401.market_brief is None
    assert secret_app_key not in " ".join(res_401.state["errors"])

    # 3. Invalid JSON stops cleanly on first failure without retry.
    calls_json = 0

    def _bad_json(*_a: Any, **_kw: Any) -> _Resp:
        nonlocal calls_json
        calls_json += 1
        return _Resp(200, json_err=ValueError("invalid json"))

    res_json = _run_with_http(_bad_json, max_retries=3, thread_id="task62-json")
    assert calls_json == 1
    assert res_json.state["is_fatal_error"] is True
    assert res_json.market_brief is None

    # 4. Partial retrieval (Attempt 0 returns 4 postings -> Retry 1 raises ReadTimeout) halts cleanly
    # and never masquerades the partial 4-posting sample as a completed market brief.
    partial_calls = 0

    def _partial_then_timeout(*_a: Any, **_kw: Any) -> _Resp:
        nonlocal partial_calls
        partial_calls += 1
        if partial_calls == 1:
            return _Resp(
                200,
                json_data={
                    "count": 4,
                    "results": [
                        {
                            "id": f"part-{i}",
                            "title": "Data Analyst",
                            "company": {"display_name": f"Co {i}"},
                            "location": {"display_name": "Bengaluru, India"},
                        }
                        for i in range(4)
                    ],
                },
            )
        raise requests.ReadTimeout(f"read timeout with app_id={secret_app_id}")

    res_partial_fail = _run_with_http(_partial_then_timeout, max_retries=0, thread_id="task62-partial-timeout")
    assert partial_calls == 2
    assert res_partial_fail.state["is_fatal_error"] is True
    assert res_partial_fail.state["run_status"] == "failed"
    assert res_partial_fail.market_brief is None
    assert secret_app_id not in " ".join(res_partial_fail.state["errors"])

    # 5. Missing credential configuration fails cleanly pre-request.
    with pytest.raises(ConfigError):
        load_settings(
            load_dotenv_file=False,
            environ={"ADZUNA_APP_ID": "", "ADZUNA_APP_KEY": "", "GEMINI_API_KEY": ""},
        )


# ---------------------------------------------------------------------------
# Task 63 — LLM Quota Error or Bad Output
# ---------------------------------------------------------------------------


def test_task63_planner_and_job_fetcher_llm_failures_degrade_safely_without_fabricated_brief() -> None:
    import pytest

    from talent_scout.nodes.search_planner import make_search_planner_node
    from talent_scout.schemas.state import create_initial_state
    from talent_scout.services.llm import LLMConfigurationError, create_gemini_chat_model

    secret_key = "AIzaSySecretTask63Key123456"

    @pytest.mark.parametrize("exc", [])
    def _noop(_exc: Exception) -> None:
        return None

    for err in (
        RuntimeError(f"429 RESOURCE_EXHAUSTED quota exceeded api_key={secret_key}"),
        PermissionError("401 UNAUTHENTICATED"),
        TimeoutError("Gemini request timed out after 60s"),
        ConnectionError("503 Service Unavailable"),
    ):
        calls = 0

        class _FailingPlannerLLM:
            def __init__(self, exc: Exception) -> None:
                self._exc = exc

            def with_structured_output(self, *_a: Any, **_kw: Any) -> Any:
                exc_to_raise = self._exc

                class _Runner:
                    def invoke(self, _ctx: Any) -> Any:
                        nonlocal calls
                        calls += 1
                        raise exc_to_raise

                return _Runner()

        planner = make_search_planner_node(structured_llm=_FailingPlannerLLM(err))
        out = planner(
            create_initial_state(
                {
                    "role": "Data Analyst",
                    "location": "Bengaluru",
                    "effective_role": "Data Analyst",
                    "effective_location": "Bengaluru",
                    "is_request_clear": True,
                }
            )
        )
        assert calls == 1  # No infinite retry loop
        assert out["is_fatal_error"] is True
        assert out["run_status"] == "failed"
        assert secret_key not in out["errors"][0]

        # Job fetcher tool-selection model failure also halts graph cleanly with zero brief fabricated.
        class _FailingFetcherModel:
            def __init__(self, exc: Exception) -> None:
                self._exc = exc

            def invoke(self, _msgs: Any) -> Any:
                raise self._exc

        runner = TalentMarketScoutRunner(
            bound_model=_FailingFetcherModel(err),
            adzuna_tool=object(),
        )
        res = runner.start_run(
            thread_id=f"task63-fetcher-{type(err).__name__}",
            raw_request={"role": "Data Analyst", "location": "Bengaluru"},
        )
        assert res.state["is_fatal_error"] is True
        assert res.state["run_status"] == "failed"
        assert res.market_brief is None
        assert secret_key not in " ".join(res.state["errors"])

    with pytest.raises(LLMConfigurationError):
        create_gemini_chat_model(temperature=-1.0)


def test_task63_skill_extraction_and_summary_malformed_quota_partial_failures_and_d12_caps() -> None:
    import pytest

    from talent_scout.nodes.skill_extractor import extract_batch_skills
    from talent_scout.services.batching import split_postings_into_batches
    from talent_scout.services.summary import count_sentences, generate_market_summary
    from talent_scout.schemas.analytics import CompensationStats, DemandStats, NormalizedSkillFrequency

    # 1. All malformed / unexpected / error conditions in skill extraction degrade cleanly to status='failed'.
    batch = split_postings_into_batches(
        [
            {"posting_id": "ex-1", "title": "Data Analyst", "description": "Python and SQL"},
            {"posting_id": "ex-2", "title": "Data Analyst", "description": "SQL and Tableau"},
        ]
    ).batches[0]

    for bad_llm_output in (
        RuntimeError("429 Quota exhausted"),
        PermissionError("403 Forbidden"),
        TimeoutError("Read timed out"),
        ConnectionError("503 Service Unavailable"),
        {"raw": '{"items": [', "parsed": None, "parsing_error": ValueError("truncated JSON")},
        {"raw": "", "parsed": None, "parsing_error": None},
        "unexpected plain text string",
        ["unexpected", "list"],
        {"wrong_field": 123},  # missing required 'items'
        {"items": [{"posting_id": 123, "raw_skills": "not-a-list"}]},  # invalid field types
    ):
        class _BadExtractorLLM:
            def __init__(self, output: Any) -> None:
                self._output = output

            def with_structured_output(self, *_a: Any, **_kw: Any) -> Any:
                val = self._output

                class _R:
                    def invoke(self, _msgs: Any) -> Any:
                        if isinstance(val, Exception):
                            raise val
                        return val

                return _R()

        items, warns = extract_batch_skills(batch, structured_llm=_BadExtractorLLM(bad_llm_output))
        assert [it.posting_id for it in items] == ["ex-1", "ex-2"]
        assert all(it.extraction_status == "failed" and it.raw_skills == [] for it in items)
        assert len(warns) >= 1

    # Duplicate + missing + out-of-scope IDs in single batch
    class _MessyExtractorLLM:
        def with_structured_output(self, *_a: Any, **_kw: Any) -> Any:
            class _R:
                def invoke(self, _msgs: Any) -> dict[str, Any]:
                    return {
                        "raw": None,
                        "parsed": BatchSkillExtraction(
                            items=[
                                PostingSkillExtraction(posting_id="ex-1", raw_skills=["Python"], extraction_status="ok"),
                                PostingSkillExtraction(posting_id="ex-1", raw_skills=["SQL"], extraction_status="ok"),
                                PostingSkillExtraction(posting_id="ghost-999", raw_skills=["AWS"], extraction_status="ok"),
                            ]
                        ),
                        "parsing_error": None,
                    }

            return _R()

    messy_items, messy_warns = extract_batch_skills(batch, structured_llm=_MessyExtractorLLM())
    assert messy_items[0].posting_id == "ex-1"
    assert messy_items[0].raw_skills == ["Python", "SQL"]
    assert messy_items[1].posting_id == "ex-2"
    assert messy_items[1].extraction_status == "failed"
    assert any("ghost-999" in w for w in messy_warns)
    assert any("duplicate" in w.lower() for w in messy_warns)

    # 2. End-to-end partial batch failure (>25% failed across 251 postings) enforces D-12 cap and preserves provenance.
    postings_251 = [
        {
            "posting_id": f"llm-{i:03d}",
            "source": "adzuna",
            "title": f"Data Analyst #{i}",
            "company": f"Firm {(i % 20) + 1}",
            "location_display": "Bengaluru, India",
            "description": "Python and SQL required.",
            "description_truncated": False,
            "salary_min": 900000,
            "salary_max": 1200000,
            "salary_is_predicted": False,
            "salary_currency": "INR",
            "salary_period": "annual",
            "redirect_url": f"https://www.adzuna.in/details/llm-{i:03d}",
            "created_at": "2026-12-12T00:00:00+00:00",
        }
        for i in range(1, 252)
    ]

    class _PartialQuotaSkillLLM:
        def __init__(self) -> None:
            self.calls = 0

        def with_structured_output(self, *_a: Any, **_kw: Any) -> Any:
            parent = self

            class _R:
                def invoke(self, messages: list[Any]) -> dict[str, Any]:
                    parent.calls += 1
                    if parent.calls in (2, 4):  # 100/251 (~39.8% > 25%) fail quota
                        raise RuntimeError("429 Quota exceeded on batch")
                    rows = json.loads(messages[1].content.split(":\n", 1)[1])
                    return {
                        "raw": None,
                        "parsed": BatchSkillExtraction(
                            items=[
                                PostingSkillExtraction(
                                    posting_id=r["posting_id"],
                                    raw_skills=["Python", "SQL"],
                                    extraction_status="ok",
                                )
                                for r in rows
                            ]
                        ),
                        "parsing_error": None,
                    }

            return _R()

    partial_skill_llm = _PartialQuotaSkillLLM()

    class _BadSummaryLLM:
        def __init__(self) -> None:
            self.calls = 0

        def with_structured_output(self, *_a: Any, **_kw: Any) -> Any:
            parent = self

            class _R:
                def invoke(self, _msgs: Any) -> Any:
                    parent.calls += 1
                    return {"raw": "Only 1 sentence.", "parsed": MarketSummaryOutput(summary="Only one short line."), "parsing_error": None}

            return _R()

    bad_summary_llm = _BadSummaryLLM()

    runner = TalentMarketScoutRunner(
        job_fetcher=lambda _s: {
            "current_stage": "job_fetcher",
            "api_total_count": 251,
            "api_requests_made": 1,
            "raw_retrieval_batches": {"r0_llm": postings_251},
        },
        skill_extractor_llm=partial_skill_llm,
        brief_generator_llm=bad_summary_llm,
    )
    res_partial = runner.start_run(
        thread_id="task63-partial-batch-and-summary-fallback",
        raw_request={"role": "Data Analyst", "location": "Bengaluru", "currency": "INR"},
    )
    assert partial_skill_llm.calls == 6  # Exactly 1 invocation per batch, no retry storm
    assert bad_summary_llm.calls == 1
    assert res_partial.market_brief is not None
    brief = res_partial.market_brief
    # Failed extraction batches (>25%) prevent HIGH skills confidence -> caps overall below HIGH.
    skill_insight = [ins for ins in brief.insights if "technical skills" in ins.finding.lower()][0]
    assert skill_insight.confidence != "HIGH"
    assert brief.overall_confidence != "HIGH"
    assert 2 <= count_sentences(brief.summary) <= 3
    assert any("429 quota exceeded" in lim.lower() for lim in brief.run_notes.data_limitations)
    assert any("expected 2-3" in lim.lower() for lim in brief.run_notes.data_limitations)
    assert_brief_evidence_integrity(brief, res_partial.state["filtered_postings"], verified_disclosed_salary_count=251)

    # 3. 100% failed extraction caps skills confidence LOW & produces [] skills_to_emphasize (never fabricated).
    res_all_fail = TalentMarketScoutRunner(
        job_fetcher=lambda _s: {
            "current_stage": "job_fetcher",
            "api_total_count": 12,
            "api_requests_made": 1,
            "raw_retrieval_batches": {"r0_fail_all": postings_251[:12]},
        },
        skill_extractor_llm=type(
            "_AllFailLLM",
            (),
            {
                "with_structured_output": lambda self, *_a, **_kw: type(
                    "_R", (), {"invoke": lambda _s, _m: (_ for _ in ()).throw(RuntimeError("429 Quota exhausted"))}
                )()
            },
        )(),
        brief_generator_llm=bad_summary_llm,
    ).start_run(
        thread_id="task63-all-skill-fail",
        raw_request={"role": "Data Analyst", "location": "Bengaluru", "currency": "INR"},
    )
    assert res_all_fail.market_brief is not None
    assert res_all_fail.market_brief.skills == []
    assert res_all_fail.market_brief.recommendations.skills_to_emphasize == []
    assert res_all_fail.market_brief.overall_confidence == "MEDIUM"  # 1 LOW core dimension (skills) caps HIGH->MEDIUM
    assert any("429 quota exhausted" in lim.lower() for lim in res_all_fail.market_brief.run_notes.data_limitations)

    # 4. Summary word-boundary check allows legitimate words like "Finance" while rejecting bare "NaN"/"null".
    finance_ok = generate_market_summary(
        role="Finance Analyst",
        location="Bengaluru",
        analysis_mode="normal",
        overall_confidence="MEDIUM",
        hiring_outlook="COMPETITIVE",
        demand=DemandStats(analysed_postings_count=12),
        compensation=CompensationStats(total_postings_analysed=12, salary_period="unknown", salary_basis_note="None"),
        skills=[NormalizedSkillFrequency(skill_name="SQL", posting_count=10, posting_share_pct=83.33)],
        structured_llm=lambda _m: MarketSummaryOutput(
            summary="Hiring for Finance Analyst roles in Bengaluru covers 12 unique postings. SQL appears frequently while pay data remains incomplete."
        ),
    )
    assert finance_ok.used_fallback is False

    nan_rejected = generate_market_summary(
        role="Data Analyst",
        location="Bengaluru",
        analysis_mode="normal",
        overall_confidence="MEDIUM",
        hiring_outlook="COMPETITIVE",
        demand=DemandStats(analysed_postings_count=12),
        compensation=CompensationStats(total_postings_analysed=12, salary_period="unknown", salary_basis_note="None"),
        skills=[],
        structured_llm=lambda _m: MarketSummaryOutput(
            summary="Median salary is NaN across 12 postings in Bengaluru. Insufficient evidence remains available."
        ),
    )
    assert nan_rejected.used_fallback is True






