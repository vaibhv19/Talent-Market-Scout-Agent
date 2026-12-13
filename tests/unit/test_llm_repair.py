"""Offline unit & integration tests for bounded structured LLM output repair (Task 70, FR-27)."""

from __future__ import annotations

from collections.abc import Sequence
import json
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from pydantic import SecretStr
import pytest

from talent_scout.config.settings import Settings
from talent_scout.graph import build_thread_config, compile_graph, get_thread_state
from talent_scout.nodes.skill_extractor import (
    _invoke_structured_batch,
    extract_batch_skills,
    make_skill_extractor_node,
)
from talent_scout.prompts.brief_synthesis import MarketSummaryOutput
from talent_scout.schemas.analytics import CompensationStats, DemandStats, NormalizedSkillFrequency
from talent_scout.schemas.posting import PostingRecord
from talent_scout.schemas.skills import BatchSkillExtraction, PostingSkillExtraction
from talent_scout.schemas.state import create_initial_state
from talent_scout.services.batching import split_postings_into_batches
from talent_scout.services.evidence import assert_brief_evidence_integrity
from talent_scout.services.llm import (
    DEFAULT_GEMINI_MAX_RETRIES,
    DEFAULT_STRUCTURED_REPAIR_ATTEMPTS,
    MAX_STRUCTURED_REPAIR_ATTEMPTS,
    LLMConfigurationError,
    StructuredOutputMalformedError,
    create_gemini_chat_model,
    invoke_structured_with_repair,
    validate_repair_attempts,
)
from talent_scout.services.runner import TalentMarketScoutRunner
from talent_scout.services.summary import count_sentences, generate_market_summary
from talent_scout.utils.redaction import REDACTED_PLACEHOLDER


class _SequenceStructuredModel:
    """Offline mock model returning scripted per-invocation outputs or exceptions."""

    def __init__(self, responses: Sequence[Any]) -> None:
        self._responses = list(responses)
        self.calls: list[tuple[Any, bool]] = []
        self.seen_messages: list[list[Any]] = []
        self.invocations = 0

    def with_structured_output(self, schema: Any, *, include_raw: bool = False) -> Any:
        self.calls.append((schema, include_raw))
        parent = self

        class _Runnable:
            def invoke(self, messages: list[Any]) -> Any:
                parent.seen_messages.append(list(messages))
                idx = parent.invocations
                parent.invocations += 1
                item = parent._responses[idx] if idx < len(parent._responses) else parent._responses[-1]
                if callable(item) and not isinstance(item, (dict, list, str, BaseException)):
                    return item(messages, idx)
                if isinstance(item, BaseException):
                    raise item
                return item

        return _Runnable()


def _sample_postings(count: int = 2) -> list[dict[str, Any]]:
    return [
        {
            "posting_id": f"p-{i}",
            "source": "adzuna",
            "title": f"Data Analyst {i}",
            "company": f"Firm {i}",
            "location_display": "Bengaluru, India",
            "description": "SQL, Python, and Power BI experience required.",
            "description_truncated": False,
            "salary_min": 900000.0,
            "salary_max": 1200000.0,
            "salary_is_predicted": False,
            "inferred_currency": "INR",
            "salary_period": "annual",
            "redirect_url": f"https://www.adzuna.in/details/{i}",
            "created_at": "2026-12-12T00:00:00+00:00",
        }
        for i in range(1, count + 1)
    ]


