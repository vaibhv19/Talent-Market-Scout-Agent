"""Streamlit application controller and runner integration for Talent Market Scout (Task 67).

Orchestrates session-state lifecycle, single-thread HITL clarification pause/resume,
lazy runner initialization, and Task 24 screen routing without duplicating workflow logic.
"""

from __future__ import annotations

from collections.abc import Mapping
import hashlib
import json
import logging
import threading
from typing import Any
import uuid

import streamlit as st

from talent_scout.config.settings import (
    ConfigError,
    PublicGuardSettings,
    configure_logging,
    load_public_guard_settings,
    load_settings,
)
from talent_scout.services.llm import (
    LLMConfigurationError,
    create_bound_adzuna_model,
    create_gemini_chat_model,
)
from talent_scout.services.memory_store import create_preference_store
from talent_scout.services.renderer import render_brief
from talent_scout.services.runner import BriefExecutionResult, TalentMarketScoutRunner
from talent_scout.ui.components import (
    apply_intake_values_to_widget_state,
    apply_plan_values_to_widget_state,
    render_cancelled_state,
    render_clarification_section,
    render_error_state,
    render_intake_section,
    render_market_brief_tabs,
    render_plan_approval_section,
    render_sidebar,
    render_stage_stepper,
)
from talent_scout.ui.styles import callout_html, inject_styles
from talent_scout.utils.redaction import redact_exception, redact_secrets

_WIDGET_DEFAULTS: dict[str, object] = {
    "intake_role": "",
    "intake_location": "",
    "intake_seniority": "Not specified",
    "intake_work_mode": "Not specified",
    "intake_currency": "",
    "intake_additional_requirements": "",
}


_LOGGER = logging.getLogger("talent_scout.ui.app")

_PROCESS_GUARD_LOCK = threading.Lock()
_PROCESS_LIVE_RUNS = 0


def reset_process_live_run_counter() -> None:
    """Reset the ephemeral process-local live-run counter (for isolated offline tests)."""
    global _PROCESS_LIVE_RUNS
    with _PROCESS_GUARD_LOCK:
        _PROCESS_LIVE_RUNS = 0


def get_process_live_runs() -> int:
    """Return the current process-local live-run count (resets on restart/spin-down)."""
    with _PROCESS_GUARD_LOCK:
        return _PROCESS_LIVE_RUNS


def _try_reserve_live_run_slot(
    guard: PublicGuardSettings,
    *,
    session_runs: int,
    access_granted: bool,
    access_candidate: str | None,
) -> tuple[bool, bool, str | None]:
    """Evaluate deployment guards and reserve an ephemeral process-local slot atomically."""
    global _PROCESS_LIVE_RUNS
    if not guard.live_api_enabled:
        return False, False, "Live API execution is currently disabled (LIVE_API_ENABLED=false)."
    if guard.is_production_unprotected():
        return (
            False,
            False,
            "Public deployment safeguard: configure APP_ACCESS_CODE before executing live runs in production.",
        )
    if guard.requires_access_code() and not access_granted and not guard.verify_access_code(access_candidate):
        return False, False, "Access passcode required. Enter the valid Access Passcode in the sidebar."
    if guard.max_live_runs_per_session is not None and session_runs >= guard.max_live_runs_per_session:
        return (
            False,
            False,
            f"Session live-run limit ({guard.max_live_runs_per_session}) reached for this browser session "
            "(resets on reload or new tab).",
        )

    with _PROCESS_GUARD_LOCK:
        if guard.max_live_runs_total is not None and _PROCESS_LIVE_RUNS >= guard.max_live_runs_total:
            return (
                False,
                False,
                f"Instance live-run limit ({guard.max_live_runs_total}) reached for this server process "
                "(ephemeral; resets on restart, redeploy, or spin-down).",
            )
        if guard.max_live_runs_total is not None:
            _PROCESS_LIVE_RUNS += 1
            return True, True, None
        return True, False, None


def _release_process_live_run_slot() -> None:
    """Release an unused process-local slot after clean HITL pause, cancel, or pre-API failure."""
    global _PROCESS_LIVE_RUNS
    with _PROCESS_GUARD_LOCK:
        if _PROCESS_LIVE_RUNS > 0:
            _PROCESS_LIVE_RUNS -= 1


