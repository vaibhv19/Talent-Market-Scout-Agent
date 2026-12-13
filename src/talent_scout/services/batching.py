"""Deterministic posting batching helpers for >200-posting analysis (Task 44, FR-13).

Aligned with ``docs/IMPLEMENTATION_ROADMAP.md`` Phase 5 (`Task 44`) and ``docs/STATE_SCHEMA.md``:
- Keeps inputs of ``<= 200`` unique relevant postings in a single unbatched extraction unit
  (or ``0`` batches when empty).
- Splits inputs exceeding ``200`` postings deterministically into ordered fixed-size chunks
  (default ``batch_size=50``) without dropping, duplicating, or reordering any posting.
- Operates 100% offline in pure Python with zero API calls.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from talent_scout.schemas.state import AgentState, PostingRecordState

MAX_UNBATCHED_POSTINGS: int = 200
DEFAULT_EXTRACTION_BATCH_SIZE: int = 50

ExtractionBatchRoute = Literal["skip", "single", "batched"]


@dataclass(frozen=True)
class PostingBatch:
    """One deterministic ordered chunk of postings prepared for skill extraction."""

    batch_id: str
    batch_index: int
    total_batches: int
    postings: tuple[PostingRecordState, ...]


@dataclass(frozen=True)
class BatchPlan:
    """Complete batching partition plan preserving every input posting."""

    total_postings: int
    batch_mode_required: bool
    batch_size: int
    total_batches: int
    batches: tuple[PostingBatch, ...]


def requires_batching(
    posting_count: int,
    *,
    threshold: int = MAX_UNBATCHED_POSTINGS,
) -> bool:
    """Return True strictly when *posting_count* exceeds *threshold* (default 200)."""
    if isinstance(posting_count, bool) or not isinstance(posting_count, int):
        raise TypeError(
            f"posting_count must be an integer, got {type(posting_count).__name__}."
        )
    if posting_count < 0:
        raise ValueError(f"posting_count cannot be negative, got {posting_count}.")
    if isinstance(threshold, bool) or not isinstance(threshold, int) or threshold < 1:
        raise ValueError(f"threshold must be an integer >= 1, got {threshold!r}.")
    return posting_count > threshold


def split_postings_into_batches(
    postings: Sequence[PostingRecordState],
    *,
    batch_size: int = DEFAULT_EXTRACTION_BATCH_SIZE,
    threshold: int = MAX_UNBATCHED_POSTINGS,
) -> BatchPlan:
    """Partition *postings* deterministically without loss, duplication, or reordering.

    - ``0`` postings -> ``0`` batches, ``batch_mode_required=False``.
    - ``1..threshold`` postings (<= 200) -> ``1`` single batch containing all postings,
      ``batch_mode_required=False``.
    - ``> threshold`` postings (> 200) -> consecutive chunks of size ``batch_size``,
      ``batch_mode_required=True``.
    """
    if isinstance(postings, (str, bytes)) or not isinstance(postings, Sequence):
        raise TypeError(f"postings must be a sequence, got {type(postings).__name__}.")
    if isinstance(threshold, bool) or not isinstance(threshold, int) or threshold < 1:
        raise ValueError(f"threshold must be an integer >= 1, got {threshold!r}.")
    if (
        isinstance(batch_size, bool)
        or not isinstance(batch_size, int)
        or batch_size < 1
        or batch_size > threshold
    ):
        raise ValueError(
            f"batch_size must be an integer in 1..{threshold}, got {batch_size!r}."
        )

    items = list(postings)
    total = len(items)
    if total == 0:
        return BatchPlan(
            total_postings=0,
            batch_mode_required=False,
            batch_size=batch_size,
            total_batches=0,
            batches=(),
        )

    batch_mode = requires_batching(total, threshold=threshold)
    if not batch_mode:
        return BatchPlan(
            total_postings=total,
            batch_mode_required=False,
            batch_size=total,
            total_batches=1,
            batches=(
                PostingBatch(
                    batch_id="batch_0",
                    batch_index=0,
                    total_batches=1,
                    postings=tuple(items),
                ),
            ),
        )

    slices = [items[idx : idx + batch_size] for idx in range(0, total, batch_size)]
    total_batches = len(slices)
    batches = tuple(
        PostingBatch(
            batch_id=f"batch_{batch_idx}",
            batch_index=batch_idx,
            total_batches=total_batches,
            postings=tuple(chunk),
        )
        for batch_idx, chunk in enumerate(slices)
    )
    return BatchPlan(
        total_postings=total,
        batch_mode_required=True,
        batch_size=batch_size,
        total_batches=total_batches,
        batches=batches,
    )


def route_extraction_mode(state: AgentState) -> ExtractionBatchRoute:
    """Classify extraction mode from ``filtered_postings`` and ``analysis_mode``."""
    if state.get("analysis_mode") == "degraded_zero":
        return "skip"
    filtered = state.get("filtered_postings") or ()
    count = len(filtered)
    if count == 0:
        return "skip"
    if requires_batching(count):
        return "batched"
    return "single"
