"""Unit tests for Task 50 evidence-grounded 2-3 sentence market summary generation."""

from __future__ import annotations

from typing import Any

from talent_scout.prompts.brief_synthesis import (
    MarketSummaryOutput,
    build_brief_summary_messages,
)
from talent_scout.schemas.analytics import (
    CompensationStats,
    DemandStats,
    EmployerCount,
    NormalizedSkillFrequency,
)
from talent_scout.services.summary import (
    build_deterministic_summary_fallback,
    count_sentences,
    generate_market_summary,
    is_valid_summary_length,
)


class _FakeRunner:
    def __init__(self, payload: Any) -> None:
        self._payload = payload

    def invoke(self, _messages: list[Any]) -> Any:
        if callable(self._payload):
            return self._payload()
        return self._payload


class _FakeModel:
    def __init__(self, payload: Any) -> None:
        self._payload = payload
        self.calls: list[tuple[Any, bool]] = []

    def with_structured_output(self, schema: Any, *, include_raw: bool = False) -> _FakeRunner:
        self.calls.append((schema, include_raw))
        return _FakeRunner(self._payload)


def _sample_inputs(
    *,
    analysed: int = 42,
    median: float | None = 1000000.0,
    disclosed: int = 20,
    predicted: int = 0,
) -> dict[str, Any]:
    return {
        "role": "Data Analyst",
        "location": "Bangalore",
        "analysis_mode": "normal" if analysed >= 10 else ("degraded_sparse" if analysed > 0 else "degraded_zero"),
        "overall_confidence": "MEDIUM" if analysed >= 10 else "LOW",
        "hiring_outlook": "COMPETITIVE",
        "demand": DemandStats(
            api_total_count=634,
            raw_retrieved_count=50 if analysed > 0 else 0,
            analysed_postings_count=analysed,
            recent_postings_share_pct=85.7 if analysed > 0 else None,
            top_employers=(
                [EmployerCount(employer="FinTech Labs", posting_count=4, share_pct=9.52)]
                if analysed > 0
                else []
            ),
        ),
        "compensation": CompensationStats(
            reporting_currency="INR" if median is not None else None,
            salary_period="annual" if median is not None else "unknown",
            total_postings_analysed=analysed,
            salary_available_count=disclosed + predicted,
            disclosed_salary_count=disclosed,
            predicted_salary_count=predicted,
            disclosure_pct=round((disclosed / analysed) * 100.0, 2) if analysed > 0 else 0.0,
            predicted_share_pct=round((predicted / analysed) * 100.0, 2) if analysed > 0 else 0.0,
            median_salary=median,
            p25_salary=800000.0 if median is not None else None,
            p75_salary=1350000.0 if median is not None else None,
            salary_basis_note="Test compensation basis.",
        ),
        "skills": (
            [
                NormalizedSkillFrequency(
                    skill_name="SQL",
                    merged_variants=["SQL"],
                    posting_count=min(30, analysed),
                    posting_share_pct=71.43,
                )
            ]
            if analysed > 0
            else []
        ),
    }


def test_sentence_counter_respects_decimals_and_checks_2_to_3_bounds() -> None:
    text = (
        "Demand across 42 unique postings shows 40.91% disclosed INR compensation. "
        "SQL is requested frequently across employers. Hiring outlook is COMPETITIVE."
    )
    assert count_sentences(text) == 3
    assert is_valid_summary_length(text) is True
    assert is_valid_summary_length("Only one sentence.") is False
    assert is_valid_summary_length("One. Two. Three. Four.") is False


def test_mocked_llm_generates_grounded_2_to_3_sentence_summary() -> None:
    inputs = _sample_inputs()
    expected = (
        "Research across 42 unique Data Analyst postings in Bangalore indicates steady multi-employer hiring. "
        "Employer-disclosed INR pay centers at 1,000,000 annually with SQL leading technical skill demand."
    )
    model = _FakeModel(
        {
            "raw": None,
            "parsed": MarketSummaryOutput(summary=expected),
            "parsing_error": None,
        }
    )

    result = generate_market_summary(**inputs, structured_llm=model)
    assert model.calls == [(MarketSummaryOutput, True)]
    assert result.used_fallback is False
    assert result.warnings == []
    assert result.summary == expected
    assert is_valid_summary_length(result.summary)


def test_invalid_sentence_count_or_parsing_error_triggers_deterministic_fallback() -> None:
    inputs = _sample_inputs()
    too_long = _FakeModel(
        {
            "raw": None,
            "parsed": MarketSummaryOutput(summary="One. Two. Three. Four."),
            "parsing_error": None,
        }
    )
    res_long = generate_market_summary(**inputs, structured_llm=too_long)
    assert res_long.used_fallback is True
    assert is_valid_summary_length(res_long.summary)
    assert "42 unique relevant posting(s)" in res_long.summary

    secret = "AIzaFakeSecretSummaryKey999"
    boom_model = _FakeModel(lambda: (_ for _ in ()).throw(RuntimeError(f"failed key={secret}")))
    res_err = generate_market_summary(**inputs, structured_llm=boom_model)
    assert res_err.used_fallback is True
    assert is_valid_summary_length(res_err.summary)
    assert all(secret not in w for w in res_err.warnings)


def test_degraded_zero_sparse_and_predicted_heavy_summaries_stay_honest() -> None:
    zero_res = generate_market_summary(**_sample_inputs(analysed=0, median=None, disclosed=0))
    assert zero_res.used_fallback is True
    assert is_valid_summary_length(zero_res.summary)
    assert "Zero relevant job postings" in zero_res.summary

    sparse_res = generate_market_summary(**_sample_inputs(analysed=3, median=None, disclosed=0, predicted=3))
    assert sparse_res.used_fallback is True
    assert is_valid_summary_length(sparse_res.summary)
    assert "LOW directional confidence" in sparse_res.summary
    assert "Adzuna-predicted" in sparse_res.summary

    fallback = build_deterministic_summary_fallback(**_sample_inputs())
    assert is_valid_summary_length(fallback)


def test_summary_prompt_excludes_api_count_conflation_and_passes_verified_payload() -> None:
    inputs = _sample_inputs()
    messages = build_brief_summary_messages(**inputs)
    assert len(messages) == 2
    assert "2 to 3" in messages[0].content
    assert '"analysed_postings_count": 42' in messages[1].content
    assert '"api_total_count": 634' in messages[1].content