def _finalize_live_run_reservation(*, keep_reserved_slot: bool, reserved_slot: bool) -> None:
    """Commit session/process run accounting or release unused process-local reservations."""
    if keep_reserved_slot:
        st.session_state["ui_session_live_runs"] = (
            int(st.session_state.get("ui_session_live_runs") or 0) + 1
        )
    elif reserved_slot:
        _release_process_live_run_slot()
    st.session_state["ui_is_submitting"] = False


def _sync_access_granted_state(guard: PublicGuardSettings) -> bool:
    if not guard.requires_access_code():
        return True
    if st.session_state.get("ui_access_granted"):
        return True
    candidate = st.session_state.get("ui_access_code_input")
    if guard.verify_access_code(candidate if isinstance(candidate, str) else None):
        st.session_state["ui_access_granted"] = True
        return True
    return False


def _load_active_guard() -> PublicGuardSettings:
    try:
        return load_public_guard_settings()
    except ConfigError as exc:
        _LOGGER.warning("Invalid public guard configuration (%s); failing closed.", redact_exception(exc))
        return PublicGuardSettings(app_env="production", live_api_enabled=False)


def _build_sidebar_guard_status(guard: PublicGuardSettings) -> dict[str, Any] | None:
    access_granted = _sync_access_granted_state(guard)
    show_guard = (
        not guard.live_api_enabled
        or guard.is_production_unprotected()
        or guard.requires_access_code()
        or guard.max_live_runs_per_session is not None
        or guard.max_live_runs_total is not None
    )
    if not show_guard:
        return None
    return {
        "requires_access_code": guard.requires_access_code(),
        "access_granted": access_granted,
        "live_api_enabled": guard.live_api_enabled,
        "production_unprotected": guard.is_production_unprotected(),
        "max_live_runs_per_session": guard.max_live_runs_per_session,
        "max_live_runs_total": guard.max_live_runs_total,
        "session_live_runs": int(st.session_state.get("ui_session_live_runs") or 0),
        "process_live_runs": get_process_live_runs(),
    }


def _did_result_consume_live_quota(result: BriefExecutionResult) -> bool:
    if result.interrupted:
        return False
    state = dict(result.state or {})
    if state.get("run_status") == "cancelled":
        return False
    if int(state.get("api_requests_made") or 0) > 0:
        return True
    if state.get("current_stage") == "intake" and state.get("is_fatal_error"):
        return False
    return True


def build_default_runner() -> TalentMarketScoutRunner:
    """Build a live ``TalentMarketScoutRunner`` from validated ``Settings`` and ``InMemoryStore``.

    Never called at module import time; external clients are instantiated lazily on
    first valid execution and retained in ``st.session_state`` across reruns.
    """
    settings = load_settings()
    configure_logging(settings)
    _LOGGER.info(
        "Initializing TalentMarketScoutRunner (app_env=%s, model=%s, adzuna_enable_retries=%s).",
        settings.app_env,
        settings.gemini_model,
        settings.adzuna_enable_retries,
    )
    bound_model, adzuna_tool = create_bound_adzuna_model(settings)
    skill_extractor_llm = create_gemini_chat_model(settings)
    brief_generator_llm = create_gemini_chat_model(settings)
    return TalentMarketScoutRunner(
        bound_model=bound_model,
        adzuna_tool=adzuna_tool,
        skill_extractor_llm=skill_extractor_llm,
        brief_generator_llm=brief_generator_llm,
        store=create_preference_store(),
    )


def _init_session_state() -> None:
    """Initialize run-scoped controller keys in ``st.session_state``."""
    defaults: dict[str, object] = {
        "ui_user_id": str(uuid.uuid4()),
        "ui_thread_id": str(uuid.uuid4()),
        "ui_run_status": "initialized",
        "ui_interrupt_payload": None,
        "ui_last_result": None,
        "ui_runner": None,
        "ui_is_submitting": False,
        "ui_submitted_thread_id": None,
        "ui_active_interrupt_id": None,
        "ui_resumed_interrupt_id": None,
        "ui_error_message": None,
        "ui_session_notice": None,
        "ui_confirm_reset": False,
        "ui_plan_approval_enabled": True,
        "ui_session_live_runs": 0,
        "ui_access_granted": False,
    }
    for key, val in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = val
    for widget_key, widget_default in _WIDGET_DEFAULTS.items():
        if widget_key not in st.session_state:
            st.session_state[widget_key] = widget_default