def _summary_inputs() -> dict[str, Any]:
    return {
        "role": "Data Analyst",
        "location": "Bangalore",
        "analysis_mode": "normal",
        "overall_confidence": "MEDIUM",
        "hiring_outlook": "COMPETITIVE",
        "demand": DemandStats(
            api_total_count=120,
            raw_retrieved_count=20,
            analysed_postings_count=15,
            recent_postings_share_pct=80.0,
        ),
        "compensation": CompensationStats(
            reporting_currency="INR",
            salary_period="annual",
            total_postings_analysed=15,
            salary_available_count=10,
            disclosed_salary_count=10,
            disclosure_pct=66.67,
            median_salary=1000000.0,
            p25_salary=850000.0,
            p75_salary=1250000.0,
            salary_basis_note="10 verified annual closed ranges.",
        ),
        "skills": [
            NormalizedSkillFrequency(
                skill_name="SQL",
                merged_variants=["SQL"],
                posting_count=12,
                posting_share_pct=80.0,
            )
        ],
    }


def test_valid_first_response_makes_single_call_with_no_repair() -> None:
    model = _SequenceStructuredModel(
        [
            {
                "raw": None,
                "parsed": BatchSkillExtraction(
                    items=[
                        PostingSkillExtraction(
                            posting_id="p-1",
                            raw_skills=["Python", "SQL"],
                            extraction_status="ok",
                        )
                    ]
                ),
                "parsing_error": None,
            }
        ]
    )
    batch = split_postings_into_batches(_sample_postings(1)).batches[0]
    items, warnings = extract_batch_skills(batch, structured_llm=model, role_context="Data Analyst")

    assert model.invocations == 1
    assert model.calls == [(BatchSkillExtraction, True)]
    assert warnings == []
    assert [it.posting_id for it in items] == ["p-1"]
    assert items[0].extraction_status == "ok"
    assert items[0].raw_skills == ["Python", "SQL"]


def test_local_json_fence_salvage_recovers_without_extra_llm_call() -> None:
    fenced = (
        "Here is the structured output:\n"
        "```json\n"
        '{"items": [{"posting_id": "p-1", "raw_skills": ["SQL", "Python"], "extraction_status": "ok"}]}\n'
        "```"
    )
    model = _SequenceStructuredModel(
        [
            {
                "raw": AIMessage(content=fenced),
                "parsed": None,
                "parsing_error": ValueError("Wrapper rejected markdown code fence"),
            }
        ]
    )
    batch = split_postings_into_batches(_sample_postings(1)).batches[0]
    items, warnings = extract_batch_skills(batch, structured_llm=model)

    assert model.invocations == 1  # Zero extra LLM calls spent
    assert len(items) == 1
    assert items[0].extraction_status == "ok"
    assert items[0].raw_skills == ["SQL", "Python"]
    assert len(warnings) == 1
    assert "locally" in warnings[0].lower()

    # Plain prose + raw JSON object without code fences also salvages deterministically.
    prose_model = _SequenceStructuredModel(
        [
            {
                "raw": 'Result: {"summary": "Demand spans 15 postings in Bangalore. SQL leads technical requirements."}',
                "parsed": None,
                "parsing_error": ValueError("Trailing prefix"),
            }
        ]
    )
    summary_res = generate_market_summary(**_summary_inputs(), structured_llm=prose_model)
    assert prose_model.invocations == 1
    assert summary_res.used_fallback is False
    assert "Demand spans 15 postings" in summary_res.summary


