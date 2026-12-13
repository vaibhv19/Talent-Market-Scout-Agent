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

    cache_file = Path(__file__).resolve().parents[2] / ".cache" / "adzuna" / "in_rust_developer_indore.json"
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



