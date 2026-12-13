"""Unit and graph-integration tests for structured per-posting skill extraction (Task 45)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from talent_scout.graph import build_thread_config, compile_graph
from talent_scout.nodes.skill_extractor import extract_batch_skills, make_skill_extractor_node
from talent_scout.prompts.skill_extraction import build_skill_extraction_messages
from talent_scout.schemas.skills import BatchSkillExtraction, PostingSkillExtraction
from talent_scout.schemas.state import create_initial_state
from talent_scout.services.batching import split_postings_into_batches

PROJECT_ROOT = Path(__file__).resolve().parents[2]
GEMINI_STRUCTURED_FIXTURE = PROJECT_ROOT / "tests" / "fixtures" / "gemini" / "structured_output.json"


class _FakeRunnable:
    def __init__(self, handler: Any) -> None:
        self._handler = handler

    def invoke(self, messages: list[Any]) -> dict[str, Any]:
        return self._handler(messages)


class _FakeStructuredModel:
    """Fake chat model verifying ``.with_structured_output(BatchSkillExtraction, include_raw=True)``."""

    def __init__(self, handler: Any) -> None:
        self._handler = handler
        self.calls: list[tuple[Any, bool]] = []
        self.invocations: int = 0

    def with_structured_output(self, schema: Any, *, include_raw: bool = False) -> _FakeRunnable:
        self.calls.append((schema, include_raw))

        def _run(messages: list[Any]) -> dict[str, Any]:
            self.invocations += 1
            return self._handler(messages, self.invocations)

        return _FakeRunnable(_run)


def _sample_posting(
    posting_id: str,
    *,
    title: str = "Data Analyst",
    description: str = "SQL, Python, and Tableau required.",
    description_truncated: bool = False,
) -> dict[str, Any]:
    return {
        "posting_id": posting_id,
        "source": "adzuna",
        "title": title,
        "company": "Acme Corp",
        "location": "Bengaluru",
        "description": description,
        "description_truncated": description_truncated,
        "salary_period": "unknown",
        "salary_is_predicted": None,
        "currency": "INR",
        "currency_inferred": True,
    }


def test_with_structured_output_uses_include_raw_and_preserves_fixture_shape() -> None:
    fixture = json.loads(GEMINI_STRUCTURED_FIXTURE.read_text(encoding="utf-8"))
    fixture_skills = list(fixture["parsed"]["skills"])
    assert fixture_skills == ["Python", "SQL", "Power BI"]

    def _handler(_messages: list[Any], _call_idx: int) -> dict[str, Any]:
        return {
            "raw": fixture["raw_message"],
            "parsed": BatchSkillExtraction(
                items=[
                    PostingSkillExtraction(
                        posting_id="p-1",
                        raw_skills=fixture_skills,
                        extraction_status="ok",
                    )
                ]
            ),
            "parsing_error": None,
        }

    model = _FakeStructuredModel(_handler)
    batch_plan = split_postings_into_batches([_sample_posting("p-1")])
    items, warnings = extract_batch_skills(
        batch_plan.batches[0],
        structured_llm=model,
        role_context="Data Analyst",
    )

    assert model.calls == [(BatchSkillExtraction, True)]
    assert warnings == []
    assert len(items) == 1
    assert items[0].posting_id == "p-1"
    assert items[0].raw_skills == ["Python", "SQL", "Power BI"]
    assert items[0].extraction_status == "ok"


def test_batched_extraction_above_200_postings_processes_all_batches() -> None:
    postings = [_sample_posting(f"p-{idx}") for idx in range(210)]

    def _handler(messages: list[Any], _call_idx: int) -> dict[str, Any]:
        human_content = messages[1].content
        postings_json = json.loads(human_content.split(":\n", 1)[1])
        items = [
            PostingSkillExtraction(
                posting_id=p["posting_id"],
                raw_skills=["SQL", "Python"],
                extraction_status="ok",
            )
            for p in postings_json
        ]
        return {"raw": None, "parsed": BatchSkillExtraction(items=items), "parsing_error": None}

    model = _FakeStructuredModel(_handler)
    node = make_skill_extractor_node(model)

    state = create_initial_state(
        {"role": "Data Analyst", "location": "Bengaluru", "filtered_postings": postings, "analysis_mode": "full"}
    )

    updates = node(state)

    assert model.invocations == 5
    assert updates["batch_mode_required"] is True
    assert updates["skill_batches_total"] == 5
    assert updates["skill_batches_completed"] == 5
    assert len(updates["extracted_posting_skills"]) == 210
    assert all(item.extraction_status == "ok" for item in updates["extracted_posting_skills"])
    assert updates["current_stage"] == "skill_extractor"


def test_skips_degraded_zero_and_empty_postings_without_llm_call() -> None:
    def _never_called(_messages: list[Any], _call_idx: int) -> dict[str, Any]:
        raise AssertionError("LLM must not be invoked on degraded_zero or empty postings.")

    model = _FakeStructuredModel(_never_called)
    node = make_skill_extractor_node(model)

    state_zero = create_initial_state(
        {"role": "Data Analyst", "location": "Indore", "analysis_mode": "degraded_zero", "filtered_postings": []}
    )
    assert node(state_zero) == {"current_stage": "skill_extractor"}

    state_empty = create_initial_state(
        {"role": "Data Analyst", "location": "Indore", "analysis_mode": "degraded_sparse", "filtered_postings": []}
    )
    assert node(state_empty) == {"current_stage": "skill_extractor"}
    assert model.invocations == 0


def test_status_normalization_handles_truncated_empty_missing_unexpected_and_duplicate() -> None:
    postings = [
        _sample_posting("p-trunc", description="Truncated snippet...", description_truncated=True),
        _sample_posting("p-empty", description="   ", description_truncated=False),
        _sample_posting("p-missing", description="SQL and Power BI"),
    ]
    batch = split_postings_into_batches(postings).batches[0]

    def _handler(_messages: list[Any], _call_idx: int) -> dict[str, Any]:
        return {
            "raw": None,
            "parsed": BatchSkillExtraction(
                items=[
                    PostingSkillExtraction(
                        posting_id="p-trunc",
                        raw_skills=["SQL"],
                        extraction_status="ok",
                    ),
                    PostingSkillExtraction(
                        posting_id="p-trunc",
                        raw_skills=["Python"],
                        extraction_status="ok",
                    ),
                    PostingSkillExtraction(
                        posting_id="p-empty",
                        raw_skills=[],
                        extraction_status="ok",
                    ),
                    PostingSkillExtraction(
                        posting_id="p-hallucinated",
                        raw_skills=["Rust"],
                        extraction_status="ok",
                    ),
                ]
            ),
            "parsing_error": None,
        }

    model = _FakeStructuredModel(_handler)
    items, warnings = extract_batch_skills(batch, structured_llm=model, role_context="Data Analyst")

    by_id = {item.posting_id: item for item in items}
    assert set(by_id) == {"p-trunc", "p-empty", "p-missing"}
    assert by_id["p-trunc"].extraction_status == "partial"
    assert by_id["p-trunc"].raw_skills == ["SQL", "Python"]
    assert by_id["p-empty"].extraction_status == "empty_description"
    assert by_id["p-missing"].extraction_status == "failed"
    assert len(warnings) == 3  # duplicate merge, unexpected id, missing id


def test_parsing_error_and_exception_degrade_cleanly_and_redact_secrets() -> None:
    postings = [_sample_posting("p-1"), _sample_posting("p-2")]
    batch = split_postings_into_batches(postings).batches[0]

    parsing_err_model = _FakeStructuredModel(
        lambda _m, _i: {"raw": "bad json", "parsed": None, "parsing_error": ValueError("bad json")}
    )
    items, warnings = extract_batch_skills(batch, structured_llm=parsing_err_model)
    assert all(item.extraction_status == "failed" for item in items)
    assert any("parsing_error" in msg for msg in warnings)

    secret_token = "AIzaFakeSecretKey1234567890"

    def _boom(_messages: list[Any], _call_idx: int) -> dict[str, Any]:
        raise RuntimeError(f"upstream failed with GEMINI_API_KEY={secret_token}")

    exc_model = _FakeStructuredModel(_boom)
    items2, warnings2 = extract_batch_skills(batch, structured_llm=exc_model)
    assert all(item.extraction_status == "failed" for item in items2)
    assert all(secret_token not in msg for msg in warnings2)
    assert all(secret_token not in (item.extraction_warning or "") for item in items2)


def test_prompt_builder_marks_truncated_snippets_explicitly() -> None:
    messages = build_skill_extraction_messages(
        [_sample_posting("p-1", description_truncated=True)],
        role_context="Data Analyst",
        batch_id="batch_1",
    )
    assert len(messages) == 2
    assert '"description_truncated": true' in messages[1].content
    assert "partial" in messages[0].content


def test_graph_executes_injected_skill_extractor_with_memory_saver() -> None:
    def _mock_job_fetcher(_state: Any) -> dict[str, object]:
        postings = [
            {
                **_sample_posting("g-1", title="Data Analyst", description="Need Python and SQL experience"),
                "company": "Company 1",
            },
            {
                **_sample_posting(
                    "g-2",
                    title="Data Analyst",
                    description="Need Tableau and Excel",
                    description_truncated=True,
                ),
                "company": "Company 2",
            },
        ]
        # Pad with additional relevant postings so sufficiency check proceeds straight to skill_extractor.
        postings.extend(
            {
                **_sample_posting(f"g-{idx}", title="Data Analyst", description=f"SQL analytics role {idx}"),
                "company": f"Company {idx}",
            }
            for idx in range(3, 19)
        )
        return {
            "current_stage": "job_fetcher",
            "api_total_count": len(postings),
            "api_requests_made": 1,
            "raw_retrieval_batches": {"r0_data_analyst_bengaluru": postings},
        }

    def _handler(messages: list[Any], _call_idx: int) -> dict[str, Any]:
        postings_json = json.loads(messages[1].content.split(":\n", 1)[1])
        items = [
            PostingSkillExtraction(
                posting_id=p["posting_id"],
                raw_skills=(
                    ["Python", "SQL"]
                    if p["posting_id"] == "g-1"
                    else ["Tableau", "Excel"]
                    if p["posting_id"] == "g-2"
                    else ["SQL"]
                ),
                extraction_status="ok",
            )
            for p in postings_json
        ]
        return {
            "raw": None,
            "parsed": BatchSkillExtraction(items=items),
            "parsing_error": None,
        }

    model = _FakeStructuredModel(_handler)
    graph = compile_graph(
        job_fetcher=_mock_job_fetcher,
        skill_extractor_llm=model,
    )
    config = build_thread_config("skill-extract-thread-1")
    initial = create_initial_state(
        {"raw_request": {"role": "Data Analyst", "location": "Bengaluru"}}
    )
    final_state = graph.invoke(initial, config=config)

    assert len(final_state["extracted_posting_skills"]) == 18
    by_id = {item.posting_id: item for item in final_state["extracted_posting_skills"]}
    assert by_id["g-1"].extraction_status == "ok"
    assert by_id["g-2"].extraction_status == "partial"
    assert final_state["skill_batches_completed"] == 1