def test_local_salvage_rejects_multiple_distinct_valid_objects_and_accepts_unambiguous_duplicates() -> None:
    batch = split_postings_into_batches(_sample_postings(1)).batches[0]

    # 1. Two different schema-valid JSON objects inside fenced blocks -> ambiguous -> triggers repair call.
    two_distinct_fences = (
        "Candidate A:\n"
        "```json\n"
        '{"items": [{"posting_id": "p-1", "raw_skills": ["SQL"], "extraction_status": "ok"}]}\n'
        "```\n"
        "Candidate B:\n"
        "```json\n"
        '{"items": [{"posting_id": "p-1", "raw_skills": ["Python"], "extraction_status": "ok"}]}\n'
        "```"
    )
    ambig_fence_model = _SequenceStructuredModel(
        [
            {
                "raw": AIMessage(content=two_distinct_fences),
                "parsed": None,
                "parsing_error": ValueError("Multiple candidate blocks"),
            },
            {
                "raw": None,
                "parsed": BatchSkillExtraction(
                    items=[
                        PostingSkillExtraction(
                            posting_id="p-1",
                            raw_skills=["SQL", "Python"],
                            extraction_status="ok",
                        )
                    ]
                ),
                "parsing_error": None,
            },
        ]
    )
    items, warnings = extract_batch_skills(batch, structured_llm=ambig_fence_model)
    assert ambig_fence_model.invocations == 2  # Did not silently pick either candidate locally
    assert items[0].raw_skills == ["SQL", "Python"]
    assert any("bounded repair" in w.lower() for w in warnings)

    # 2. Two different schema-valid JSON objects inline in prose without fences -> ambiguous -> rejected locally.
    two_distinct_inline = (
        '{"summary": "First valid two-sentence summary. Everything looks stable."} '
        '{"summary": "Second valid two-sentence summary. Completely different."}'
    )
    ambig_inline_model = _SequenceStructuredModel(
        [
            {"raw": two_distinct_inline, "parsed": None, "parsing_error": ValueError("Multiple objects")},
            {"raw": two_distinct_inline, "parsed": None, "parsing_error": ValueError("Still ambiguous")},
        ]
    )
    ambig_summary = generate_market_summary(**_summary_inputs(), structured_llm=ambig_inline_model)
    assert ambig_inline_model.invocations == 2
    assert ambig_summary.used_fallback is True

    # 3. One schema-valid JSON object + one invalid JSON object -> exactly one valid object -> salvaged locally!
    one_valid_one_invalid = (
        'Invalid attempt: {"wrong_key": 123}\n'
        "Corrected JSON:\n"
        '```json\n{"items": [{"posting_id": "p-1", "raw_skills": ["Tableau"], "extraction_status": "ok"}]}\n```'
    )
    mixed_model = _SequenceStructuredModel(
        [
            {"raw": one_valid_one_invalid, "parsed": None, "parsing_error": ValueError("Mixed blocks")}
        ]
    )
    mixed_items, mixed_warnings = extract_batch_skills(batch, structured_llm=mixed_model)
    assert mixed_model.invocations == 1  # Zero extra LLM call needed
    assert mixed_items[0].extraction_status == "ok"
    assert mixed_items[0].raw_skills == ["Tableau"]
    assert len(mixed_warnings) == 1 and "locally" in mixed_warnings[0].lower()

    # 4. Multiple fenced blocks containing the exact same schema-valid JSON object -> unambiguous -> salvaged locally!
    same_object_repeated = (
        "```json\n"
        '{"items": [{"posting_id": "p-1", "raw_skills": ["SQL"], "extraction_status": "ok"}]}\n'
        "```\n"
        "```json\n"
        '{"items": [{"raw_skills": ["SQL"], "posting_id": "p-1", "extraction_status": "ok"}]}\n'
        "```"
    )
    dup_model = _SequenceStructuredModel(
        [
            {"raw": same_object_repeated, "parsed": None, "parsing_error": ValueError("Repeated blocks")}
        ]
    )
    dup_items, dup_warnings = extract_batch_skills(batch, structured_llm=dup_model)
    assert dup_model.invocations == 1
    assert dup_items[0].extraction_status == "ok"
    assert dup_items[0].raw_skills == ["SQL"]
    assert len(dup_warnings) == 1 and "locally" in dup_warnings[0].lower()