def _reset_session_state(
    *,
    notice: str | None = None,
    prefill: Mapping[str, Any] | None = None,
) -> None:
    """Reset run-scoped state with a fresh UUID4 ``thread_id`` while retaining the runner."""
    st.session_state["ui_thread_id"] = str(uuid.uuid4())
    st.session_state["ui_run_status"] = "initialized"
    st.session_state["ui_interrupt_payload"] = None
    st.session_state["ui_last_result"] = None
    st.session_state["ui_is_submitting"] = False
    st.session_state["ui_submitted_thread_id"] = None
    st.session_state["ui_active_interrupt_id"] = None
    st.session_state["ui_resumed_interrupt_id"] = None
    st.session_state["ui_error_message"] = None
    st.session_state["ui_session_notice"] = notice
    st.session_state["ui_confirm_reset"] = False

    if prefill is not None:
        apply_intake_values_to_widget_state(prefill)
    else:
        for widget_key, widget_default in _WIDGET_DEFAULTS.items():
            st.session_state[widget_key] = widget_default


def _compute_interrupt_id(thread_id: str, payload: Mapping[str, Any]) -> str:
    """Derive a deterministic idempotency token for an active HITL interrupt."""
    interrupt_type = str(payload.get("interrupt_type") or "clarification_required")
    if interrupt_type == "search_plan_approval":
        signature: dict[str, Any] = {
            "thread_id": thread_id,
            "interrupt_type": interrupt_type,
            "search_plan": payload.get("search_plan"),
        }
    else:
        signature = {
            "thread_id": thread_id,
            "interrupt_type": interrupt_type,
            "round": payload.get("clarification_round", 1),
            "questions": list(payload.get("questions") or ()),
        }
    encoded = json.dumps(signature, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _resolve_runner(
    injected_runner: TalentMarketScoutRunner | None,
    *,
    create_if_missing: bool,
) -> TalentMarketScoutRunner | None:
    """Return the injected or cached session runner, initializing lazily when allowed."""
    if injected_runner is not None:
        return injected_runner
    cached = st.session_state.get("ui_runner")
    if cached is not None:
        return cached
    if not create_if_missing:
        return None

    created = build_default_runner()
    st.session_state["ui_runner"] = created
    return created


def _apply_execution_result(result: BriefExecutionResult) -> None:
    """Synchronize ``BriefExecutionResult`` into lightweight ``st.session_state`` keys."""
    state = dict(result.state or {})
    api_requests = int(state.get("api_requests_made") or 0)

    if result.interrupted:
        payload = (
            dict(result.interrupt_payload)
            if isinstance(result.interrupt_payload, Mapping)
            else {"questions": []}
        )
        interrupt_type = str(payload.get("interrupt_type") or "")
        if interrupt_type == "search_plan_approval":
            st.session_state["ui_run_status"] = "awaiting_plan_approval"
            raw_plan = payload.get("search_plan")
            if isinstance(raw_plan, Mapping):
                apply_plan_values_to_widget_state(raw_plan)
        else:
            st.session_state["ui_run_status"] = "awaiting_clarification"
        st.session_state["ui_interrupt_payload"] = payload
        st.session_state["ui_active_interrupt_id"] = _compute_interrupt_id(
            result.thread_id, payload
        )
        st.session_state["ui_last_result"] = {"api_requests_made": api_requests}
        st.session_state["ui_error_message"] = None
        return

    st.session_state["ui_interrupt_payload"] = None
    st.session_state["ui_active_interrupt_id"] = None

    if state.get("run_status") == "cancelled":
        st.session_state["ui_run_status"] = "cancelled"
        st.session_state["ui_last_result"] = {"api_requests_made": api_requests}
        st.session_state["ui_error_message"] = None
        return

    if state.get("is_fatal_error") or state.get("run_status") == "failed" or result.market_brief is None:
        errors = [redact_secrets(str(err)) for err in (state.get("errors") or ())]
        message = "; ".join(e for e in errors if e) or (
            "Execution did not produce a validated Market Brief."
        )
        st.session_state["ui_run_status"] = "failed"
        st.session_state["ui_error_message"] = message
        st.session_state["ui_last_result"] = {
            "api_requests_made": api_requests,
            "errors": errors or [message],
        }
        return

    brief = result.market_brief
    brief_json = result.brief_json
    brief_markdown = result.brief_markdown
    if not brief_json or not brief_markdown:
        rendered = render_brief(brief)
        brief_json = brief_json or rendered.brief_json
        brief_markdown = brief_markdown or rendered.brief_markdown

    raw_status = str(state.get("run_status") or "")
    if raw_status in ("completed", "degraded_completed"):
        terminal_status = raw_status
    else:
        terminal_status = "degraded_completed" if brief.analysis_mode != "normal" else "completed"

    st.session_state["ui_run_status"] = terminal_status
    st.session_state["ui_error_message"] = None
    st.session_state["ui_last_result"] = {
        "market_brief": brief,
        "brief_json": brief_json,
        "brief_markdown": brief_markdown,
        "confidence_factors": dict(state.get("confidence_factors") or {}),
        "filtered_postings": list(state.get("filtered_postings") or ()),
        "truncated_description_pct": float(state.get("truncated_description_pct") or 0.0),
        "retry_count": int(state.get("retry_count") or 0),
        "api_requests_made": api_requests,
        "warnings": list(state.get("warnings") or ()),
        "data_limitations": list(state.get("data_limitations") or ()),
    }


def _record_failure(exc: BaseException, *, is_config: bool = False) -> None:
    """Record a secret-redacted failure state cleanly without exposing tracebacks."""
    if is_config:
        msg = (
            "Configuration error: required API credentials are missing or invalid. "
            "Check .env configuration and retry."
        )
    else:
        msg = redact_exception(exc)

    st.session_state["ui_run_status"] = "failed"
    st.session_state["ui_error_message"] = msg
    _LOGGER.error("Workflow failure: %s", msg)
    prev_result = st.session_state.get("ui_last_result")
    api_reqs = int(prev_result.get("api_requests_made", 0)) if isinstance(prev_result, Mapping) else 0
    st.session_state["ui_last_result"] = {
        "api_requests_made": api_reqs,
        "errors": [msg],
    }


def _update_status_box_after_run(status_box: Any, *, interrupted: bool) -> None:
    if interrupted:
        label = (
            "Search plan review required"
            if st.session_state["ui_run_status"] == "awaiting_plan_approval"
            else "Clarification required"
        )
        status_box.update(label=label, state="complete", expanded=False)
    elif st.session_state["ui_run_status"] == "cancelled":
        status_box.update(label="Search cancelled", state="complete", expanded=False)
    elif st.session_state["ui_run_status"] == "failed":
        status_box.update(label="Workflow stopped", state="error", expanded=False)
    else:
        status_box.update(label="Market brief ready", state="complete", expanded=False)


def _handle_intake_submit(
    validated_request: Mapping[str, object],
    injected_runner: TalentMarketScoutRunner | None,
) -> None:
    """Execute ``runner.start_run()`` once per fresh thread with duplicate guards."""
    thread_id = str(st.session_state["ui_thread_id"])
    if (
        st.session_state.get("ui_is_submitting")
        or st.session_state.get("ui_run_status") != "initialized"
        or st.session_state.get("ui_submitted_thread_id") == thread_id
    ):
        return

    guard = _load_active_guard()
    access_granted = _sync_access_granted_state(guard)
    candidate_code = st.session_state.get("ui_access_code_input")
    allowed, reserved_slot, block_reason = _try_reserve_live_run_slot(
        guard,
        session_runs=int(st.session_state.get("ui_session_live_runs") or 0),
        access_granted=access_granted,
        access_candidate=candidate_code if isinstance(candidate_code, str) else None,
    )
    if not allowed:
        _LOGGER.warning("Blocked intake execution on thread %s: %s", thread_id[:8], block_reason)
        st.session_state["ui_session_notice"] = block_reason
        return

    st.session_state["ui_is_submitting"] = True
    st.session_state["ui_submitted_thread_id"] = thread_id
    st.session_state["ui_session_notice"] = None
    keep_reserved_slot = False

    try:
        active_runner = _resolve_runner(injected_runner, create_if_missing=True)
        assert active_runner is not None
        plan_approval_enabled = bool(st.session_state.get("ui_plan_approval_enabled", True))
        with st.status("Running Talent Market Scout...", expanded=True) as status_box:
            st.write("Validating request clarity and preparing search...")
            start_kwargs: dict[str, Any] = {
                "thread_id": thread_id,
                "raw_request": validated_request,
                "initial_overrides": {"plan_approval_enabled": plan_approval_enabled},
            }
            if getattr(active_runner, "store", None) is not None:
                start_kwargs["user_id"] = (
                    getattr(active_runner, "user_id", None)
                    or str(st.session_state["ui_user_id"])
                )
            # Once start_run() is entered, execution can reach external API calls; keep the
            # process slot reserved if an unexpected exception occurs mid-flight.
            keep_reserved_slot = True
            result = active_runner.start_run(**start_kwargs)
            keep_reserved_slot = _did_result_consume_live_quota(result)
            _apply_execution_result(result)
            _update_status_box_after_run(status_box, interrupted=result.interrupted)
    except (ConfigError, LLMConfigurationError) as exc:
        keep_reserved_slot = False
        _record_failure(exc, is_config=True)
    except Exception as exc:
        _record_failure(exc, is_config=False)
    finally:
        _finalize_live_run_reservation(
            keep_reserved_slot=keep_reserved_slot,
            reserved_slot=reserved_slot,
        )


def _handle_interrupt_resume(
    *,
    expected_status: str,
    expected_node: str,
    resume_payload: object,
    injected_runner: TalentMarketScoutRunner | None,
    status_title: str,
    progress_text: str,
) -> None:
    """Verify an active HITL checkpoint and resume the same thread exactly once."""
    thread_id = str(st.session_state["ui_thread_id"])
    active_interrupt_id = st.session_state.get("ui_active_interrupt_id")
    if (
        st.session_state.get("ui_is_submitting")
        or st.session_state.get("ui_run_status") != expected_status
        or active_interrupt_id is None
        or st.session_state.get("ui_resumed_interrupt_id") == active_interrupt_id
    ):
        return

    active_runner = _resolve_runner(injected_runner, create_if_missing=False)
    if active_runner is None:
        _reset_session_state(
            notice="Your previous in-memory session expired after an app restart; start a fresh search below."
        )
        return

    try:
        snapshot = active_runner.inspect_state(thread_id=thread_id)
    except Exception as exc:
        _record_failure(exc, is_config=False)
        return

    if not getattr(snapshot, "values", None):
        _reset_session_state(
            notice="Your previous in-memory session expired after an app restart; start a fresh search below."
        )
        return

    next_nodes = getattr(snapshot, "next", ()) or ()
    if expected_node not in next_nodes:
        st.session_state["ui_session_notice"] = (
            f"This thread is no longer awaiting '{expected_node}'; state has been synchronized."
        )
        snap_values = dict(snapshot.values)
        raw_brief = snap_values.get("market_brief")
        if raw_brief is not None:
            from talent_scout.schemas.brief import TalentMarketBrief

            brief_obj = (
                raw_brief
                if isinstance(raw_brief, TalentMarketBrief)
                else TalentMarketBrief.model_validate(raw_brief)
            )
            _apply_execution_result(
                BriefExecutionResult(
                    thread_id=thread_id,
                    interrupted=False,
                    interrupt_payload=None,
                    state=snap_values,
                    market_brief=brief_obj,
                    brief_json=snap_values.get("brief_json"),
                    brief_markdown=snap_values.get("brief_markdown"),
                )
            )
        return

    is_cancel_decision = (
        expected_node == "search_approval"
        and isinstance(resume_payload, Mapping)
        and resume_payload.get("approved") is False
    )
    reserved_slot = False
    if not is_cancel_decision:
        guard = _load_active_guard()
        access_granted = _sync_access_granted_state(guard)
        candidate_code = st.session_state.get("ui_access_code_input")
        allowed, reserved_slot, block_reason = _try_reserve_live_run_slot(
            guard,
            session_runs=int(st.session_state.get("ui_session_live_runs") or 0),
            access_granted=access_granted,
            access_candidate=candidate_code if isinstance(candidate_code, str) else None,
        )
        if not allowed:
            _LOGGER.warning("Blocked resume execution on thread %s: %s", thread_id[:8], block_reason)
            st.session_state["ui_session_notice"] = block_reason
            return

    st.session_state["ui_is_submitting"] = True
    st.session_state["ui_resumed_interrupt_id"] = active_interrupt_id
    st.session_state["ui_session_notice"] = None
    keep_reserved_slot = False

    try:
        with st.status(status_title, expanded=True) as status_box:
            st.write(progress_text)
            resume_kwargs: dict[str, Any] = {
                "thread_id": thread_id,
                "resume_payload": resume_payload,
            }
            if getattr(active_runner, "store", None) is not None:
                resume_kwargs["user_id"] = (
                    getattr(active_runner, "user_id", None)
                    or str(st.session_state["ui_user_id"])
                )
            # Non-cancel resumes may execute Adzuna/Gemini calls; retain the reserved slot if an
            # unexpected exception aborts execution mid-run.
            keep_reserved_slot = not is_cancel_decision
            result = active_runner.resume_run(**resume_kwargs)
            keep_reserved_slot = False if is_cancel_decision else _did_result_consume_live_quota(result)
            _apply_execution_result(result)
            _update_status_box_after_run(status_box, interrupted=result.interrupted)
    except (ConfigError, LLMConfigurationError) as exc:
        keep_reserved_slot = False
        _record_failure(exc, is_config=True)
    except Exception as exc:
        _record_failure(exc, is_config=False)
    finally:
        _finalize_live_run_reservation(
            keep_reserved_slot=keep_reserved_slot,
            reserved_slot=reserved_slot,
        )


def _handle_clarification_resume(
    answers: Mapping[str, str],
    injected_runner: TalentMarketScoutRunner | None,
) -> None:
    """Verify active clarification checkpoint and resume the same thread once."""
    _handle_interrupt_resume(
        expected_status="awaiting_clarification",
        expected_node="clarification",
        resume_payload=dict(answers),
        injected_runner=injected_runner,
        status_title="Resuming Talent Market Scout...",
        progress_text="Applying clarifications and continuing workflow...",
    )


def _handle_plan_approval_resume(
    decision: Mapping[str, object],
    injected_runner: TalentMarketScoutRunner | None,
) -> None:
    """Verify active search_approval checkpoint and resume or cancel the same thread once."""
    _handle_interrupt_resume(
        expected_status="awaiting_plan_approval",
        expected_node="search_approval",
        resume_payload=dict(decision),
        injected_runner=injected_runner,
        status_title="Applying Search Plan Decision...",
        progress_text="Processing plan approval decision...",
    )


def _guard_active_checkpoint(injected_runner: TalentMarketScoutRunner | None) -> None:
    """Detect lost ``MemorySaver`` checkpoints gracefully across server restarts."""
    if st.session_state.get("ui_run_status") not in (
        "awaiting_clarification",
        "awaiting_plan_approval",
    ):
        return
    active_runner = _resolve_runner(injected_runner, create_if_missing=False)
    if active_runner is None:
        _reset_session_state(
            notice="Your previous in-memory session expired after an app restart; start a fresh search below."
        )
        return
    thread_id = str(st.session_state["ui_thread_id"])
    try:
        snapshot = active_runner.inspect_state(thread_id=thread_id)
    except Exception:
        return
    if not getattr(snapshot, "values", None):
        _reset_session_state(
            notice="Your previous in-memory session expired after an app restart; start a fresh search below."
        )


def render_app(runner: TalentMarketScoutRunner | None = None) -> None:
    """Render the Talent Market Scout Streamlit workspace."""
    _init_session_state()
    inject_styles(st)

    _guard_active_checkpoint(runner)

    run_status = str(st.session_state["ui_run_status"])
    thread_id = str(st.session_state["ui_thread_id"])
    last_result = st.session_state.get("ui_last_result")

    guard = _load_active_guard()
    sidebar_action, plan_review_enabled = render_sidebar(
        run_status=run_status,
        confirm_reset=bool(st.session_state.get("ui_confirm_reset")),
        plan_approval_enabled=bool(st.session_state.get("ui_plan_approval_enabled", True)),
        guard_status=_build_sidebar_guard_status(guard),
    )
    st.session_state["ui_plan_approval_enabled"] = plan_review_enabled
    if sidebar_action == "ask_confirm":
        st.session_state["ui_confirm_reset"] = True
        st.rerun()
    elif sidebar_action == "cancel_confirm":
        st.session_state["ui_confirm_reset"] = False
        st.rerun()
    elif sidebar_action == "reset":
        _reset_session_state()
        st.rerun()

    notice = st.session_state.get("ui_session_notice")
    is_submitting = bool(st.session_state.get("ui_is_submitting"))

    if run_status == "initialized":
        validated_request = render_intake_section(
            is_submitting=is_submitting,
            session_notice=notice if isinstance(notice, str) else None,
        )
        if validated_request is not None:
            _handle_intake_submit(validated_request, runner)
            st.rerun()
        return

    render_stage_stepper(run_status)

    if isinstance(notice, str) and notice.strip():
        st.markdown(
            callout_html("Session Notice", notice.strip(), tone="info"),
            unsafe_allow_html=True,
        )

    if run_status == "awaiting_clarification":
        payload = st.session_state.get("ui_interrupt_payload")
        payload_map = payload if isinstance(payload, Mapping) else {}
        answers, revise_clicked = render_clarification_section(
            interrupt_payload=payload_map,
            is_submitting=is_submitting,
        )
        if revise_clicked:
            orig = payload_map.get("original_request")
            prefill = orig if isinstance(orig, Mapping) else None
            _reset_session_state(prefill=prefill)
            st.rerun()
        if answers is not None:
            _handle_clarification_resume(answers, runner)
            st.rerun()
        return

    if run_status == "awaiting_plan_approval":
        payload = st.session_state.get("ui_interrupt_payload")
        payload_map = payload if isinstance(payload, Mapping) else {}
        decision = render_plan_approval_section(
            interrupt_payload=payload_map,
            is_submitting=is_submitting,
        )
        if decision is not None:
            _handle_plan_approval_resume(decision, runner)
            st.rerun()
        return

    if run_status in ("completed", "degraded_completed"):
        if not isinstance(last_result, Mapping) or last_result.get("market_brief") is None:
            _reset_session_state(
                notice="Completed brief data was unavailable in session state; please run a new search."
            )
            st.rerun()
            return
        if st.button("New Search", key="top_new_search"):
            _reset_session_state()
            st.rerun()
        render_market_brief_tabs(
            brief=last_result["market_brief"],
            brief_json=str(last_result["brief_json"]),
            brief_markdown=str(last_result["brief_markdown"]),
            state=last_result,
        )
        return

    if run_status == "cancelled":
        if render_cancelled_state(thread_id=thread_id):
            _reset_session_state()
            st.rerun()
        return

    # Failed / fallback terminal state
    err_list: list[str] = []
    if isinstance(last_result, Mapping) and last_result.get("errors"):
        err_list = [str(e) for e in last_result["errors"]]
    elif st.session_state.get("ui_error_message"):
        err_list = [str(st.session_state["ui_error_message"])]

    if render_error_state(error_messages=err_list, thread_id=thread_id):
        _reset_session_state()
        st.rerun()


def main() -> None:
    """Configure logging, page metadata, and render the Streamlit workspace."""
    configure_logging()
    st.set_page_config(
        page_title="Talent Market Scout",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    render_app()
