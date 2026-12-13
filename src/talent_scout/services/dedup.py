"""Deterministic Adzuna posting flattening and deduplication (Task 41, FR-09).

Aligned with ``docs/STATE_SCHEMA.md`` §3.6 & §4.2 and ``docs/SEARCH_SUFFICIENCY_RULES.md`` §5:
- Flattens ``raw_retrieval_batches`` in deterministic retrieval order (``r0`` -> ``r1`` -> ``r2``),
  preserving intra-page duplicates and cross-retry overlaps for funnel accounting.
- Deduplicates postings by ``posting_id`` and normalized ``(title, company, location_display)``
  (applying secondary composite matching only when normalized company is non-empty so
  distinct postings lacking employer metadata are not accidentally merged).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
import re
from typing import Any

from pydantic import BaseModel

from talent_scout.schemas.state import PostingRecordState

_RETRIEVAL_KEY_RE = re.compile(r"^r(\d+)_q(\d+)_p(\d+)$")


@dataclass(frozen=True)
class DeduplicationResult:
    """Explainable output of deterministic posting flattening and deduplication."""

    raw_postings: list[PostingRecordState]
    deduped_postings: list[PostingRecordState]
    duplicates_removed_count: int
    id_duplicates_count: int = 0
    identity_duplicates_count: int = 0
    duplicate_reasons: list[str] = field(default_factory=list)


def _normalize_text(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.lower().split())


def _get_field(posting: PostingRecordState, name: str, default: Any = None) -> Any:
    if isinstance(posting, BaseModel):
        return getattr(posting, name, default)
    if isinstance(posting, Mapping):
        return posting.get(name, default)
    return getattr(posting, name, default)


def _retrieval_sort_key(key: str) -> tuple[int, int, int, int, str]:
    match = _RETRIEVAL_KEY_RE.match(key.strip())
    if match:
        return (0, int(match.group(1)), int(match.group(2)), int(match.group(3)), key)
    return (1, 0, 0, 0, key)


def flatten_retrieval_batches(
    raw_retrieval_batches: Mapping[str, Sequence[PostingRecordState]],
) -> list[PostingRecordState]:
    """Flatten ``raw_retrieval_batches`` deterministically in retrieval order."""
    if not raw_retrieval_batches:
        return []

    flattened: list[PostingRecordState] = []
    for batch_key in sorted(raw_retrieval_batches.keys(), key=_retrieval_sort_key):
        batch = raw_retrieval_batches[batch_key]
        flattened.extend(batch)
    return flattened


def deduplicate_postings(
    raw_postings: Sequence[PostingRecordState],
) -> DeduplicationResult:
    """Remove duplicate postings by ``posting_id`` and normalized ``(title, company, location)``."""
    raw_list = list(raw_postings)
    deduped: list[PostingRecordState] = []
    seen_ids: set[str] = set()
    seen_identities: set[tuple[str, str, str]] = set()
    id_duplicates = 0
    identity_duplicates = 0
    reasons: list[str] = []

    for idx, posting in enumerate(raw_list):
        raw_id = _get_field(posting, "posting_id")
        posting_id = str(raw_id).strip() if raw_id is not None else ""
        title = str(_get_field(posting, "title", "") or "")
        company = str(_get_field(posting, "company", "") or "")
        location_display = str(_get_field(posting, "location_display", "") or "")

        if posting_id and posting_id in seen_ids:
            id_duplicates += 1
            reasons.append(
                f"Removed duplicate[{idx}] id={posting_id!r} (matching posting_id)."
            )
            continue

        norm_title = _normalize_text(title)
        norm_company = _normalize_text(company)
        norm_location = _normalize_text(location_display)
        identity_key = (norm_title, norm_company, norm_location)

        if norm_company and norm_title and identity_key in seen_identities:
            identity_duplicates += 1
            reasons.append(
                f"Removed duplicate[{idx}] id={posting_id!r} matching normalized "
                f"(title={norm_title!r}, company={norm_company!r}, location={norm_location!r})."
            )
            continue

        if posting_id:
            seen_ids.add(posting_id)
        if norm_company and norm_title:
            seen_identities.add(identity_key)
        deduped.append(posting)

    duplicates_removed = len(raw_list) - len(deduped)
    return DeduplicationResult(
        raw_postings=raw_list,
        deduped_postings=deduped,
        duplicates_removed_count=duplicates_removed,
        id_duplicates_count=id_duplicates,
        identity_duplicates_count=identity_duplicates,
        duplicate_reasons=reasons,
    )