def test_malformed_first_response_triggers_single_llm_repair_and_succeeds() -> None:
    valid_batch = BatchSkillExtraction(
        items=[
            PostingSkillExtraction(posting_id="p-1", raw_skills=["SQL"], extraction_status="ok"),
            PostingSkillExtraction(posting_id="p-2", raw_skills=["Python"], extraction_status="ok"),
        ]
    )
    model = _SequenceStructuredModel(
        [
            {"raw": '{"items": [', "parsed": None, "parsing_error": ValueError("truncated JSON")},
            {"raw": None, "parsed": valid_batch, "parsing_error": None},
        ]
    )
    batch = split_postings_into_batches(_sample_postings(2)).batches[0]
    items, warnings = extract_batch_skills(batch, structured_llm=model, role_context="Data Analyst")

    assert model.invocations == 2
    assert len(model.seen_messages[1]) == len(model.seen_messages[0]) + 1
    repair_msg = model.seen_messages[1][-1]
    assert isinstance(repair_msg, HumanMessage)
    assert "BatchSkillExtraction" in repair_msg.content
    assert "do not invent" in repair_msg.content.lower()

    assert [it.posting_id for it in items] == ["p-1", "p-2"]
    assert all(it.extraction_status == "ok" for it in items)
    assert any("bounded repair" in w.lower() for w in warnings)


def test_pydantic_validation_failure_followed_by_successful_repair() -> None:
    model = _SequenceStructuredModel(
        [
            {"items": [{"posting_id": 123, "raw_skills": "not-a-list"}]},
            {
                "raw": None,
                "parsed": BatchSkillExtraction(
                    items=[
                        PostingSkillExtraction(posting_id="p-1", raw_skills=["SQL"], extraction_status="ok"),
                        PostingSkillExtraction(posting_id="p-2", raw_skills=["Tableau"], extraction_status="ok"),
                    ]
                ),
                "parsing_error": None,
            },
        ]
    )
    batch = split_postings_into_batches(_sample_postings(2)).batches[0]
    items, warnings = extract_batch_skills(batch, structured_llm=model)

    assert model.invocations == 2
    assert [it.posting_id for it in items] == ["p-1", "p-2"]
    assert items[0].raw_skills == ["SQL"]
    assert items[1].raw_skills == ["Tableau"]
    assert any("bounded repair" in w.lower() for w in warnings)

    # Summary ValidationError also recovers on bounded repair.
    summary_model = _SequenceStructuredModel(
        [
            {"unexpected_key": "bad"},
            {
                "raw": None,
                "parsed": MarketSummaryOutput(
                    summary=(
                        "Analysis of 15 postings in Bangalore shows strong SQL demand. "
                        "Employer-disclosed annual pay centers at INR 1,000,000."
                    )
                ),
                "parsing_error": None,
            },
        ]
    )
    summary_res = generate_market_summary(**_summary_inputs(), structured_llm=summary_model)
    assert summary_model.invocations == 2
    assert summary_res.used_fallback is False
    assert any("bounded repair" in w.lower() for w in summary_res.warnings)


def test_repeated_malformed_responses_stop_at_retry_limit_and_degrade_cleanly() -> None:
    always_bad = _SequenceStructuredModel(
        [
            {"raw": '{"items": [', "parsed": None, "parsing_error": ValueError("bad json 1")},
            {"raw": "still broken", "parsed": None, "parsing_error": ValueError("bad json 2")},
            {"raw": "should never reach", "parsed": None, "parsing_error": ValueError("bad json 3")},
        ]
    )
    batch = split_postings_into_batches(_sample_postings(2)).batches[0]
    items, warnings = extract_batch_skills(batch, structured_llm=always_bad)

    assert DEFAULT_STRUCTURED_REPAIR_ATTEMPTS == 1
    assert always_bad.invocations == 2  # 1 initial + 1 repair
    assert [it.posting_id for it in items] == ["p-1", "p-2"]
    assert all(it.extraction_status == "failed" and it.raw_skills == [] for it in items)
    assert any("degraded cleanly" in w.lower() for w in warnings)

    # Explicit max_repair_attempts=2 runs 1 + 2 = 3 calls max.
    model_two = _SequenceStructuredModel(
        [
            {"raw": "bad 1", "parsed": None, "parsing_error": ValueError("err 1")},
            {"raw": "bad 2", "parsed": None, "parsing_error": ValueError("err 2")},
            {"raw": "bad 3", "parsed": None, "parsing_error": ValueError("err 3")},
            {"raw": "bad 4", "parsed": None, "parsing_error": ValueError("err 4")},
        ]
    )
    with pytest.raises(StructuredOutputMalformedError) as exc_info:
        invoke_structured_with_repair(
            model_two,
            [SystemMessage(content="sys"), HumanMessage(content="usr")],
            schema=BatchSkillExtraction,
            max_repair_attempts=2,
        )
    assert model_two.invocations == 3
    assert exc_info.value.attempts_made == 3


