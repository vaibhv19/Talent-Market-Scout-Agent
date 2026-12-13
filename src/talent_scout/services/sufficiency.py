"""Deterministic search sufficiency evaluation and routing helpers (Task 42, FR-11).

Aligned with ``docs/SEARCH_SUFFICIENCY_RULES.md`` §2 & §8:
- Evaluates sufficiency strictly against unique, relevance-filtered postings
  (``len(filtered_postings) >= SUFFICIENCY_MIN_POSTINGS``), never ``api_total_count``
  or raw retrieved counts.
- Enforces the mandatory maximum of ``MAX_BROADENING_RETRIES = 2`` retries (``FR-12``)
  and distinguishes normal, ``degraded_sparse`` (1..9), and ``degraded_zero`` (0) paths.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from talent_scout.schemas.state import AnalysisMode

SUFFICIENCY_MIN_POSTINGS: int = 10
MAX_BROADENING_RETRIES: int = 2

SufficiencyAction = Literal["analyse", "broaden", "degraded_sparse", "degraded_zero"]


@dataclass(frozen=True)
class SufficiencyAssessment:
    """Deterministic sufficiency verdict and downstream analysis/retry classification."""

    filtered_count: int
    retry_count: int
    is_sufficient: bool
    next_action: SufficiencyAction
    analysis_mode: AnalysisMode | None
    degraded_mode: bool
    insufficiency_reason: str | None = None


def evaluate_sufficiency(filtered_count: int) -> bool:
    """Return True strictly when unique, relevance-filtered count clears ``SUFFICIENCY_MIN_POSTINGS``."""
    if isinstance(filtered_count, bool) or not isinstance(filtered_count, int):
        raise TypeError(
            f"filtered_count must be an integer, got {type(filtered_count).__name__}."
        )
    if filtered_count < 0:
        raise ValueError(f"filtered_count cannot be negative, got {filtered_count}.")
    return filtered_count >= SUFFICIENCY_MIN_POSTINGS


def assess_postings_sufficiency(
    *,
    filtered_count: int,
    retry_count: int,
    api_total_count: int | None = None,
    can_broaden: bool = True,
) -> SufficiencyAssessment:
    """Compute full sufficiency verdict, degraded flags, and diagnostic reason."""
    if isinstance(retry_count, bool) or not isinstance(retry_count, int) or retry_count < 0:
        raise ValueError(f"retry_count must be an integer >= 0, got {retry_count!r}.")

    sufficient = evaluate_sufficiency(filtered_count)
    if sufficient:
        return SufficiencyAssessment(
            filtered_count=filtered_count,
            retry_count=retry_count,
            is_sufficient=True,
            next_action="analyse",
            analysis_mode="normal",
            degraded_mode=False,
            insufficiency_reason=None,
        )

    api_context = (
        f" (Adzuna index count={api_total_count} does not replace filtered evidence)"
        if api_total_count is not None
        else ""
    )

    if retry_count < MAX_BROADENING_RETRIES and can_broaden:
        return SufficiencyAssessment(
            filtered_count=filtered_count,
            retry_count=retry_count,
            is_sufficient=False,
            next_action="broaden",
            analysis_mode=None,
            degraded_mode=False,
            insufficiency_reason=(
                f"Only {filtered_count} unique relevant posting(s) retained below sufficiency "
                f"threshold {SUFFICIENCY_MIN_POSTINGS} at retry_count={retry_count}{api_context}."
            ),
        )

    stop_detail = (
        f"after maximum {MAX_BROADENING_RETRIES} broadening retries"
        if retry_count >= MAX_BROADENING_RETRIES
        else f"after early broadening stop at retry_count={retry_count}"
    )
    if filtered_count > 0:
        return SufficiencyAssessment(
            filtered_count=filtered_count,
            retry_count=retry_count,
            is_sufficient=False,
            next_action="degraded_sparse",
            analysis_mode="degraded_sparse",
            degraded_mode=True,
            insufficiency_reason=(
                f"Retained {filtered_count} unique relevant posting(s) (< {SUFFICIENCY_MIN_POSTINGS}) "
                f"{stop_detail}; continuing with sparse-sample LOW confidence analysis{api_context}."
            ),
        )

    return SufficiencyAssessment(
        filtered_count=0,
        retry_count=retry_count,
        is_sufficient=False,
        next_action="degraded_zero",
        analysis_mode="degraded_zero",
        degraded_mode=True,
        insufficiency_reason=(
            f"Retained 0 unique relevant postings {stop_detail}; "
            f"entering zero-data LOW-confidence degraded mode{api_context}."
        ),
    )
