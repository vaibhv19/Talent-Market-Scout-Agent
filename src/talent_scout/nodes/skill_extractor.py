"""Structured per-posting skill extraction LangGraph node (Task 45, FR-14).

Aligned with ``docs/ARCHITECTURE.md`` §6.2, ``docs/DATA_CONTRACTS.md`` §2D, and
``docs/STATE_SCHEMA.md`` §3.8 & §4.2:
- Skips extraction completely on ``degraded_zero`` or empty ``filtered_postings``.
- Splits ``filtered_postings`` via Task 44 ``split_postings_into_batches()`` when ``> 200``.
- Invokes the injected LLM via ``.with_structured_output(BatchSkillExtraction, include_raw=True)``.
- Inspects ``parsing_error`` / ``ValidationError`` / missing ``posting_id`` per batch so
  malformed batches degrade cleanly with ``extraction_status='failed'`` records instead of
  crashing or fabricating skills.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, ValidationError

from talent_scout.prompts.skill_extraction import build_skill_extraction_messages
from talent_scout.schemas.skills import BatchSkillExtraction, PostingSkillExtraction
from talent_scout.schemas.state import AgentState, PostingRecordState, RunNoteEvent
from talent_scout.services.batching import PostingBatch, split_postings_into_batches
from talent_scout.utils.redaction import redact_secrets


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _get_posting_field(posting: PostingRecordState, name: str, default: object = None) -> object:
    if isinstance(posting, BaseModel):
        return getattr(posting, name, default)
    if isinstance(posting, Mapping):
        return posting.get(name, default)
    return getattr(posting, name, default)


def _invoke_structured_batch(
    structured_llm: object,
    messages: Sequence[Any],
) -> BatchSkillExtraction:
    with_structured = getattr(structured_llm, "with_structured_output", None)
    if callable(with_structured):
        runnable = with_structured(BatchSkillExtraction, include_raw=True)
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
            raise ValueError(f"Structured skill extraction parsing_error: {parsing_error}")
        candidate = raw_result.get("parsed")
        if candidate is None:
            raise ValueError("Structured skill extraction output missing 'parsed' payload.")
    else:
        candidate = raw_result

    return (
        candidate
        if isinstance(candidate, BatchSkillExtraction)
        else BatchSkillExtraction.model_validate(candidate)
    )


def extract_batch_skills(
    batch: PostingBatch,
    *,
    structured_llm: object,
    role_context: str = "",
) -> tuple[list[PostingSkillExtraction], list[str]]:
    """Run structured skill extraction on one ``PostingBatch`` with partial-failure resilience."""
    batch_warnings: list[str] = []
    expected_by_id: dict[str, PostingRecordState] = {
        str(_get_posting_field(p, "posting_id", "")).strip(): p for p in batch.postings
    }
    expected_order = list(expected_by_id.keys())

    messages = build_skill_extraction_messages(
        batch.postings,
        role_context=role_context,
        batch_id=batch.batch_id,
    )

    try:
        parsed_batch = _invoke_structured_batch(structured_llm, messages)
    except (ValidationError, ValueError, TypeError, RuntimeError) as exc:
        safe_err = redact_secrets(f"{batch.batch_id}: Skill extraction degraded cleanly: {exc}")
        batch_warnings.append(safe_err)
        failed_items = [
            PostingSkillExtraction(
                posting_id=pid,
                raw_skills=[],
                extraction_status="failed",
                extraction_warning=safe_err,
            )
            for pid in expected_order
        ]
        return failed_items, batch_warnings
    except Exception as exc:
        safe_err = redact_secrets(
            f"{batch.batch_id}: Unexpected skill extraction error ({type(exc).__name__}): {exc}"
        )
        batch_warnings.append(safe_err)
        failed_items = [
            PostingSkillExtraction(
                posting_id=pid,
                raw_skills=[],
                extraction_status="failed",
                extraction_warning=safe_err,
            )
            for pid in expected_order
        ]
        return failed_items, batch_warnings

    by_id: dict[str, PostingSkillExtraction] = {}
    for item in parsed_batch.items:
        pid = item.posting_id.strip()
        if pid not in expected_by_id:
            batch_warnings.append(
                f"{batch.batch_id}: Ignored unexpected posting_id {pid!r} from LLM skill output."
            )
            continue

        posting = expected_by_id[pid]
        desc = str(_get_posting_field(posting, "description", "") or "").strip()
        truncated = bool(_get_posting_field(posting, "description_truncated", False))

        status = item.extraction_status
        warning = item.extraction_warning
        if not desc and not item.raw_skills and status == "ok":
            status = "empty_description"
            warning = warning or "Posting description is empty; no description skills extracted."
        elif truncated and status == "ok":
            status = "partial"
            warning = warning or "Description snippet is truncated; secondary skills may be omitted."

        normalized_item = PostingSkillExtraction(
            posting_id=pid,
            raw_skills=list(item.raw_skills),
            extraction_status=status,
            extraction_warning=warning,
        )

        if pid in by_id:
            batch_warnings.append(
                f"{batch.batch_id}: Merged duplicate LLM extraction entry for posting_id {pid!r}."
            )
            prev = by_id[pid]
            merged_skills = list(dict.fromkeys([*prev.raw_skills, *normalized_item.raw_skills]))
            normalized_item = PostingSkillExtraction(
                posting_id=pid,
                raw_skills=merged_skills,
                extraction_status=normalized_item.extraction_status,
                extraction_warning=normalized_item.extraction_warning or prev.extraction_warning,
            )

        by_id[pid] = normalized_item

    ordered_results: list[PostingSkillExtraction] = []
    for pid in expected_order:
        if pid in by_id:
            ordered_results.append(by_id[pid])
        else:
            missing_msg = f"{batch.batch_id}: Missing extraction item for posting_id {pid!r}; marked failed."
            batch_warnings.append(missing_msg)
            ordered_results.append(
                PostingSkillExtraction(
                    posting_id=pid,
                    raw_skills=[],
                    extraction_status="failed",
                    extraction_warning=missing_msg,
                )
            )

    return ordered_results, batch_warnings


def make_skill_extractor_node(
    structured_llm: object | None = None,
) -> Callable[[AgentState], dict[str, object]]:
    """Create ``skill_extractor`` graph node bound to an optional mockable structured LLM."""

    def _skill_extractor(state: AgentState) -> dict[str, object]:
        filtered_postings = list(state.get("filtered_postings") or ())
        if state.get("analysis_mode") == "degraded_zero" or len(filtered_postings) == 0:
            return {"current_stage": "skill_extractor"}

        # Offline stub pass-through when unconfigured so test graphs without an LLM
        # do not read .env or attempt live Gemini requests.
        if structured_llm is None:
            return {"current_stage": "skill_extractor"}

        batch_plan = split_postings_into_batches(filtered_postings)
        role_context = (state.get("effective_role") or state.get("role") or "").strip()

        extracted_items: list[PostingSkillExtraction] = []
        warnings: list[str] = []

        for batch in batch_plan.batches:
            batch_results, batch_warnings = extract_batch_skills(
                batch,
                structured_llm=structured_llm,
                role_context=role_context,
            )
            extracted_items.extend(batch_results)
            warnings.extend(batch_warnings)

        ok_or_partial = sum(
            1 for item in extracted_items if item.extraction_status in ("ok", "partial")
        )
        failed_count = sum(1 for item in extracted_items if item.extraction_status == "failed")
        now = _utc_now_iso()

        run_note: RunNoteEvent = {
            "event_id": f"skill_extractor_b{batch_plan.total_batches}_n{len(extracted_items)}",
            "stage": "skill_extractor",
            "message": (
                f"Processed {len(extracted_items)} posting(s) across {batch_plan.total_batches} "
                f"batch(es) (batch_mode={batch_plan.batch_mode_required}): "
                f"ok_or_partial={ok_or_partial}, failed={failed_count}."
            ),
            "timestamp": now,
            "level": "warning" if failed_count > 0 or warnings else "info",
        }

        updates: dict[str, object] = {
            "current_stage": "skill_extractor",
            "batch_mode_required": batch_plan.batch_mode_required,
            "skill_batches_total": batch_plan.total_batches,
            "skill_batches_completed": batch_plan.total_batches,
            "extracted_posting_skills": extracted_items,
            "run_notes": [run_note],
        }
        if warnings:
            updates["skill_extraction_warnings"] = warnings
        return updates

    return _skill_extractor


skill_extractor_node = make_skill_extractor_node()