@pytest.mark.parametrize(
    "exc",
    [
        RuntimeError("Upstream provider internal error"),
        RuntimeError("429 RESOURCE_EXHAUSTED quota exceeded"),
        TimeoutError("Read timed out after 60s"),
        ConnectionError("503 Service Unavailable"),
        PermissionError("401 UNAUTHENTICATED"),
    ],
)
def test_runtime_429_timeout_and_connection_exceptions_fail_immediately(exc: Exception) -> None:
    model = _SequenceStructuredModel([exc, {"raw": None, "parsed": BatchSkillExtraction(items=[]), "parsing_error": None}])
    batch = split_postings_into_batches(_sample_postings(2)).batches[0]

    items, warnings = extract_batch_skills(
        batch,
        structured_llm=model,
        max_repair_attempts=2,
    )
    assert model.invocations == 1  # Zero retry multiplication on transport/provider failures
    assert [it.posting_id for it in items] == ["p-1", "p-2"]
    assert all(it.extraction_status == "failed" for it in items)
    assert len(warnings) == 1

    # Direct helper call also propagates immediately on the first invocation.
    direct_model = _SequenceStructuredModel([exc])
    with pytest.raises(type(exc)):
        _invoke_structured_batch(direct_model, [HumanMessage(content="extract")], max_repair_attempts=2)
    assert direct_model.invocations == 1

    # Summary path also executes exactly 1 call on transport/quota failures.
    sum_model = _SequenceStructuredModel([exc])
    sum_res = generate_market_summary(
        **_summary_inputs(),
        structured_llm=sum_model,
        max_repair_attempts=2,
    )
    assert sum_model.invocations == 1
    assert sum_res.used_fallback is True
    assert len(sum_res.warnings) == 1


def test_create_gemini_chat_model_keeps_sdk_retries_at_one() -> None:
    captured_kwargs: dict[str, Any] = {}

    class _DummyChatModel:
        def __init__(self, **kwargs: Any) -> None:
            captured_kwargs.update(kwargs)

    settings = Settings(
        adzuna_app_id=SecretStr("test_app_id"),
        adzuna_app_key=SecretStr("test_app_key"),
        gemini_api_key=SecretStr("AIzaDummyTestKey123456789"),
    )
    create_gemini_chat_model(settings, model_cls=_DummyChatModel)
    assert DEFAULT_GEMINI_MAX_RETRIES == 1
    assert captured_kwargs["max_retries"] == 1


def test_missing_unexpected_and_duplicate_posting_ids_do_not_trigger_extra_calls() -> None:
    messy_batch = BatchSkillExtraction(
        items=[
            PostingSkillExtraction(posting_id="p-1", raw_skills=["Python"], extraction_status="ok"),
            PostingSkillExtraction(posting_id="p-1", raw_skills=["SQL"], extraction_status="ok"),
            PostingSkillExtraction(posting_id="ghost-999", raw_skills=["Rust"], extraction_status="ok"),
        ]
    )
    model = _SequenceStructuredModel([{"raw": None, "parsed": messy_batch, "parsing_error": None}])
    batch = split_postings_into_batches(_sample_postings(2)).batches[0]
    items, warnings = extract_batch_skills(batch, structured_llm=model)

    assert model.invocations == 1  # Schema-valid partial batch is not retried
    assert [it.posting_id for it in items] == ["p-1", "p-2"]
    assert items[0].raw_skills == ["Python", "SQL"]
    assert items[1].extraction_status == "failed"
    assert any("ghost-999" in w for w in warnings)
    assert any("duplicate" in w.lower() for w in warnings)
    assert any("p-2" in w and "missing" in w.lower() for w in warnings)


