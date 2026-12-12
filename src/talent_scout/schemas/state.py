"""Typed LangGraph state schema, replay-safe reducers, and initial-state factory (Task 27).

Follows ``docs/STATE_SCHEMA.md``, ``docs/DATA_CONTRACTS.md``, and ``Decision D-03 (Option A)``:
- Defines all 65 fields of ``AgentState`` with explicit ``TypedDict`` and ``Annotated`` reducers.
- Separates technical/domain skills (``normalized_skill_counts``) from generic soft skills
  (``normalized_soft_skill_counts``) using the identical ``NormalizedSkillCount`` shape.
- Implements deterministic, replay-safe, non-mutating reducers with secret redaction for
  diagnostic/event text.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from copy import deepcopy
from datetime import datetime
import json
from typing import Annotated, Literal, NotRequired, TypedDict, cast

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages
from pydantic import BaseModel

from talent_scout.utils.redaction import redact_secrets

# ---------------------------------------------------------------------------
# Controlled Literal Vocabularies (aligned with STATE_SCHEMA & DATA_CONTRACTS)
# ---------------------------------------------------------------------------

AnalysisMode = Literal["normal", "degraded_sparse", "degraded_zero"]
ConfidenceTag = Literal["HIGH", "MEDIUM", "LOW"]
HiringOutlookLabel = Literal["FAVOURABLE", "COMPETITIVE", "HARD TO FILL"]
ExtractionStatus = Literal["ok", "partial", "empty_description", "failed"]
RunStatus = Literal[
    "initialized",
    "awaiting_clarification",
    "awaiting_plan_approval",
    "running",
    "completed",
    "degraded_completed",
    "cancelled",
    "failed",
]

_EXTRACTION_STATUS_PRIORITY: dict[str, int] = {
    "ok": 3,
    "partial": 2,
    "empty_description": 1,
    "failed": 0,
}

# ---------------------------------------------------------------------------
# Typed Nested State Dictionaries (avoiding unnecessary Any)
# ---------------------------------------------------------------------------

RawRequestPayload = dict[str, object]
AppliedPreferences = dict[str, object]


class NormalizedSkillCount(TypedDict):
    """Normalized skill frequency entry aligned with ``NormalizedSkillFrequency``."""

    skill_name: str
    merged_variants: list[str]
    posting_count: int
    posting_share_pct: float


class RunNoteEvent(TypedDict):
    """Structured operational event entry for replay-safe ``run_notes`` merging."""

    event_id: str
    stage: str
    message: str
    timestamp: NotRequired[str | None]
    level: NotRequired[Literal["info", "warning", "error"]]


class SearchQueryLogEntry(TypedDict, total=False):
    """Ordered audit entry for an Adzuna query execution."""

    retrieval_key: str
    query: str
    country_code: str
    location_filter: str
    page: int
    retry_count: int
    api_total_count: int | None
    results_returned: int
    outcome: str
    timestamp: str | None


class BroadeningHistoryEntry(TypedDict, total=False):
    """Audit entry describing one bounded search-broadening attempt (max 2)."""

    attempt: int
    strategy: str
    previous_query: str
    new_query: str
    previous_location: str
    new_location: str
    reason: str


class ConfidenceFactorsDict(TypedDict, total=False):
    """Deterministic confidence inputs aligned with ``ConfidenceFactors``."""

    evidence_quantity: int
    salary_disclosure_pct: float
    description_truncated_pct: float
    consistency_note: str
    recommended_baseline_confidence: ConfidenceTag


# Forward-compatible TypedDict snapshots for Task 19 Pydantic models (Phases 4–6).
class SearchPlanSnapshot(TypedDict, total=False):
    """Typed snapshot matching ``DATA_CONTRACTS.md`` ``SearchPlan`` prior to Phase 4."""

    primary_query: str
    title_variants: list[str]
    country_code: str
    location_filter: str
    max_days_old: int | None
    target_posting_count: int
    results_per_page: int
    work_mode_filter: Literal["remote", "hybrid", "on-site"] | None
    seniority_filter: str | None
    broadening_attempt: int
    broadening_strategy: str | None


class PostingRecordSnapshot(TypedDict, total=False):
    """Typed snapshot matching ``DATA_CONTRACTS.md`` ``PostingRecord`` prior to Phase 4."""

    posting_id: str
    source: Literal["adzuna"]
    retrieval_key: str | None
    title: str
    company: str | None
    location_display: str | None
    location_area: list[str]
    description: str
    description_truncated: bool
    contract_type: str | None
    contract_time: str | None
    work_mode: Literal["remote", "hybrid", "on-site"] | None
    category_label: str | None
    salary_min: float | None
    salary_max: float | None
    salary_is_predicted: bool | None
    salary_currency: str | None
    inferred_currency: str | None
    salary_period: str
    redirect_url: str | None
    created_at: datetime | str | None


class PostingSkillExtractionSnapshot(TypedDict):
    """Typed snapshot matching ``DATA_CONTRACTS.md`` ``PostingSkillExtraction``."""

    posting_id: str
    raw_skills: list[str]
    extraction_status: NotRequired[ExtractionStatus]
    extraction_warning: NotRequired[str | None]


class DemandStatsSnapshot(TypedDict, total=False):
    """Typed snapshot matching ``DATA_CONTRACTS.md`` ``DemandStats``."""

    api_total_count: int | None
    raw_retrieved_count: int
    duplicates_removed_count: int
    irrelevant_removed_count: int
    analysed_postings_count: int
    oldest_posting_at: datetime | str | None
    newest_posting_at: datetime | str | None
    recent_postings_share_pct: float | None
    top_employers: list[dict[str, object]]
    missing_company_count: int


class CompensationStatsSnapshot(TypedDict, total=False):
    """Typed snapshot matching ``DATA_CONTRACTS.md`` ``CompensationStats``."""

    reporting_currency: str | None
    salary_period: str
    total_postings_analysed: int
    salary_available_count: int
    disclosed_salary_count: int
    predicted_salary_count: int
    unknown_classification_salary_count: int
    unknown_period_excluded_count: int
    disclosure_pct: float
    predicted_share_pct: float
    median_salary: float | None
    p25_salary: float | None
    p75_salary: float | None
    salary_basis_note: str


class TalentMarketBriefSnapshot(TypedDict, total=False):
    """Typed snapshot matching ``DATA_CONTRACTS.md`` ``TalentMarketBrief``."""

    role: str
    location: str
    generated_at: datetime | str
    analysis_mode: AnalysisMode
    overall_confidence: ConfidenceTag
    summary: str
    demand_and_volume: BaseModel | DemandStatsSnapshot
    compensation: BaseModel | CompensationStatsSnapshot
    skills: list[NormalizedSkillCount]
    soft_skills: list[NormalizedSkillCount]
    insights: list[dict[str, object]]
    recommendations: dict[str, object]
    hiring_outlook: HiringOutlookLabel
    hiring_outlook_justification: str
    run_notes: dict[str, object]


SearchPlanState = BaseModel | SearchPlanSnapshot
PostingRecordState = BaseModel | PostingRecordSnapshot
PostingSkillExtractionState = BaseModel | PostingSkillExtractionSnapshot
DemandStatsState = BaseModel | DemandStatsSnapshot
CompensationStatsState = BaseModel | CompensationStatsSnapshot
TalentMarketBriefState = BaseModel | TalentMarketBriefSnapshot


# ---------------------------------------------------------------------------
# Internal Validation & Replay-Safe Reducer Helpers
# ---------------------------------------------------------------------------


def _canonical_mapping_signature(entry: Mapping[str, object]) -> str:
    """Return a deterministic JSON signature for deduplicating mapping log records."""
    return json.dumps(dict(entry), sort_keys=True, default=str)


def _merge_mapping_records(
    existing: Sequence[Mapping[str, object]] | None,
    update: Sequence[Mapping[str, object]] | None,
    *,
    key_field: str,
    field_label: str,
) -> list[dict[str, object]]:
    """Merge mapping log entries replay-safely without losing distinct chronological records."""
    if existing is not None and (
        not isinstance(existing, Sequence) or isinstance(existing, (str, bytes))
    ):
        raise TypeError(f"{field_label} existing state must be a sequence of mappings.")
    if update is not None and (
        not isinstance(update, Sequence) or isinstance(update, (str, bytes))
    ):
        raise TypeError(f"{field_label} update must be a sequence of mappings.")

    by_key: dict[object, dict[str, object]] = {}
    ordered_keys: list[object] = []

    for source_name, batch in (("existing", existing or ()), ("update", update or ())):
        for raw_item in batch:
            if not isinstance(raw_item, Mapping):
                raise TypeError(
                    f"{field_label} {source_name} items must be mappings, got {type(raw_item).__name__}."
                )
            if not raw_item:
                raise ValueError(f"{field_label} {source_name} entry cannot be empty.")

            copied = {str(k): deepcopy(v) for k, v in raw_item.items()}
            raw_key = copied.get(key_field)
            if isinstance(raw_key, str) and raw_key.strip():
                identity: object = ("key", raw_key.strip())
            elif isinstance(raw_key, int) and not isinstance(raw_key, bool):
                identity = ("key", raw_key)
            else:
                identity = ("sig", _canonical_mapping_signature(copied))

            if identity not in by_key:
                ordered_keys.append(identity)
            by_key[identity] = copied

    return [by_key[k] for k in ordered_keys]


def _extract_skill_record_fields(
    record: PostingSkillExtractionState,
) -> tuple[str, list[str], ExtractionStatus, str | None]:
    """Validate and extract normalized fields from a dict or BaseModel skill extraction."""
    if isinstance(record, BaseModel):
        raw_id = getattr(record, "posting_id", None)
        raw_skills_obj = getattr(record, "raw_skills", None)
        status_obj = getattr(record, "extraction_status", "ok")
        warning_obj = getattr(record, "extraction_warning", None)
    elif isinstance(record, Mapping):
        raw_id = record.get("posting_id")
        raw_skills_obj = record.get("raw_skills", [])
        status_obj = record.get("extraction_status", "ok")
        warning_obj = record.get("extraction_warning")
    else:
        raise TypeError(
            "extracted_posting_skills items must be mappings or Pydantic models, "
            f"got {type(record).__name__}."
        )

    if not isinstance(raw_id, str) or not raw_id.strip():
        raise ValueError("extracted_posting_skills item must include a non-empty 'posting_id'.")
    posting_id = raw_id.strip()

    if not isinstance(raw_skills_obj, Sequence) or isinstance(raw_skills_obj, (str, bytes)):
        raise TypeError(f"Posting '{posting_id}' field 'raw_skills' must be a sequence of strings.")

    cleaned_skills: list[str] = []
    for skill in raw_skills_obj:
        if not isinstance(skill, str):
            raise TypeError(
                f"Posting '{posting_id}' raw_skills entries must be strings, got {type(skill).__name__}."
            )
        stripped = skill.strip()
        if stripped:
            cleaned_skills.append(stripped)
    deduped_skills = list(dict.fromkeys(cleaned_skills))

    if not isinstance(status_obj, str) or status_obj not in _EXTRACTION_STATUS_PRIORITY:
        raise ValueError(
            f"Posting '{posting_id}' has invalid extraction_status {status_obj!r}."
        )
    status = cast(ExtractionStatus, status_obj)

    if warning_obj is not None and not isinstance(warning_obj, str):
        raise TypeError(f"Posting '{posting_id}' extraction_warning must be str | None.")
    warning = redact_secrets(warning_obj.strip()) if isinstance(warning_obj, str) and warning_obj.strip() else None

    return posting_id, deduped_skills, status, warning


def _build_skill_record_copy(
    template: PostingSkillExtractionState,
    posting_id: str,
    raw_skills: list[str],
    extraction_status: ExtractionStatus,
    extraction_warning: str | None,
) -> PostingSkillExtractionState:
    """Return a fresh dict or BaseModel copy carrying merged per-posting skill fields."""
    if isinstance(template, BaseModel):
        return template.model_copy(
            update={
                "posting_id": posting_id,
                "raw_skills": raw_skills,
                "extraction_status": extraction_status,
                "extraction_warning": extraction_warning,
            }
        )
    return {
        "posting_id": posting_id,
        "raw_skills": raw_skills,
        "extraction_status": extraction_status,
        "extraction_warning": extraction_warning,
    }


def _merge_optional_warnings(first: str | None, second: str | None) -> str | None:
    """Combine distinct non-empty extraction warnings cleanly without duplication."""
    parts: list[str] = []
    for candidate in (first, second):
        if candidate:
            for chunk in candidate.split(" | "):
                cleaned = chunk.strip()
                if cleaned and cleaned not in parts:
                    parts.append(cleaned)
    return " | ".join(parts) if parts else None


# ---------------------------------------------------------------------------
# Replay-Safe State Reducers (STATE_SCHEMA.md §4)
# ---------------------------------------------------------------------------


def merge_retrieval_batches(
    existing: dict[str, list[PostingRecordState]] | None,
    update: Mapping[str, Sequence[PostingRecordState]] | None,
) -> dict[str, list[PostingRecordState]]:
    """Merge ``raw_retrieval_batches`` keyed by deterministic ``retrieval_key``.

    Replaying the same ``retrieval_key`` overwrites that batch idempotently, while distinct
    pages and broadened searches retain separate keys so cross-search duplicates stay observable
    until ``post_filter`` computes ``deduped_postings`` and ``duplicates_removed_count``.
    """
    if existing is not None and not isinstance(existing, Mapping):
        raise TypeError("raw_retrieval_batches existing state must be a mapping.")

    merged: dict[str, list[PostingRecordState]] = {
        key: list(records) for key, records in (existing or {}).items()
    }
    if update is None:
        return merged
    if not isinstance(update, Mapping):
        raise TypeError("raw_retrieval_batches update must be a mapping.")

    for raw_key, records in update.items():
        if not isinstance(raw_key, str) or not raw_key.strip():
            raise ValueError("retrieval_key in raw_retrieval_batches must be a non-empty string.")
        if not isinstance(records, Sequence) or isinstance(records, (str, bytes)):
            raise TypeError(
                f"Batch for retrieval_key {raw_key!r} must be a sequence of posting records."
            )
        merged[raw_key.strip()] = list(records)

    return merged


def merge_skills_by_posting_id(
    existing: Sequence[PostingSkillExtractionState] | None,
    update: Sequence[PostingSkillExtractionState] | None,
) -> list[PostingSkillExtractionState]:
    """Merge ``extracted_posting_skills`` keyed strictly by ``posting_id``.

    Guarantees at most one extraction record per unique ``posting_id`` across retries, parallel
    ``Send`` workers, and checkpoint replay:
    - Status upgrade (``ok`` > ``partial`` > ``empty_description`` > ``failed``): the higher-status
      extraction supersedes lower-status skills and warnings so upgrades do not retain stale or
      contradictory failure/partial data.
    - Status downgrade: an incoming lower-status update does not overwrite or pollute a stronger
      existing record.
    - Equal status: merges unique ``raw_skills`` and distinct warnings in insertion order so
      identical replays stay idempotent while split batches accumulate cleanly.
    """
    if existing is not None and (
        not isinstance(existing, Sequence) or isinstance(existing, (str, bytes))
    ):
        raise TypeError("extracted_posting_skills existing state must be a sequence.")
    if update is not None and (
        not isinstance(update, Sequence) or isinstance(update, (str, bytes))
    ):
        raise TypeError("extracted_posting_skills update must be a sequence.")

    merged_by_id: dict[str, PostingSkillExtractionState] = {}

    for batch in (existing or (), update or ()):
        for item in batch:
            posting_id, skills, status, warning = _extract_skill_record_fields(item)
            if posting_id not in merged_by_id:
                merged_by_id[posting_id] = _build_skill_record_copy(
                    item, posting_id, skills, status, warning
                )
                continue

            prev_item = merged_by_id[posting_id]
            _, prev_skills, prev_status, prev_warning = _extract_skill_record_fields(prev_item)
            prev_rank = _EXTRACTION_STATUS_PRIORITY[prev_status]
            new_rank = _EXTRACTION_STATUS_PRIORITY[status]

            if new_rank > prev_rank:
                chosen_skills = skills
                chosen_status = status
                chosen_warning = warning
                template = item
            elif new_rank < prev_rank:
                chosen_skills = prev_skills
                chosen_status = prev_status
                chosen_warning = prev_warning
                template = prev_item
            else:
                chosen_skills = list(dict.fromkeys([*prev_skills, *skills]))
                chosen_status = prev_status
                chosen_warning = _merge_optional_warnings(prev_warning, warning)
                template = item if isinstance(item, BaseModel) else prev_item

            merged_by_id[posting_id] = _build_skill_record_copy(
                template,
                posting_id,
                chosen_skills,
                chosen_status,
                chosen_warning,
            )

    return list(merged_by_id.values())


def merge_events_by_id(
    existing: Sequence[RunNoteEvent] | None,
    update: Sequence[RunNoteEvent] | None,
) -> list[RunNoteEvent]:
    """Merge structured ``run_notes`` events by unique ``event_id`` with secret redaction.

    Distinct ``event_id`` values are preserved even when ``message`` text matches across
    separate events, while replaying the same ``event_id`` does not duplicate the entry.
    """
    if existing is not None and (
        not isinstance(existing, Sequence) or isinstance(existing, (str, bytes))
    ):
        raise TypeError("run_notes existing state must be a sequence.")
    if update is not None and (
        not isinstance(update, Sequence) or isinstance(update, (str, bytes))
    ):
        raise TypeError("run_notes update must be a sequence.")

    by_id: dict[str, RunNoteEvent] = {}

    for batch in (existing or (), update or ()):
        for event in batch:
            if not isinstance(event, Mapping):
                raise TypeError(f"run_notes entries must be mappings, got {type(event).__name__}.")

            raw_id = event.get("event_id")
            raw_stage = event.get("stage")
            raw_message = event.get("message")

            if not isinstance(raw_id, str) or not raw_id.strip():
                raise ValueError("RunNoteEvent requires a non-empty string 'event_id'.")
            if not isinstance(raw_stage, str) or not raw_stage.strip():
                raise ValueError(f"RunNoteEvent '{raw_id}' requires a non-empty string 'stage'.")
            if not isinstance(raw_message, str) or not raw_message.strip():
                raise ValueError(f"RunNoteEvent '{raw_id}' requires a non-empty string 'message'.")

            event_id = raw_id.strip()
            stage = raw_stage.strip()
            message = redact_secrets(raw_message.strip())

            cleaned_event: RunNoteEvent = {
                "event_id": event_id,
                "stage": stage,
                "message": message,
            }
            if "timestamp" in event:
                ts = event["timestamp"]
                if ts is not None and not isinstance(ts, str):
                    raise TypeError(f"RunNoteEvent '{event_id}' timestamp must be str | None.")
                cleaned_event["timestamp"] = ts
            if "level" in event:
                lvl = event["level"]
                if lvl not in ("info", "warning", "error"):
                    raise ValueError(
                        f"RunNoteEvent '{event_id}' invalid level {lvl!r}; expected info/warning/error."
                    )
                cleaned_event["level"] = lvl

            if event_id in by_id:
                prior = by_id[event_id]
                if prior["stage"] == stage and prior["message"] == message:
                    # Identical replay: preserve existing entry (and original timestamp/order).
                    continue
            by_id[event_id] = cleaned_event

    return list(by_id.values())


def merge_query_logs(
    existing: Sequence[SearchQueryLogEntry] | None,
    update: Sequence[SearchQueryLogEntry] | None,
) -> list[SearchQueryLogEntry]:
    """Merge ``search_queries_executed`` idempotently across retries and replay."""
    return cast(
        list[SearchQueryLogEntry],
        _merge_mapping_records(
            existing,
            update,
            key_field="retrieval_key",
            field_label="search_queries_executed",
        ),
    )


def merge_broadening_history(
    existing: Sequence[BroadeningHistoryEntry] | None,
    update: Sequence[BroadeningHistoryEntry] | None,
) -> list[BroadeningHistoryEntry]:
    """Merge ``broadening_history`` entries idempotently by attempt/signature."""
    return cast(
        list[BroadeningHistoryEntry],
        _merge_mapping_records(
            existing,
            update,
            key_field="attempt",
            field_label="broadening_history",
        ),
    )


def _merge_strings(
    existing: Sequence[str] | None,
    update: Sequence[str] | None,
    *,
    field_label: str,
    redact: bool,
) -> list[str]:
    """Append unique non-empty strings while preserving insertion order."""
    if existing is not None and (
        not isinstance(existing, Sequence) or isinstance(existing, (str, bytes))
    ):
        raise TypeError(f"{field_label} existing state must be a sequence of strings.")
    if update is not None and (
        not isinstance(update, Sequence) or isinstance(update, (str, bytes))
    ):
        raise TypeError(f"{field_label} update must be a sequence of strings.")

    seen: set[str] = set()
    result: list[str] = []

    for source_name, batch in (("existing", existing or ()), ("update", update or ())):
        for raw_item in batch:
            if not isinstance(raw_item, str):
                raise TypeError(
                    f"{field_label} {source_name} entries must be strings, got {type(raw_item).__name__}."
                )
            stripped = raw_item.strip()
            if not stripped:
                raise ValueError(f"{field_label} {source_name} entries cannot be empty or blank.")
            cleaned = redact_secrets(stripped) if redact else stripped
            if cleaned not in seen:
                seen.add(cleaned)
                result.append(cleaned)

    return result


def merge_unique_strings(
    existing: Sequence[str] | None,
    update: Sequence[str] | None,
) -> list[str]:
    """Replay-safe ordered string accumulation without duplicate entries."""
    return _merge_strings(existing, update, field_label="string_list", redact=False)


def merge_redacted_strings(
    existing: Sequence[str] | None,
    update: Sequence[str] | None,
) -> list[str]:
    """Replay-safe ordered string accumulation with secret scrubbing before state writes."""
    return _merge_strings(existing, update, field_label="diagnostic_list", redact=True)


def accumulate_non_negative_int(existing: int | None, update: int | None) -> int:
    """Monotonic counter reducer summing non-negative per-step delta increments.

    Nodes owning ``api_requests_made``, ``pages_fetched``, and ``skill_batches_completed``
    must emit per-step/per-worker deltas (e.g., ``1``), not cumulative totals. Because this
    reducer sums deltas, LangGraph checkpoint boundaries protect replay, whereas direct
    repeated calls with a non-zero delta are additive rather than idempotent.
    """
    base = 0 if existing is None else existing
    if isinstance(base, bool) or not isinstance(base, int):
        raise TypeError(f"Counter existing value must be an int, got {type(base).__name__}.")
    if base < 0:
        raise ValueError(f"Counter existing value cannot be negative, got {base}.")

    if update is None:
        return base
    if isinstance(update, bool) or not isinstance(update, int):
        raise TypeError(f"Counter update must be an int, got {type(update).__name__}.")
    if update < 0:
        raise ValueError(f"Monotonic counter update cannot be negative, got {update}.")

    return base + update


# ---------------------------------------------------------------------------
# Typed LangGraph State Schema (all 65 fields from STATE_SCHEMA.md)
# ---------------------------------------------------------------------------


class AgentState(TypedDict):
    """Typed shared LangGraph state for a single Talent Market Scout run."""

    # 1. Request and intake information
    raw_request: RawRequestPayload
    role: str
    location: str
    seniority: str | None
    work_mode: str | None
    currency: str | None
    additional_requirements: str | None
    effective_role: str
    effective_location: str
    applied_preferences: AppliedPreferences

    # 2. Clarity assessment and clarification
    is_request_clear: bool
    clarity_rationale: str | None
    clarification_questions: list[str]
    clarification_answers: dict[str, str]
    clarification_round_count: int
    clarification_assumptions: Annotated[list[str], merge_unique_strings]

    # 3. Search plan and user approval
    search_plan: SearchPlanState | None
    plan_approval_enabled: bool
    plan_approved: bool | None
    plan_modifications: Annotated[list[str], merge_unique_strings]

    # 4. Adzuna retrieval and pagination/batching
    search_queries_executed: Annotated[list[SearchQueryLogEntry], merge_query_logs]
    api_total_count: int | None
    api_requests_made: Annotated[int, accumulate_non_negative_int]
    pages_fetched: Annotated[int, accumulate_non_negative_int]
    batch_mode_required: bool
    skill_batches_total: int
    skill_batches_completed: Annotated[int, accumulate_non_negative_int]

    # 5. Posting storage, deduplication and filtering
    raw_retrieval_batches: Annotated[
        dict[str, list[PostingRecordState]], merge_retrieval_batches
    ]
    raw_postings: list[PostingRecordState]
    deduped_postings: list[PostingRecordState]
    filtered_postings: list[PostingRecordState]
    duplicates_removed_count: int
    irrelevant_removed_count: int
    is_sufficient_postings: bool

    # 6. Retry and broadening tracking
    retry_count: int
    broadening_history: Annotated[list[BroadeningHistoryEntry], merge_broadening_history]
    insufficiency_reason: str | None

    # 7. Skill extraction and normalization (D-03 Option A separation)
    extracted_posting_skills: Annotated[
        list[PostingSkillExtractionState], merge_skills_by_posting_id
    ]
    normalized_skill_counts: list[NormalizedSkillCount]
    normalized_soft_skill_counts: list[NormalizedSkillCount]
    skill_variant_merges: dict[str, list[str]]
    skill_extraction_warnings: Annotated[list[str], merge_redacted_strings]

    # 8. Market analytics and salary statistics
    demand_stats: DemandStatsState | None
    compensation_stats: CompensationStatsState | None
    truncated_description_count: int
    truncated_description_pct: float
    analysis_mode: AnalysisMode | None

    # 9. Confidence and hiring outlook
    overall_confidence: ConfidenceTag | None
    confidence_factors: ConfidenceFactorsDict
    hiring_outlook: HiringOutlookLabel | None
    hiring_outlook_justification: str | None

    # 10. Generated talent market brief
    market_brief: TalentMarketBriefState | None
    brief_json: str | None
    brief_markdown: str | None

    # 11. Run notes, warnings, and errors
    run_notes: Annotated[list[RunNoteEvent], merge_events_by_id]
    data_limitations: Annotated[list[str], merge_redacted_strings]
    warnings: Annotated[list[str], merge_redacted_strings]
    errors: Annotated[list[str], merge_redacted_strings]
    is_fatal_error: bool
    degraded_mode: bool

    # 12. Execution metadata and status
    run_status: RunStatus
    current_stage: str
    messages: Annotated[list[AnyMessage], add_messages]
    started_at: str | None
    completed_at: str | None


_VALID_AGENT_STATE_KEYS: frozenset[str] = frozenset(AgentState.__annotations__.keys())


def create_initial_state(
    overrides: Mapping[str, object] | None = None,
) -> AgentState:
    """Return a fresh ``AgentState`` dictionary matching ``STATE_SCHEMA.md`` §6 defaults.

    Every call constructs independent mutable containers so separate runs or threads never
    share state objects. Optional ``overrides`` may supply known ``AgentState`` keys
    (deep-copied where mutable); unknown keys raise ``ValueError``.
    """
    state: AgentState = {
        # 1. Request and intake
        "raw_request": {},
        "role": "",
        "location": "",
        "seniority": None,
        "work_mode": None,
        "currency": None,
        "additional_requirements": None,
        "effective_role": "",
        "effective_location": "",
        "applied_preferences": {},
        # 2. Clarity and clarification
        "is_request_clear": False,
        "clarity_rationale": None,
        "clarification_questions": [],
        "clarification_answers": {},
        "clarification_round_count": 0,
        "clarification_assumptions": [],
        # 3. Search plan and approval
        "search_plan": None,
        "plan_approval_enabled": False,
        "plan_approved": None,
        "plan_modifications": [],
        # 4. Adzuna retrieval and batching
        "search_queries_executed": [],
        "api_total_count": None,
        "api_requests_made": 0,
        "pages_fetched": 0,
        "batch_mode_required": False,
        "skill_batches_total": 0,
        "skill_batches_completed": 0,
        # 5. Postings, dedup, and filtering
        "raw_retrieval_batches": {},
        "raw_postings": [],
        "deduped_postings": [],
        "filtered_postings": [],
        "duplicates_removed_count": 0,
        "irrelevant_removed_count": 0,
        "is_sufficient_postings": False,
        # 6. Retry and broadening
        "retry_count": 0,
        "broadening_history": [],
        "insufficiency_reason": None,
        # 7. Skill extraction and normalization
        "extracted_posting_skills": [],
        "normalized_skill_counts": [],
        "normalized_soft_skill_counts": [],
        "skill_variant_merges": {},
        "skill_extraction_warnings": [],
        # 8. Analytics and salary stats
        "demand_stats": None,
        "compensation_stats": None,
        "truncated_description_count": 0,
        "truncated_description_pct": 0.0,
        "analysis_mode": None,
        # 9. Confidence and hiring outlook
        "overall_confidence": None,
        "confidence_factors": {},
        "hiring_outlook": None,
        "hiring_outlook_justification": None,
        # 10. Generated brief
        "market_brief": None,
        "brief_json": None,
        "brief_markdown": None,
        # 11. Run notes, warnings, and errors
        "run_notes": [],
        "data_limitations": [],
        "warnings": [],
        "errors": [],
        "is_fatal_error": False,
        "degraded_mode": False,
        # 12. Execution metadata and status
        "run_status": "initialized",
        "current_stage": "intake",
        "messages": [],
        "started_at": None,
        "completed_at": None,
    }

    if overrides is not None:
        if not isinstance(overrides, Mapping):
            raise TypeError("overrides must be a mapping when provided.")
        unknown_keys = sorted(set(overrides.keys()) - _VALID_AGENT_STATE_KEYS)
        if unknown_keys:
            raise ValueError(f"Unknown AgentState override key(s): {', '.join(unknown_keys)}")
        mutable_state = cast(dict[str, object], state)
        for key, value in overrides.items():
            mutable_state[key] = value.model_copy(deep=True) if isinstance(value, BaseModel) else deepcopy(value)

    return state
