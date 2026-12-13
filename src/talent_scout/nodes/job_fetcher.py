"""Job-fetching LangGraph node executing model-selected Adzuna ``@tool`` calls (Task 40).

Aligned with ``docs/STATE_SCHEMA.md`` §3.5, ``docs/ARCHITECTURE.md`` §6.1–6.2, and
``Decision D-04``:
- Prompts the tool-bound LLM using the validated ``SearchPlan``.
- Extracts, validates, and verifies model-selected ``search_adzuna_jobs`` arguments
  (country consistency, D-04 single-page ``page == 1``, ``results_per_page <= 50``)
  before invoking the tool.
- Records ``raw_retrieval_batches`` (keyed by deterministic ``retrieval_key``),
  ``api_requests_made``, ``pages_fetched``, ``api_total_count``,
  ``search_queries_executed``, ``warnings``, and redacted diagnostics.
- Treats zero-result payloads (``count=0``, ``results=[]``) as non-fatal.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import ValidationError

from talent_scout.schemas.posting import AdzunaSearchResult, PostingRecord
from talent_scout.schemas.search import (
    D04_MAX_PAGES_PER_ATTEMPT,
    D04_MAX_RESULTS_PER_PAGE,
    SearchPlan,
)
from talent_scout.schemas.state import AgentState, RunNoteEvent, SearchQueryLogEntry
from talent_scout.tools.adzuna_client import (
    AdzunaClientError,
    AdzunaRequestValidationError,
)
from talent_scout.tools.adzuna_tool import (
    ADZUNA_SEARCH_TOOL_NAME,
    AdzunaSearchToolInput,
    validate_adzuna_tool_args,
)
from talent_scout.utils.redaction import redact_secrets


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def build_retrieval_key(*, retry_count: int, query_index: int = 0, page: int = 1) -> str:
    """Build deterministic retrieval provenance key (e.g. ``r0_q0_p1``)."""
    return f"r{retry_count}_q{query_index}_p{page}"


def build_job_fetcher_prompt(
    plan: SearchPlan,
    *,
    retrieval_key: str,
) -> list[Any]:
    """Build system + human prompt instructing the bound model to call ``search_adzuna_jobs``."""
    system_prompt = (
        "You are a talent market research retrieval assistant. "
        f"Call the '{ADZUNA_SEARCH_TOOL_NAME}' tool exactly once using the exact "
        "SearchPlan parameters provided. Follow Decision D-04 strictly: page=1, "
        f"results_per_page <= {D04_MAX_RESULTS_PER_PAGE}, and preserve country_code."
    )
    user_payload = (
        f"Execute one Adzuna search with these validated SearchPlan values:\n"
        f"- country_code: {plan.country_code}\n"
        f"- primary_query: {plan.primary_query}\n"
        f"- location_filter: {plan.location_filter}\n"
        f"- results_per_page: {plan.results_per_page}\n"
        f"- max_days_old: {plan.max_days_old if plan.max_days_old is not None else 'omit'}\n"
        f"- page: {D04_MAX_PAGES_PER_ATTEMPT}\n"
        f"- retrieval_key: {retrieval_key}\n"
        f"Do not modify country_code or exceed {D04_MAX_RESULTS_PER_PAGE} results_per_page."
    )
    return [SystemMessage(content=system_prompt), HumanMessage(content=user_payload)]


def _read_attr_or_key(obj: object, name: str, default: object = None) -> object:
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def extract_and_validate_tool_call(
    ai_response: object,
    *,
    expected_plan: SearchPlan,
    expected_retrieval_key: str,
) -> AdzunaSearchToolInput:
    """Validate model-selected ``search_adzuna_jobs`` tool-call arguments strictly."""
    if ai_response is None:
        raise ValueError("Model returned None instead of a tool-calling response.")

    invalid_calls = _read_attr_or_key(ai_response, "invalid_tool_calls", ())
    if isinstance(invalid_calls, Sequence) and not isinstance(invalid_calls, (str, bytes)) and len(invalid_calls) > 0:
        raise ValueError(f"Model produced invalid tool call(s): {invalid_calls[0]!r}")

    tool_calls = _read_attr_or_key(ai_response, "tool_calls", ())
    if not isinstance(tool_calls, Sequence) or isinstance(tool_calls, (str, bytes)) or len(tool_calls) == 0:
        raise ValueError(
            f"Model response did not include a '{ADZUNA_SEARCH_TOOL_NAME}' tool call."
        )

    if len(tool_calls) > 1:
        raise ValueError(
            f"Decision D-04 permits exactly one tool call per retrieval attempt; got {len(tool_calls)}."
        )

    call = tool_calls[0]
    tool_name = _read_attr_or_key(call, "name")
    if not isinstance(tool_name, str) or tool_name.strip() != ADZUNA_SEARCH_TOOL_NAME:
        raise ValueError(
            f"Unexpected tool call {tool_name!r}; expected '{ADZUNA_SEARCH_TOOL_NAME}'."
        )

    raw_args = _read_attr_or_key(call, "args")
    if not isinstance(raw_args, Mapping):
        raise ValueError("Tool call arguments must be a JSON object/mapping.")

    validated = validate_adzuna_tool_args(raw_args)

    if validated.country_code != expected_plan.country_code:
        raise ValueError(
            f"Tool call country_code {validated.country_code!r} conflicts with SearchPlan "
            f"country_code {expected_plan.country_code!r}."
        )

    if not validated.retrieval_key:
        validated = validated.model_copy(update={"retrieval_key": expected_retrieval_key})

    return validated


def _coerce_tool_result(
    raw_output: object,
    *,
    validated_args: AdzunaSearchToolInput,
) -> AdzunaSearchResult:
    if isinstance(raw_output, AdzunaSearchResult):
        return raw_output
    if isinstance(raw_output, Mapping):
        return AdzunaSearchResult.model_validate(dict(raw_output))
    raise ValueError(
        f"Adzuna tool returned unexpected output type {type(raw_output).__name__}; expected dict or AdzunaSearchResult."
    )


def _coerce_search_plan(raw_plan: object) -> SearchPlan:
    if isinstance(raw_plan, SearchPlan):
        return raw_plan
    if isinstance(raw_plan, Mapping):
        return SearchPlan.model_validate(dict(raw_plan))
    raise ValueError("SearchPlan is missing or invalid in AgentState before job_fetcher.")


def _build_fatal_failure_update(
    *,
    state: AgentState,
    message: str,
    retrieval_key: str,
    api_requests_delta: int = 0,
    query_log: SearchQueryLogEntry | None = None,
) -> dict[str, object]:
    safe_msg = redact_secrets(message)
    now = _utc_now_iso()
    event: RunNoteEvent = {
        "event_id": f"job_fetcher_error_{retrieval_key}",
        "stage": "job_fetcher",
        "message": safe_msg,
        "timestamp": now,
        "level": "error",
    }
    updates: dict[str, object] = {
        "current_stage": "job_fetcher",
        "run_status": "failed",
        "is_fatal_error": True,
        "errors": [safe_msg],
        "run_notes": [event],
        "completed_at": state.get("completed_at") or now,
    }
    if api_requests_delta > 0:
        updates["api_requests_made"] = api_requests_delta
    if query_log is not None:
        updates["search_queries_executed"] = [query_log]
    return updates


def make_job_fetcher_node(
    bound_model: Any | None = None,
    adzuna_tool: Any | None = None,
) -> Callable[[AgentState], dict[str, object]]:
    """Create the ``job_fetcher`` graph node bound to a tool-calling LLM and Adzuna ``@tool``."""

    def _job_fetcher(state: AgentState) -> dict[str, object]:
        retry_count = state.get("retry_count", 0)
        if isinstance(retry_count, bool) or not isinstance(retry_count, int) or retry_count < 0:
            retry_count = 0
        retrieval_key = build_retrieval_key(retry_count=retry_count, query_index=0, page=1)

        if state.get("is_fatal_error"):
            return {
                "current_stage": "job_fetcher",
                "run_status": "failed",
            }

        # Preserve offline stub pass-through when unconfigured (no model & no tool supplied),
        # ensuring unconfigured test graphs never read .env or touch live APIs.
        if bound_model is None and adzuna_tool is None:
            return {"current_stage": "job_fetcher"}

        if bound_model is None or adzuna_tool is None:
            return _build_fatal_failure_update(
                state=state,
                message=(
                    "Job fetcher misconfiguration: both bound_model and adzuna_tool must be "
                    "provided together."
                ),
                retrieval_key=retrieval_key,
            )

        try:
            plan = _coerce_search_plan(state.get("search_plan"))
        except (ValidationError, ValueError) as exc:
            return _build_fatal_failure_update(
                state=state,
                message=f"Job fetching failed pre-call validation: {exc}",
                retrieval_key=retrieval_key,
            )

        prompt_messages = build_job_fetcher_prompt(plan, retrieval_key=retrieval_key)

        try:
            ai_response = bound_model.invoke(prompt_messages)
        except Exception as exc:
            return _build_fatal_failure_update(
                state=state,
                message=f"Model tool-argument selection failed during job_fetcher: {exc}",
                retrieval_key=retrieval_key,
            )

        try:
            validated_args = extract_and_validate_tool_call(
                ai_response,
                expected_plan=plan,
                expected_retrieval_key=retrieval_key,
            )
        except (ValidationError, ValueError, TypeError) as exc:
            return _build_fatal_failure_update(
                state=state,
                message=f"Invalid model tool call in job_fetcher: {exc}",
                retrieval_key=retrieval_key,
            )

        invoke_args = validated_args.model_dump()
        invoke_args["retrieval_key"] = retrieval_key

        try:
            raw_tool_output = adzuna_tool.invoke(invoke_args)
            search_result = _coerce_tool_result(
                raw_tool_output,
                validated_args=validated_args,
            )
        except AdzunaRequestValidationError as exc:
            return _build_fatal_failure_update(
                state=state,
                message=f"Adzuna tool pre-call validation failed: {exc}",
                retrieval_key=retrieval_key,
                api_requests_delta=0,
            )
        except AdzunaClientError as exc:
            attempts = getattr(exc, "attempts_made", 1)
            attempts_delta = attempts if isinstance(attempts, int) and attempts > 0 else 1
            failed_log: SearchQueryLogEntry = {
                "retrieval_key": retrieval_key,
                "query": validated_args.primary_query,
                "country_code": validated_args.country_code,
                "location_filter": validated_args.location_filter,
                "page": validated_args.page,
                "retry_count": retry_count,
                "api_total_count": None,
                "results_returned": 0,
                "outcome": f"error:{type(exc).__name__}",
                "timestamp": _utc_now_iso(),
            }
            return _build_fatal_failure_update(
                state=state,
                message=f"Adzuna job retrieval failed: {exc}",
                retrieval_key=retrieval_key,
                api_requests_delta=attempts_delta,
                query_log=failed_log,
            )
        except (ValidationError, ValueError, TypeError) as exc:
            return _build_fatal_failure_update(
                state=state,
                message=f"Invalid Adzuna tool output in job_fetcher: {exc}",
                retrieval_key=retrieval_key,
                api_requests_delta=1,
            )
        except Exception as exc:
            return _build_fatal_failure_update(
                state=state,
                message=f"Unexpected tool execution failure in job_fetcher: {exc}",
                retrieval_key=retrieval_key,
                api_requests_delta=1,
            )

        postings: list[PostingRecord] = list(search_result.postings)
        now = _utc_now_iso()
        query_log: SearchQueryLogEntry = {
            "retrieval_key": retrieval_key,
            "query": search_result.query,
            "country_code": search_result.country_code,
            "location_filter": search_result.location_filter,
            "page": search_result.page,
            "retry_count": retry_count,
            "api_total_count": search_result.api_total_count,
            "results_returned": len(postings),
            "outcome": "zero_results" if len(postings) == 0 else "ok",
            "timestamp": now,
        }
        note_level = "warning" if len(postings) == 0 else "info"
        run_note: RunNoteEvent = {
            "event_id": f"job_fetcher_ok_{retrieval_key}",
            "stage": "job_fetcher",
            "message": (
                f"Retrieved {len(postings)} postings (api_total_count={search_result.api_total_count}) "
                f"for {search_result.query!r} in {search_result.location_filter!r} "
                f"({search_result.country_code})."
            ),
            "timestamp": now,
            "level": note_level,
        }

        updates: dict[str, object] = {
            "current_stage": "job_fetcher",
            "raw_retrieval_batches": {retrieval_key: postings},
            "api_requests_made": 1,
            "pages_fetched": 1,
            "api_total_count": search_result.api_total_count,
            "search_queries_executed": [query_log],
            "run_notes": [run_note],
        }
        if search_result.parse_warnings:
            updates["warnings"] = list(search_result.parse_warnings)
        return updates

    return _job_fetcher


job_fetcher_node = make_job_fetcher_node()