def test_secret_redaction_in_repair_prompts_and_failure_warnings() -> None:
    secret_a = "AIzaSecretTokenLeakCheck987654"
    secret_b = "custom_adzuna_secret_value_abc"

    model = _SequenceStructuredModel(
        [
            {
                "raw": f"malformed text key={secret_a}",
                "parsed": None,
                "parsing_error": ValueError(f"GEMINI_API_KEY={secret_a} secret={secret_b}"),
            },
            {
                "raw": f"still broken {secret_a}",
                "parsed": None,
                "parsing_error": ValueError(f"failed with api_key={secret_b}"),
            },
        ]
    )
    batch = split_postings_into_batches(_sample_postings(1)).batches[0]
    items, warnings = extract_batch_skills(batch, structured_llm=model)

    assert model.invocations == 2
    repair_prompt = model.seen_messages[1][-1].content
    assert secret_a not in repair_prompt
    assert secret_b not in repair_prompt
    assert REDACTED_PLACEHOLDER in repair_prompt

    for warning in warnings:
        assert secret_a not in warning
        assert secret_b not in warning
    assert secret_a not in (items[0].extraction_warning or "")
    assert secret_b not in (items[0].extraction_warning or "")


@pytest.mark.parametrize("bad_limit", [True, False, -1, MAX_STRUCTURED_REPAIR_ATTEMPTS + 1, "1", 1.5])
def test_repair_configuration_validation_rejects_booleans_and_out_of_bounds(bad_limit: Any) -> None:
    with pytest.raises(LLMConfigurationError):
        validate_repair_attempts(bad_limit)
    with pytest.raises(LLMConfigurationError):
        invoke_structured_with_repair(
            _SequenceStructuredModel([]),
            [HumanMessage(content="x")],
            schema=BatchSkillExtraction,
            max_repair_attempts=bad_limit,
        )
    batch = split_postings_into_batches(_sample_postings(1)).batches[0]
    with pytest.raises(LLMConfigurationError):
        extract_batch_skills(
            batch,
            structured_llm=_SequenceStructuredModel([]),
            max_repair_attempts=bad_limit,
        )
    with pytest.raises(LLMConfigurationError):
        make_skill_extractor_node(_SequenceStructuredModel([]), max_repair_attempts=bad_limit)
    with pytest.raises(LLMConfigurationError):
        generate_market_summary(**_summary_inputs(), max_repair_attempts=bad_limit)


