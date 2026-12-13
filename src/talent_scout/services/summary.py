"""Evidence-grounded 2-3 sentence Section A market summary service (Task 50, PRD §5A)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import re
from typing import Any

from pydantic import ValidationError

from talent_scout.prompts.brief_synthesis import (
    MarketSummaryOutput,
    build_brief_summary_messages,
)
from talent_scout.schemas.analytics import (
    CompensationStats,
    DemandStats,
    NormalizedSkillFrequency,
)
from talent_scout.schemas.state import AnalysisMode, ConfidenceTag, HiringOutlookLabel
from talent_scout.utils.redaction import redact_secrets

# Matches sentence terminators while avoiding splits inside decimal numbers (e.g., 40.91%).
_SENTENCE_SPLIT_RE = re.compile(r"(?<!\d)[.!?]+(?:\s+|$)")


@dataclass(frozen=True)
class SummaryGenerationResult:
    """Grounded Section A summary paired with source provenance and fallback warnings."""

    summary: str
    used_fallback: bool
    warnings: list[str]


def count_sentences(text: str) -> int:
    """Count non-empty sentences cleanly without splitting on numeric decimals."""
    collapsed = re.sub(r"\s+", " ", text.strip())
    if not collapsed:
        return 0
    parts = [part.strip() for part in _SENTENCE_SPLIT_RE.split(collapsed) if part.strip()]
    return len(parts)


def is_valid_summary_length(text: str, *, min_sentences: int = 2, max_sentences: int = 3) -> bool:
    """Return True when ``text`` contains between ``min_sentences`` and ``max_sentences``."""
    count = count_sentences(text)
    return min_sentences <= count <= max_sentences


def build_deterministic_summary_fallback(
    *,
    role: str,
    location: str,
    analysis_mode: AnalysisMode,
    overall_confidence: ConfidenceTag,
    hiring_outlook: HiringOutlookLabel,
    demand: DemandStats,
    compensation: CompensationStats,
    skills: Sequence[NormalizedSkillFrequency],
) -> str:
    """Construct a factual 2-3 sentence summary strictly from verified Python metrics."""
    clean_role = role.strip() or "the requested role"
    clean_loc = location.strip() or "the target location"
    analysed = demand.analysed_postings_count

    if analysis_mode == "degraded_zero" or analysed == 0:
        return (
            f"Zero relevant job postings were retrieved for {clean_role} in {clean_loc} after "
            "maximum search broadening attempts. Because no verified posting dataset is available, "
            "compensation and skill benchmarks cannot be established cleanly. "
            f"The brief assigns a conservative {hiring_outlook} baseline outlook with "
            f"{overall_confidence} confidence."
        )

    if analysis_mode == "degraded_sparse":
        sentence_1 = (
            f"Market data for {clean_role} in {clean_loc} is limited to {analysed} unique "
            "relevant posting(s) after search broadening, so findings carry LOW directional "
            "confidence."
        )
    else:
        sentence_1 = (
            f"Active market research for {clean_role} in {clean_loc} is based on {analysed} "
            f"unique relevant posting(s) ({overall_confidence} overall confidence)."
        )

    if (
        compensation.median_salary is not None
        and compensation.reporting_currency is not None
        and compensation.disclosed_salary_count > 0
    ):
        sentence_2 = (
            f"Employer-disclosed {compensation.salary_period} pay ({compensation.disclosure_pct:.1f}% "
            f"disclosure across {compensation.disclosed_salary_count} posting(s)) centers at "
            f"{compensation.reporting_currency} {compensation.median_salary:,.0f} median."
        )
    elif compensation.predicted_salary_count > 0:
        sentence_2 = (
            f"Verified employer-disclosed compensation is unavailable ({compensation.disclosure_pct:.1f}% "
            f"disclosed; {compensation.predicted_share_pct:.1f}% Adzuna-predicted estimates excluded from "
            "primary benchmarks)."
        )
    else:
        sentence_2 = (
            "Insufficient verified employer-disclosed salary data prevents reporting a "
            "compensation benchmark."
        )

    if skills:
        top_skills = ", ".join(s.skill_name for s in skills[:3])
        sentence_3 = (
            f"Frequently requested technical skills include {top_skills}, and overall hiring "
            f"outlook is classified as {hiring_outlook}."
        )
    else:
        sentence_3 = (
            f"Extracted technical skill visibility is absent or limited, and overall hiring "
            f"outlook is classified as {hiring_outlook}."
        )

    return f"{sentence_1} {sentence_2} {sentence_3}"


def _invoke_summary_llm(structured_llm: object, messages: Sequence[Any]) -> str:
    with_structured = getattr(structured_llm, "with_structured_output", None)
    if callable(with_structured):
        runnable = with_structured(MarketSummaryOutput, include_raw=True)
        raw_result = runnable.invoke(list(messages))
    elif hasattr(structured_llm, "invoke") and callable(getattr(structured_llm, "invoke")):
        raw_result = structured_llm.invoke(list(messages))
    elif callable(structured_llm):
        raw_result = structured_llm(list(messages))
    else:
        raise TypeError("structured_llm must support .with_structured_output() or .invoke().")

    if isinstance(raw_result, Mapping) and (
        "parsing_error" in raw_result or "parsed" in raw_result
    ):
        parsing_error = raw_result.get("parsing_error")
        if parsing_error is not None:
            raise ValueError(f"Structured summary parsing_error: {parsing_error}")
        candidate = raw_result.get("parsed")
        if candidate is None:
            raise ValueError("Structured summary output missing 'parsed' payload.")
    else:
        candidate = raw_result

    validated = (
        candidate
        if isinstance(candidate, MarketSummaryOutput)
        else MarketSummaryOutput.model_validate(candidate)
    )
    return re.sub(r"\s+", " ", validated.summary.strip())


def generate_market_summary(
    *,
    role: str,
    location: str,
    analysis_mode: AnalysisMode,
    overall_confidence: ConfidenceTag,
    hiring_outlook: HiringOutlookLabel,
    demand: DemandStats,
    compensation: CompensationStats,
    skills: list[NormalizedSkillFrequency],
    structured_llm: object | None = None,
) -> SummaryGenerationResult:
    """Generate a validated 2-3 sentence market summary with safe deterministic fallback."""
    fallback_summary = build_deterministic_summary_fallback(
        role=role,
        location=location,
        analysis_mode=analysis_mode,
        overall_confidence=overall_confidence,
        hiring_outlook=hiring_outlook,
        demand=demand,
        compensation=compensation,
        skills=skills,
    )

    if structured_llm is None:
        return SummaryGenerationResult(summary=fallback_summary, used_fallback=True, warnings=[])

    # In degraded_zero, never risk LLM fabricating metrics; use deterministic 0-result summary.
    if analysis_mode == "degraded_zero" or demand.analysed_postings_count == 0:
        return SummaryGenerationResult(summary=fallback_summary, used_fallback=True, warnings=[])

    messages = build_brief_summary_messages(
        role=role,
        location=location,
        analysis_mode=analysis_mode,
        overall_confidence=overall_confidence,
        hiring_outlook=hiring_outlook,
        demand=demand,
        compensation=compensation,
        skills=skills,
    )

    try:
        candidate_text = _invoke_summary_llm(structured_llm, messages)
    except (ValidationError, ValueError, TypeError, RuntimeError) as exc:
        safe_msg = redact_secrets(f"Summary LLM generation fell back cleanly: {exc}")
        return SummaryGenerationResult(
            summary=fallback_summary,
            used_fallback=True,
            warnings=[safe_msg],
        )
    except Exception as exc:
        safe_msg = redact_secrets(
            f"Summary LLM generation failed unexpectedly ({type(exc).__name__}): {exc}"
        )
        return SummaryGenerationResult(
            summary=fallback_summary,
            used_fallback=True,
            warnings=[safe_msg],
        )

    if not is_valid_summary_length(candidate_text):
        count = count_sentences(candidate_text)
        return SummaryGenerationResult(
            summary=fallback_summary,
            used_fallback=True,
            warnings=[
                f"Summary LLM output had {count} sentence(s) (expected 2-3); used deterministic fallback."
            ],
        )

    if re.search(r"\b(?:nan|null)\b", candidate_text, flags=re.IGNORECASE):
        return SummaryGenerationResult(
            summary=fallback_summary,
            used_fallback=True,
            warnings=["Summary LLM output contained invalid placeholder text; used deterministic fallback."],
        )

    return SummaryGenerationResult(
        summary=redact_secrets(candidate_text),
        used_fallback=False,
        warnings=[],
    )