def test_repaired_and_failed_results_compatible_with_analytics_brief_and_checkpoint() -> None:
    postings = _sample_postings(12)

    def _mock_fetcher(_state: Any) -> dict[str, object]:
        return {
            "current_stage": "job_fetcher",
            "api_total_count": len(postings),
            "api_requests_made": 1,
            "raw_retrieval_batches": {"r0_q0_p1": postings},
        }

    # Attempt 1 returns malformed JSON, attempt 2 recovers cleanly via bounded repair.
    repaired_items = [
        PostingSkillExtraction(
            posting_id=p["posting_id"],
            raw_skills=["Python", "SQL"],
            extraction_status="ok",
        )
        for p in postings
    ]
    repair_skill_model = _SequenceStructuredModel(
        [
            {"raw": '{"items": [', "parsed": None, "parsing_error": ValueError("bad json")},
            {"raw": None, "parsed": BatchSkillExtraction(items=repaired_items), "parsing_error": None},
        ]
    )
    summary_model = _SequenceStructuredModel(
        [
            {
                "raw": None,
                "parsed": MarketSummaryOutput(
                    summary=(
                        "Analysis of 12 Data Analyst postings in Bengaluru highlights consistent SQL and Python demand. "
                        "Employer-disclosed annual pay centers at INR 1,050,000 across listings."
                    )
                ),
                "parsing_error": None,
            }
        ]
    )

    runner = TalentMarketScoutRunner(
        job_fetcher=_mock_fetcher,
        skill_extractor_llm=repair_skill_model,
        brief_generator_llm=summary_model,
    )
    res = runner.start_run(
        thread_id="task70-repaired-e2e",
        raw_request={"role": "Data Analyst", "location": "Bengaluru", "currency": "INR"},
    )
    assert res.interrupted is False
    assert res.market_brief is not None
    assert repair_skill_model.invocations == 2
    assert res.state["skill_batches_total"] == 1
    assert res.state["skill_batches_completed"] == 1
    assert len(res.state["extracted_posting_skills"]) == 12
    assert any("bounded repair" in w.lower() for w in res.state["skill_extraction_warnings"])
    assert res.market_brief.skills[0].posting_count == 12
    assert_brief_evidence_integrity(
        res.market_brief,
        res.state["filtered_postings"],
        verified_disclosed_salary_count=12,
    )

    # Checkpoint state preserves PostingSkillExtraction types cleanly.
    snap = get_thread_state(runner.graph, thread_id="task70-repaired-e2e")
    assert type(snap.values["extracted_posting_skills"][0]) is PostingSkillExtraction

    # Repeated malformed output hits retry limit (2 calls) and flows cleanly as degraded failed extraction.
    failed_skill_model = _SequenceStructuredModel(
        [
            {"raw": "bad 1", "parsed": None, "parsing_error": ValueError("broken 1")},
            {"raw": "bad 2", "parsed": None, "parsing_error": ValueError("broken 2")},
        ]
    )
    compiled_fail = compile_graph(
        job_fetcher=_mock_fetcher,
        skill_extractor_llm=failed_skill_model,
        brief_generator_llm=summary_model,
    )
    fail_state = compiled_fail.invoke(
        create_initial_state(
            {"raw_request": {"role": "Data Analyst", "location": "Bengaluru", "currency": "INR"}}
        ),
        config=build_thread_config("task70-failed-e2e"),
    )
    assert failed_skill_model.invocations == 2
    assert fail_state["skill_batches_completed"] == 1
    assert all(
        item.extraction_status == "failed"
        for item in fail_state["extracted_posting_skills"]
    )
    assert fail_state["market_brief"].skills == []
    assert fail_state["market_brief"].overall_confidence != "HIGH"


def test_summary_sentence_count_and_nan_fallback_remain_single_attempt() -> None:
    short_model = _SequenceStructuredModel(
        [
            {
                "raw": None,
                "parsed": MarketSummaryOutput(summary="Only one short sentence."),
                "parsing_error": None,
            }
        ]
    )
    short_res = generate_market_summary(**_summary_inputs(), structured_llm=short_model)
    assert short_model.invocations == 1
    assert short_res.used_fallback is True
    assert 2 <= count_sentences(short_res.summary) <= 3
    assert any("expected 2-3" in w for w in short_res.warnings)

    nan_model = _SequenceStructuredModel(
        [
            {
                "raw": None,
                "parsed": MarketSummaryOutput(
                    summary="Median salary is NaN across 15 postings. Further market pay data is unavailable."
                ),
                "parsing_error": None,
            }
        ]
    )
    nan_res = generate_market_summary(**_summary_inputs(), structured_llm=nan_model)
    assert nan_model.invocations == 1
    assert nan_res.used_fallback is True
    assert 2 <= count_sentences(nan_res.summary) <= 3
    assert any("invalid placeholder text" in w for w in nan_res.warnings)
