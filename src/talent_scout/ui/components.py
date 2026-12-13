"""Reusable Streamlit presentation components for Talent Market Scout (Task 24 / Task 67).

Strictly presentation-only: renders validated Pydantic contracts and ``AgentState``
slices without calling external APIs, LLMs, or duplicating analytics/normalization logic.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import html
import json
from typing import Any, Literal

import altair as alt
import pandas as pd
from pydantic import ValidationError
import streamlit as st

from talent_scout.nodes.search_approval import normalize_plan_approval_resume_payload
from talent_scout.schemas.brief import (
    INSUFFICIENT_DISCLOSED_SALARY_TEXT,
    TalentMarketBrief,
)
from talent_scout.schemas.request import HiringRequest, WorkMode
from talent_scout.schemas.search import D04_MAX_RESULTS_PER_PAGE, SearchPlan
from talent_scout.services.filtering import EssentialConstraints
from talent_scout.services.renderer import build_brief_slug
from talent_scout.services.sufficiency import (
    MAX_BROADENING_RETRIES,
    SUFFICIENCY_MIN_POSTINGS,
)
from talent_scout.ui.styles import (
    DESIGN_TOKENS,
    badge_html,
    callout_html,
    recommendation_strip_html,
    salary_range_html,
    stepper_html,
    tone_for_confidence,
    tone_for_outlook,
)
from talent_scout.utils.helpers import get_record_field
from talent_scout.utils.redaction import redact_secrets

SENIORITY_OPTIONS: tuple[str, ...] = (
    "Not specified",
    "Junior",
    "Mid-level",
    "Senior",
    "Lead/Staff",
)

WORK_MODE_OPTIONS: tuple[str, ...] = (
    "Not specified",
    "Remote",
    "Hybrid",
    "On-site",
)

TAB_MARKET_BRIEF = "Market Brief"
TAB_EVIDENCE_AUDIT = "Evidence & Audit Trail"
TAB_EXPORT = "Export (JSON & Markdown)"


def _format_optional_timestamp(value: Any) -> str:
    if value is None:
        return "Unavailable"
    if hasattr(value, "isoformat"):
        return str(value.isoformat())
    text = str(value).strip()
    return text or "Unavailable"


def _format_optional_pct(value: float | None) -> str:
    if value is None:
        return "Unavailable"
    return f"{value:.1f}%"


def _format_posting_salary(posting: Any) -> str:
    s_min = get_record_field(posting, "salary_min", None)
    s_max = get_record_field(posting, "salary_max", None)
    is_pred = get_record_field(posting, "salary_is_predicted", None)
    currency = (
        get_record_field(posting, "salary_currency", None)
        or get_record_field(posting, "inferred_currency", None)
        or ""
    )
    period = get_record_field(posting, "salary_period", "unknown") or "unknown"

    if s_min is None and s_max is None:
        return "Not listed"

    if s_min is not None and s_max is not None:
        amount_text = f"{s_min:,.0f}" if s_min == s_max else f"{s_min:,.0f} - {s_max:,.0f}"
    elif s_min is not None:
        amount_text = f"{s_min:,.0f}+"
    else:
        amount_text = f"up to {s_max:,.0f}"

    prefix = f"{currency} " if currency else ""
    if is_pred is True:
        prov = "Predicted"
    elif is_pred is False:
        prov = "Employer-disclosed"
    else:
        prov = "Unknown provenance"
    return f"{prefix}{amount_text} ({period}; {prov})"


def apply_intake_values_to_widget_state(values: Mapping[str, Any]) -> None:
    """Populate intake widget keys cleanly from a preset or prior request."""
    st.session_state["intake_role"] = str(values.get("role") or "")
    st.session_state["intake_location"] = str(values.get("location") or "")

    raw_seniority = str(values.get("seniority") or "Not specified")
    st.session_state["intake_seniority"] = (
        raw_seniority if raw_seniority in SENIORITY_OPTIONS else "Not specified"
    )

    raw_work_mode = str(values.get("work_mode") or "Not specified")
    work_mode_map = {
        "remote": "Remote",
        "hybrid": "Hybrid",
        "on-site": "On-site",
        "Remote": "Remote",
        "Hybrid": "Hybrid",
        "On-site": "On-site",
        "Not specified": "Not specified",
    }
    st.session_state["intake_work_mode"] = work_mode_map.get(raw_work_mode, "Not specified")
    st.session_state["intake_currency"] = str(values.get("currency") or "")
    st.session_state["intake_additional_requirements"] = str(
        values.get("additional_requirements") or ""
    )


def validate_intake_inputs(
    *,
    role: str,
    location: str,
    seniority: str,
    work_mode: str,
    currency: str,
    additional_requirements: str,
) -> tuple[dict[str, object] | None, list[str]]:
    """Validate intake fields via ``HiringRequest`` before invoking the runner."""
    errors: list[str] = []
    if not role.strip():
        errors.append("Role is required. Enter a target job title (e.g., Data Analyst).")
    if not location.strip():
        errors.append("Location is required. Enter a city, state, or market (e.g., Bangalore).")
    if errors:
        return None, errors

    candidate: dict[str, object] = {
        "role": role,
        "location": location,
        "seniority": None if seniority == "Not specified" else seniority,
        "work_mode": None if work_mode == "Not specified" else work_mode,
        "currency": currency.strip() or None,
        "additional_requirements": additional_requirements.strip() or None,
    }
    try:
        validated = HiringRequest.model_validate(candidate)
    except ValidationError as exc:
        formatted = []
        for item in exc.errors():
            loc = ".".join(str(part) for part in item.get("loc", ())) or "request"
            msg = str(item.get("msg", "Invalid input"))
            formatted.append(redact_secrets(f"{loc}: {msg}"))
        return None, formatted

    return {
        "role": validated.role,
        "location": validated.location,
        "seniority": validated.seniority,
        "work_mode": validated.work_mode,
        "currency": validated.currency,
        "additional_requirements": validated.additional_requirements,
    }, []


_SIDEBAR_STATUS_MAP: dict[str, tuple[str, Literal["positive", "warning", "alert", "info", "neutral"]]] = {
    "initialized": ("Ready", "neutral"),
    "running": ("Processing", "info"),
    "awaiting_clarification": ("Waiting for Input", "info"),
    "awaiting_plan_approval": ("Awaiting Plan Review", "info"),
    "completed": ("Completed", "positive"),
    "degraded_completed": ("Completed", "positive"),
    "failed": ("Error", "alert"),
    "cancelled": ("Cancelled", "neutral"),
}


def render_sidebar(
    *,
    run_status: str,
    confirm_reset: bool,
    plan_approval_enabled: bool = True,
    guard_status: Mapping[str, Any] | None = None,
) -> tuple[Literal["none", "reset", "ask_confirm", "cancel_confirm"], bool]:
    """Render the simplified utility sidebar per Task 24 & Task 68."""
    action: Literal["none", "reset", "ask_confirm", "cancel_confirm"] = "none"
    status_label, status_tone = _SIDEBAR_STATUS_MAP.get(run_status, ("Ready", "neutral"))
    mid_interrupt = run_status in ("awaiting_clarification", "awaiting_plan_approval")
    toggle_disabled = run_status in ("running", "awaiting_clarification", "awaiting_plan_approval")

    with st.sidebar:
        st.markdown("### Talent Market Scout")
        st.caption("Market Intelligence")
        st.markdown(badge_html(status_label, status_tone), unsafe_allow_html=True)

        if confirm_reset and mid_interrupt:
            st.warning(
                "An active review step is paused. Confirm to discard the current search."
            )
            col_confirm, col_keep = st.columns(2)
            with col_confirm:
                if st.button("Confirm Reset", key="sidebar_confirm_reset", type="primary", width="stretch"):
                    action = "reset"
            with col_keep:
                if st.button("Keep Search", key="sidebar_keep_search", width="stretch"):
                    action = "cancel_confirm"
        else:
            if st.button("New Search", key="sidebar_new_search", width="stretch"):
                if mid_interrupt:
                    action = "ask_confirm"
                else:
                    action = "reset"

        st.divider()
        review_enabled = st.checkbox(
            "Review search plan before fetching",
            value=plan_approval_enabled,
            key="sidebar_plan_approval_toggle",
            disabled=toggle_disabled,
            help="Pause after search planning so you can inspect, edit, approve, or cancel before calling Adzuna.",
        )

        if guard_status is not None:
            requires_code = bool(guard_status.get("requires_access_code"))
            access_granted = bool(guard_status.get("access_granted"))
            live_enabled = bool(guard_status.get("live_api_enabled", True))
            prod_unprotected = bool(guard_status.get("production_unprotected"))
            max_session = guard_status.get("max_live_runs_per_session")
            max_total = guard_status.get("max_live_runs_total")
            session_runs = int(guard_status.get("session_live_runs") or 0)
            total_runs = int(guard_status.get("process_live_runs") or 0)

            if not live_enabled:
                st.divider()
                st.warning("Live API runs are currently paused (LIVE_API_ENABLED=false).")
            elif prod_unprotected:
                st.divider()
                st.warning("Production safeguard active: set APP_ACCESS_CODE to enable live runs.")
            elif requires_code:
                st.divider()
                st.text_input(
                    "Access Passcode",
                    type="password",
                    key="ui_access_code_input",
                    help="Required before running live searches on public deployments.",
                )
                if access_granted:
                    st.caption("Access verified")
                else:
                    st.caption("Locked — enter passcode to run searches")

            cap_parts: list[str] = []
            if max_session is not None:
                cap_parts.append(f"{session_runs}/{max_session} session (resets on reload)")
            if max_total is not None:
                cap_parts.append(f"{total_runs}/{max_total} process (resets on restart)")
            if cap_parts:
                st.caption("Run caps (ephemeral): " + " | ".join(cap_parts))

        st.divider()
        st.caption("Job data via Adzuna")

    return action, bool(review_enabled)


def render_stage_stepper(run_status: str) -> None:
    """Render the progressive stage stepper including the FR-25 Plan review stage."""
    if run_status == "initialized":
        steps: list[tuple[str, Literal["done", "active", "pending", "alert"]]] = [
            ("Intake", "active"),
            ("Clarify", "pending"),
            ("Plan", "pending"),
            ("Fetch & Analyse", "pending"),
            ("Market Brief", "pending"),
        ]
    elif run_status == "awaiting_clarification":
        steps = [
            ("Intake", "done"),
            ("Clarify", "active"),
            ("Plan", "pending"),
            ("Fetch & Analyse", "pending"),
            ("Market Brief", "pending"),
        ]
    elif run_status == "awaiting_plan_approval":
        steps = [
            ("Intake", "done"),
            ("Clarify", "done"),
            ("Plan", "active"),
            ("Fetch & Analyse", "pending"),
            ("Market Brief", "pending"),
        ]
    elif run_status == "running":
        steps = [
            ("Intake", "done"),
            ("Clarify", "done"),
            ("Plan", "done"),
            ("Fetch & Analyse", "active"),
            ("Market Brief", "pending"),
        ]
    elif run_status in ("completed", "degraded_completed"):
        steps = [
            ("Intake", "done"),
            ("Clarify", "done"),
            ("Plan", "done"),
            ("Fetch & Analyse", "done"),
            ("Market Brief", "active"),
        ]
    elif run_status == "cancelled":
        steps = [
            ("Intake", "done"),
            ("Clarify", "done"),
            ("Plan", "alert"),
            ("Fetch & Analyse", "pending"),
            ("Market Brief", "pending"),
        ]
    elif run_status == "failed":
        steps = [
            ("Intake", "done"),
            ("Clarify", "done"),
            ("Plan", "done"),
            ("Fetch & Analyse", "alert"),
            ("Market Brief", "pending"),
        ]
    else:
        steps = [
            ("Intake", "active"),
            ("Clarify", "pending"),
            ("Plan", "pending"),
            ("Fetch & Analyse", "pending"),
            ("Market Brief", "pending"),
        ]

    st.markdown(stepper_html(steps), unsafe_allow_html=True)


def render_intake_section(
    *,
    is_submitting: bool,
    validation_errors: Sequence[str] = (),
    session_notice: str | None = None,
) -> dict[str, object] | None:
    """Render Landing & Hiring Request Intake (`FR-01`)."""
    st.title("Talent Market Scout")
    st.markdown("Evidence-backed hiring market intelligence.")
    render_stage_stepper("initialized")

    if isinstance(session_notice, str) and session_notice.strip():
        st.markdown(
            callout_html("Session Notice", session_notice.strip(), tone="info"),
            unsafe_allow_html=True,
        )

    for err in validation_errors:
        st.error(err)

    with st.form("intake_form", clear_on_submit=False):
        st.subheader("Hiring Request")
        col_role, col_loc = st.columns(2)
        with col_role:
            role = st.text_input(
                "Role *",
                key="intake_role",
                placeholder="e.g., Data Analyst or Engineer",
            )
        with col_loc:
            location = st.text_input(
                "Location *",
                key="intake_location",
                placeholder="e.g., Bangalore or Austin, TX",
            )

        with st.expander("Optional hiring context", expanded=False):
            opt_col1, opt_col2, opt_col3 = st.columns(3)
            with opt_col1:
                seniority = st.selectbox(
                    "Seniority",
                    options=list(SENIORITY_OPTIONS),
                    key="intake_seniority",
                )
            with opt_col2:
                work_mode = st.selectbox(
                    "Work mode",
                    options=list(WORK_MODE_OPTIONS),
                    key="intake_work_mode",
                )
            with opt_col3:
                currency = st.text_input(
                    "Preferred Currency",
                    key="intake_currency",
                    placeholder="Auto or ISO code (INR, USD, GBP)",
                )

            additional_requirements = st.text_area(
                "Additional requirements",
                key="intake_additional_requirements",
                placeholder="e.g., SQL + BI focus, fintech domain",
                height=80,
            )

        submitted = st.form_submit_button(
            "Run Market Scout",
            type="primary",
            disabled=is_submitting,
        )

    if not submitted:
        return None

    validated_payload, errors = validate_intake_inputs(
        role=role,
        location=location,
        seniority=seniority,
        work_mode=work_mode,
        currency=currency,
        additional_requirements=additional_requirements,
    )
    if errors:
        for err in errors:
            st.error(err)
        return None
    return validated_payload


def render_clarification_section(
    *,
    interrupt_payload: Mapping[str, Any],
    is_submitting: bool,
) -> tuple[dict[str, str] | None, bool]:
    """Render Clarification HITL panel (`FR-02`–`FR-04`) returning ``(answers, revise_clicked)``."""
    st.title("Clarification Required")
    original = interrupt_payload.get("original_request")
    original_map = original if isinstance(original, Mapping) else {}
    orig_role = str(original_map.get("role") or "")
    orig_loc = str(original_map.get("location") or "")

    strip_parts = [f"<strong>Original Request:</strong> {html.escape(orig_role)} in {html.escape(orig_loc)}"]
    for label, key in (
        ("Seniority", "seniority"),
        ("Work mode", "work_mode"),
        ("Currency", "currency"),
    ):
        val = original_map.get(key)
        if val:
            strip_parts.append(f"{label}: {html.escape(str(val))}")

    st.markdown(
        '<div class="tms-context-strip">' + " &middot; ".join(strip_parts) + "</div>",
        unsafe_allow_html=True,
    )

    with st.expander("Original hiring request details", expanded=False):
        st.write(
            {
                "role": orig_role,
                "location": orig_loc,
                "seniority": original_map.get("seniority") or "Not specified",
                "work_mode": original_map.get("work_mode") or "Not specified",
                "currency": original_map.get("currency") or "Auto",
                "additional_requirements": original_map.get("additional_requirements") or "None",
            }
        )

    rationale = str(
        interrupt_payload.get("rationale")
        or "Additional scope details will help narrow job-market retrieval accurately."
    )
    st.markdown(
        callout_html("Why clarification helps", rationale, tone="info"),
        unsafe_allow_html=True,
    )

    raw_questions = interrupt_payload.get("questions") or ()
    questions = [str(q).strip() for q in raw_questions if str(q).strip()]

    with st.form("clarification_form", clear_on_submit=False):
        st.subheader("Targeted Questions")
        collected: dict[str, str] = {}
        for idx, question in enumerate(questions, start=1):
            answer = st.text_input(
                f"{idx}. {question}",
                key=f"clarify_q_{idx}",
                placeholder="Enter your clarification (or leave blank / 'no preference')",
            )
            collected[question] = answer

        submitted = st.form_submit_button(
            "Continue with Answers",
            type="primary",
            disabled=is_submitting,
        )

    revise_clicked = st.button(
        "Revise Request (Start New Search)",
        key="clarify_revise_request",
        disabled=is_submitting,
    )

    return (collected if submitted else None), revise_clicked


_WORK_MODE_UI_TO_CANONICAL: dict[str, WorkMode | None] = {
    "Not specified": None,
    "Remote": "remote",
    "Hybrid": "hybrid",
    "On-site": "on-site",
}
_WORK_MODE_CANONICAL_TO_UI: dict[str | None, str] = {
    None: "Not specified",
    "remote": "Remote",
    "hybrid": "Hybrid",
    "on-site": "On-site",
}


def apply_plan_values_to_widget_state(plan: Mapping[str, Any]) -> None:
    """Initialize plan-review widget keys cleanly from an active ``SearchPlan`` dict."""
    st.session_state["plan_primary_query"] = str(plan.get("primary_query") or "")
    variants = plan.get("title_variants") or ()
    st.session_state["plan_title_variants"] = ", ".join(
        str(item).strip() for item in variants if str(item).strip()
    )
    st.session_state["plan_location_filter"] = str(plan.get("location_filter") or "")
    raw_days = plan.get("max_days_old")
    st.session_state["plan_max_days_old"] = int(raw_days) if isinstance(raw_days, int) and raw_days >= 1 else 0
    raw_target = plan.get("target_posting_count")
    st.session_state["plan_target_count"] = (
        int(raw_target)
        if isinstance(raw_target, int) and 1 <= raw_target <= D04_MAX_RESULTS_PER_PAGE
        else D04_MAX_RESULTS_PER_PAGE
    )
    st.session_state["plan_seniority_filter"] = str(plan.get("seniority_filter") or "")
    wm = plan.get("work_mode_filter")
    st.session_state["plan_work_mode_filter"] = _WORK_MODE_CANONICAL_TO_UI.get(
        str(wm) if wm else None,
        "Not specified",
    )


def render_plan_approval_section(
    *,
    interrupt_payload: Mapping[str, Any],
    is_submitting: bool,
) -> dict[str, object] | None:
    """Render FR-25 Search Plan Review & Human Approval panel (`UI_DESIGN.md` §5.4)."""
    st.title("Search Plan Review")

    banner_msg = str(
        interrupt_payload.get("message")
        or "Review planned Adzuna search before fetching live postings. No Adzuna API requests have been made yet."
    )
    st.markdown(
        callout_html("Pre-Fetch Review", banner_msg, tone="info"),
        unsafe_allow_html=True,
    )

    why_text = str(interrupt_payload.get("why_parameters") or "").strip()
    if why_text:
        st.markdown(
            f'<div class="tms-context-strip"><strong>Why these parameters:</strong> {html.escape(why_text)}</div>',
            unsafe_allow_html=True,
        )

    raw_plan = interrupt_payload.get("search_plan")
    plan_map = raw_plan if isinstance(raw_plan, Mapping) else {}
    original_plan = SearchPlan.model_validate(dict(plan_map))

    raw_constraints = interrupt_payload.get("constraints")
    constraints_map = raw_constraints if isinstance(raw_constraints, Mapping) else {}
    constraints = EssentialConstraints(
        lock_location=bool(constraints_map.get("lock_location", False)),
        lock_exact_tech_or_role=bool(constraints_map.get("lock_exact_tech_or_role", False)),
        lock_work_mode=bool(constraints_map.get("lock_work_mode", False)),
        required_keywords=tuple(str(k) for k in (constraints_map.get("required_keywords") or ())),
        required_work_mode=constraints_map.get("required_work_mode"),  # type: ignore[arg-type]
    )

    locked_notes: list[str] = []
    if constraints.lock_location:
        locked_notes.append(f"location locked to '{original_plan.location_filter}'")
    if constraints.lock_exact_tech_or_role and constraints.required_keywords:
        locked_notes.append(
            "required keyword(s): " + ", ".join(constraints.required_keywords)
        )
    if constraints.lock_work_mode and constraints.required_work_mode:
        locked_notes.append(f"work mode locked to '{constraints.required_work_mode}'")
    if locked_notes:
        st.caption("Preserved essential constraints: " + "; ".join(locked_notes) + ".")

    with st.form("plan_approval_form", clear_on_submit=False):
        st.subheader("Planned Retrieval Parameters")
        row1_col1, row1_col2 = st.columns([2, 1])
        with row1_col1:
            primary_query = st.text_input(
                "Primary Query *",
                key="plan_primary_query",
            )
        with row1_col2:
            st.text_input(
                "Country Endpoint (Read-only)",
                value=original_plan.country_code.upper(),
                disabled=True,
                key="plan_country_code_readonly",
            )

        title_variants_raw = st.text_input(
            "Title Variants (comma-separated)",
            key="plan_title_variants",
            help="Optional alternative title phrasing retained for relevance matching.",
        )

        location_filter = st.text_input(
            "Location Filter *",
            key="plan_location_filter",
            disabled=constraints.lock_location,
        )

        row2_col1, row2_col2 = st.columns(2)
        with row2_col1:
            max_days_raw = st.number_input(
                "Recency Window (days, 0 = unrestricted)",
                min_value=0,
                max_value=365,
                step=1,
                key="plan_max_days_old",
            )
        with row2_col2:
            target_count_raw = st.number_input(
                "Target Posting Count (1–50)",
                min_value=1,
                max_value=D04_MAX_RESULTS_PER_PAGE,
                step=1,
                key="plan_target_count",
            )

        row3_col1, row3_col2 = st.columns(2)
        with row3_col1:
            seniority_filter = st.text_input(
                "Seniority Filter",
                key="plan_seniority_filter",
                placeholder="Optional (e.g., Mid-level, Senior)",
            )
        with row3_col2:
            work_mode_label = st.selectbox(
                "Work Mode Filter",
                options=list(WORK_MODE_OPTIONS),
                key="plan_work_mode_filter",
                disabled=constraints.lock_work_mode,
            )

        btn_col1, btn_col2 = st.columns(2)
        with btn_col1:
            approve_clicked = st.form_submit_button(
                "Approve & Fetch Postings",
                type="primary",
                disabled=is_submitting,
            )
        with btn_col2:
            cancel_clicked = st.form_submit_button(
                "Cancel Search (Spend 0 Adzuna Calls)",
                type="secondary",
                disabled=is_submitting,
            )

    if cancel_clicked:
        return {"approved": False}
    if not approve_clicked:
        return None

    parsed_variants = [
        item.strip()
        for chunk in title_variants_raw.splitlines()
        for item in chunk.split(",")
        if item.strip()
    ]
    effective_location_filter = (
        original_plan.location_filter if constraints.lock_location else location_filter
    )
    effective_work_mode = (
        constraints.required_work_mode
        if constraints.lock_work_mode
        else _WORK_MODE_UI_TO_CANONICAL.get(work_mode_label)
    )
    target_count = int(target_count_raw)
    edited_candidate: dict[str, object] = {
        "primary_query": primary_query,
        "title_variants": parsed_variants,
        "country_code": original_plan.country_code,
        "location_filter": effective_location_filter,
        "max_days_old": int(max_days_raw) if int(max_days_raw) > 0 else None,
        "target_posting_count": target_count,
        "results_per_page": target_count,
        "work_mode_filter": effective_work_mode,
        "seniority_filter": seniority_filter.strip() or None,
        "broadening_attempt": original_plan.broadening_attempt,
        "broadening_strategy": original_plan.broadening_strategy,
    }

    try:
        normalized = normalize_plan_approval_resume_payload(
            {"approved": True, "edited_plan": edited_candidate},
            original_plan,
            expected_retry_count=original_plan.broadening_attempt,
            constraints=constraints,
        )
    except (ValidationError, ValueError, TypeError) as exc:
        st.error(redact_secrets(str(exc)))
        return None

    return {
        "approved": True,
        "edited_plan": normalized.updated_plan.model_dump(),
    }


def _render_top_banners(
    brief: TalentMarketBrief,
    state: Mapping[str, Any],
) -> None:
    """Render degraded-mode, LOW-confidence, and search-expansion banners."""
    analysed = brief.demand_and_volume.analysed_postings_count
    retry_count = int(state.get("retry_count") or 0)

    if brief.analysis_mode == "degraded_sparse":
        st.markdown(
            callout_html(
                "Sparse Market Sample (Directional Only)",
                (
                    f"Analysed {analysed} unique relevant posting(s) after up to "
                    f"{MAX_BROADENING_RETRIES} broadening attempts (below sufficiency target "
                    f"of {SUFFICIENCY_MIN_POSTINGS}). All insights are locked at LOW confidence "
                    "and should be treated as directional only."
                ),
                tone="warning",
            ),
            unsafe_allow_html=True,
        )
    elif brief.analysis_mode == "degraded_zero":
        st.markdown(
            callout_html(
                "Zero Relevant Postings Retrieved",
                (
                    f"0 unique relevant postings remained after up to {MAX_BROADENING_RETRIES} "
                    "broadening attempts. Confidence is LOW and no salary or skill metrics are "
                    "fabricated. Try checking role spelling, targeting an adjacent metro area, "
                    "or relaxing optional filters."
                ),
                tone="warning",
            ),
            unsafe_allow_html=True,
        )
    elif brief.overall_confidence == "LOW":
        st.markdown(
            callout_html(
                "Low Overall Evidence Confidence",
                (
                    "Underlying evidence quality or coverage caps overall confidence at LOW. "
                    "Treat benchmarks and skill rankings as directional only."
                ),
                tone="warning",
            ),
            unsafe_allow_html=True,
        )

    expansions = brief.run_notes.search_expansions
    if retry_count > 0 or len(expansions) > 1:
        attempt_chain = " -> ".join(
            f"Attempt {exp.attempt} ({exp.strategy or 'initial'}: {exp.results_returned})"
            for exp in expansions
        )
        cap_note = (
            f" Maximum {MAX_BROADENING_RETRIES} broadening retries reached."
            if retry_count >= MAX_BROADENING_RETRIES
            else ""
        )
        st.markdown(
            callout_html(
                "Search Sufficiency & Broadening Applied",
                (
                    f"Sufficiency target is {SUFFICIENCY_MIN_POSTINGS} unique relevant postings. "
                    f"Executed: {attempt_chain}.{cap_note} See Evidence & Audit Trail for full details."
                ),
                tone="info",
            ),
            unsafe_allow_html=True,
        )


def _render_brief_tab(
    brief: TalentMarketBrief,
    state: Mapping[str, Any],
) -> None:
    """Render Tab 1: Market Brief (`A`–`G` + inline `H` summary)."""
    st.title(f"Talent Market Brief: {brief.role} — {brief.location}")
    header_badges = " ".join(
        [
            badge_html(f"OVERALL CONFIDENCE: {brief.overall_confidence}", tone_for_confidence(brief.overall_confidence)),
            badge_html(
                f"ANALYSIS MODE: {brief.analysis_mode}",
                "positive" if brief.analysis_mode == "normal" else "warning",
            ),
            badge_html(f"OUTLOOK: {brief.hiring_outlook}", tone_for_outlook(brief.hiring_outlook)),
        ]
    )
    st.markdown(header_badges, unsafe_allow_html=True)
    st.caption(f"Generated At (UTC): {brief.generated_at.isoformat()}")

    _render_top_banners(brief, state)

    # Section A: Executive Summary
    st.header("A. Summary")
    st.caption("Synthesized market overview grounded in Sections B–D.")
    st.write(brief.summary)

    # Section G: Hiring Outlook & Confidence Snapshot (2:1 split)
    st.header("G. Hiring Outlook & Confidence Snapshot")
    col_outlook, col_conf = st.columns([2, 1])
    with col_outlook:
        st.markdown(
            badge_html(f"OUTLOOK: {brief.hiring_outlook}", tone_for_outlook(brief.hiring_outlook)),
            unsafe_allow_html=True,
        )
        st.write(brief.hiring_outlook_justification)

    conf_factors_raw = state.get("confidence_factors")
    conf_factors = conf_factors_raw if isinstance(conf_factors_raw, Mapping) else {}
    trunc_pct = float(
        conf_factors.get(
            "description_truncated_pct",
            state.get("truncated_description_pct") or 0.0,
        )
    )
    evidence_qty = int(
        conf_factors.get("evidence_quantity", brief.demand_and_volume.analysed_postings_count)
    )
    salary_disc_pct = float(
        conf_factors.get("salary_disclosure_pct", brief.compensation.disclosure_pct)
    )
    consistency_note = str(conf_factors.get("consistency_note") or "").strip()

    with col_conf:
        st.markdown(
            badge_html(
                f"CONFIDENCE: {brief.overall_confidence}",
                tone_for_confidence(brief.overall_confidence),
            ),
            unsafe_allow_html=True,
        )
        st.metric("Evidence Quantity", f"{evidence_qty} postings")
        st.metric("Disclosed Salary Share", f"{salary_disc_pct:.1f}%")
        st.metric("Truncated Descriptions", f"{trunc_pct:.1f}%")
        with st.expander("Confidence factors & truncation rules", expanded=False):
            if consistency_note:
                st.write(consistency_note)
            st.caption(
                "Truncation confidence caps: >= 90.0% caps skill confidence at LOW; "
                "70.0%–89.9% caps skill confidence at MEDIUM; < 70.0% applies no truncation cap."
            )

    # Section B: Demand & Volume
    st.header("B. Demand & Volume")
    demand = brief.demand_and_volume
    d_cols = st.columns(4)
    with d_cols[0]:
        st.metric("Analysed Postings", str(demand.analysed_postings_count))
    with d_cols[1]:
        st.metric(
            "Adzuna Index Total",
            str(demand.api_total_count) if demand.api_total_count is not None else "Unavailable",
        )
    with d_cols[2]:
        st.metric("Missing Company Names", str(demand.missing_company_count))
    with d_cols[3]:
        st.metric("Recent Share", _format_optional_pct(demand.recent_postings_share_pct))

    st.caption(
        f"Oldest posting: {_format_optional_timestamp(demand.oldest_posting_at)} | "
        f"Newest posting: {_format_optional_timestamp(demand.newest_posting_at)} | "
        "Note: Adzuna Index Total is broad market context and never represents deduplicated analysed volume."
    )

    if demand.top_employers:
        emp_df = pd.DataFrame(
            [
                {
                    "Employer": emp.employer,
                    "Posting Count": emp.posting_count,
                    "Share %": round(emp.share_pct, 2),
                }
                for emp in demand.top_employers
            ]
        )
        st.dataframe(emp_df, width="stretch", hide_index=True)
    else:
        st.info("No identifiable top employers recorded for this sample.")

    # Section C: Compensation
    st.header("C. Compensation")
    comp = brief.compensation
    st.caption(
        f"Reporting Currency: {comp.reporting_currency or 'Unavailable'} | "
        f"Normalized Period: {comp.salary_period}"
    )

    if (
        comp.median_salary is not None
        and comp.p25_salary is not None
        and comp.p75_salary is not None
    ):
        curr_label = comp.reporting_currency or ""
        c_cols = st.columns(3)
        with c_cols[0]:
            st.metric("25th Percentile (P25)", f"{curr_label} {comp.p25_salary:,.0f}".strip())
        with c_cols[1]:
            st.metric("Median (P50)", f"{curr_label} {comp.median_salary:,.0f}".strip())
        with c_cols[2]:
            st.metric("75th Percentile (P75)", f"{curr_label} {comp.p75_salary:,.0f}".strip())
        st.markdown(
            salary_range_html(
                p25=comp.p25_salary,
                median=comp.median_salary,
                p75=comp.p75_salary,
                currency=comp.reporting_currency,
                period=comp.salary_period,
            ),
            unsafe_allow_html=True,
        )
    else:
        st.markdown(
            callout_html(
                "Verified Compensation Unavailable",
                "Insufficient verified employer-disclosed salary data. Predicted estimates are never substituted for disclosed pay.",
                tone="warning",
            ),
            unsafe_allow_html=True,
        )

    if comp.total_postings_analysed > 0:
        no_salary_count = max(0, comp.total_postings_analysed - comp.salary_available_count)
        no_salary_pct = (no_salary_count / comp.total_postings_analysed) * 100.0
        unknown_cls_pct = (comp.unknown_classification_salary_count / comp.total_postings_analysed) * 100.0
        prov_rows = [
            {
                "Provenance": "Employer-Disclosed",
                "Postings": comp.disclosed_salary_count,
                "Share %": round(comp.disclosure_pct, 1),
            },
            {
                "Provenance": "Adzuna Predicted",
                "Postings": comp.predicted_salary_count,
                "Share %": round(comp.predicted_share_pct, 1),
            },
            {
                "Provenance": "Unknown Classification",
                "Postings": comp.unknown_classification_salary_count,
                "Share %": round(unknown_cls_pct, 1),
            },
            {
                "Provenance": "No Salary Listed",
                "Postings": no_salary_count,
                "Share %": round(no_salary_pct, 1),
            },
        ]
        prov_df = pd.DataFrame(prov_rows)
        prov_chart = (
            alt.Chart(prov_df)
            .mark_bar()
            .encode(
                x=alt.X("Postings:Q", title="Analysed Postings"),
                y=alt.Y("Provenance:N", sort=None, title=None),
                color=alt.Color(
                    "Provenance:N",
                    scale=alt.Scale(
                        domain=[
                            "Employer-Disclosed",
                            "Adzuna Predicted",
                            "Unknown Classification",
                            "No Salary Listed",
                        ],
                        range=["#166534", "#D97706", "#6B7280", "#CBD5E1"],
                    ),
                    legend=None,
                ),
                tooltip=["Provenance", "Postings", "Share %"],
            )
            .properties(height=130)
        )
        st.altair_chart(prov_chart, width="stretch")
        st.dataframe(prov_df, width="stretch", hide_index=True)
        st.caption(f"Unknown Pay Period Excluded: {comp.unknown_period_excluded_count}")

    st.caption(f"Salary basis & exclusions: {comp.salary_basis_note}")

    # Section D: Skill Demand
    st.header("D. Skill Demand")
    st.caption(
        "Frequency counted at most once per unique analysed posting (FR-15). "
        "High frequency indicates common employer demand—not proven candidate scarcity."
    )

    if trunc_pct >= 70.0:
        cap_target = "LOW" if trunc_pct >= 90.0 else "MEDIUM"
        st.markdown(
            callout_html(
                "Description Truncation Warning",
                (
                    f"{trunc_pct:.1f}% of analysed posting descriptions were truncated snippets. "
                    f"Skill confidence is capped at {cap_target} (70.0%–89.9% -> max MEDIUM; >= 90.0% -> LOW)."
                ),
                tone="warning",
            ),
            unsafe_allow_html=True,
        )

    if brief.analysis_mode == "degraded_zero":
        st.info("0 relevant postings analysed — skill extraction skipped.")
    elif not brief.skills:
        st.info("No normalized technical skills recorded for this sample.")
    else:
        top_skills = brief.skills[:15]
        analysed_max = max(1, brief.demand_and_volume.analysed_postings_count)
        chart_df = pd.DataFrame(
            [
                {
                    "Skill": s.skill_name,
                    "Postings": s.posting_count,
                    "Share %": round(s.posting_share_pct, 1),
                    "Merged Variants": ", ".join(s.merged_variants) if s.merged_variants else s.skill_name,
                }
                for s in top_skills
            ]
        )
        skill_chart = (
            alt.Chart(chart_df)
            .mark_bar(color=DESIGN_TOKENS["accent_primary"])
            .encode(
                x=alt.X(
                    "Postings:Q",
                    title=f"Unique Postings (of {analysed_max} analysed)",
                    scale=alt.Scale(domain=[0, analysed_max]),
                ),
                y=alt.Y("Skill:N", sort="-x", title=None),
                tooltip=["Skill", "Postings", "Share %", "Merged Variants"],
            )
            .properties(height=max(160, 26 * len(top_skills)))
        )
        st.altair_chart(skill_chart, width="stretch")
        st.dataframe(chart_df, width="stretch", hide_index=True)

        if len(brief.skills) > 15:
            with st.expander(f"Show all {len(brief.skills)} extracted technical skills", expanded=False):
                all_df = pd.DataFrame(
                    [
                        {
                            "Skill": s.skill_name,
                            "Postings": s.posting_count,
                            "Share %": round(s.posting_share_pct, 1),
                            "Merged Variants": ", ".join(s.merged_variants) if s.merged_variants else s.skill_name,
                        }
                        for s in brief.skills
                    ]
                )
                st.dataframe(all_df, width="stretch", hide_index=True)

    if brief.soft_skills:
        with st.expander(
            f"Non-Technical / Soft Skills ({len(brief.soft_skills)}, Reported Separately — Decision D-03)",
            expanded=False,
        ):
            soft_df = pd.DataFrame(
                [
                    {
                        "Soft Skill": s.skill_name,
                        "Postings": s.posting_count,
                        "Share %": round(s.posting_share_pct, 1),
                        "Merged Variants": ", ".join(s.merged_variants) if s.merged_variants else s.skill_name,
                    }
                    for s in brief.soft_skills
                ]
            )
            st.dataframe(soft_df, width="stretch", hide_index=True)

    # Section E: Key Insights
    st.header("E. Key Insights")
    analysed_total = brief.demand_and_volume.analysed_postings_count
    for idx, insight in enumerate(brief.insights, start=1):
        st.markdown(
            badge_html(f"CONFIDENCE: {insight.confidence}", tone_for_confidence(insight.confidence))
            + badge_html(
                f"SUPPORTING POSTINGS: {insight.supporting_postings_count} OF {analysed_total} ANALYSED",
                "neutral",
            ),
            unsafe_allow_html=True,
        )
        st.markdown(f"**{idx}.** {insight.finding}")
        ref_count = len(insight.evidence_references)
        with st.expander(f"View {ref_count} supporting posting reference(s)", expanded=False):
            if not insight.evidence_references:
                st.caption("No posting evidence references available (0 supporting postings).")
            else:
                for ref in insight.evidence_references:
                    company_text = f" — {ref.company}" if ref.company else ""
                    if ref.redirect_url:
                        st.markdown(
                            f"- `{ref.posting_id}`: **{ref.title}**{company_text} "
                            f"([View Posting]({ref.redirect_url}))"
                        )
                    else:
                        st.markdown(f"- `{ref.posting_id}`: **{ref.title}**{company_text}")

    # Section F: Recommendations
    st.header("F. Recommendations")
    recs = brief.recommendations
    st.markdown(
        recommendation_strip_html("Suggested Job Title", recs.suggested_job_title),
        unsafe_allow_html=True,
    )
    band_text = recs.recommended_salary_band or INSUFFICIENT_DISCLOSED_SALARY_TEXT
    st.markdown(
        recommendation_strip_html("Recommended Salary Band", band_text),
        unsafe_allow_html=True,
    )
    priority_skills = (
        ", ".join(recs.skills_to_emphasize)
        if recs.skills_to_emphasize
        else "None available (no verified technical skills prioritized)"
    )
    st.markdown(
        recommendation_strip_html("Priority Skills to Emphasize", priority_skills),
        unsafe_allow_html=True,
    )

    # Inline Section H Summary Strip
    st.divider()
    st.caption(
        f"Run Notes Summary: {brief.run_notes.postings_analysed_summary} | "
        f"Switch to the '{TAB_EVIDENCE_AUDIT}' tab for full filtering funnel, search expansions, "
        "data limitations, and traceable postings."
    )


def _render_evidence_audit_tab(
    brief: TalentMarketBrief,
    state: Mapping[str, Any],
) -> None:
    """Render Tab 2: Evidence & Audit Trail (Section H + filtered_postings table)."""
    st.header("H. Run Notes & Filtering Funnel")
    demand = brief.demand_and_volume
    notes = brief.run_notes

    f_cols = st.columns(5)
    with f_cols[0]:
        st.metric(
            "Adzuna Index Total",
            str(demand.api_total_count) if demand.api_total_count is not None else "Unavailable",
        )
    with f_cols[1]:
        st.metric("Raw Fetched", str(demand.raw_retrieved_count))
    with f_cols[2]:
        st.metric("- Duplicates", str(demand.duplicates_removed_count))
    with f_cols[3]:
        st.metric("- Irrelevant", str(demand.irrelevant_removed_count))
    with f_cols[4]:
        st.metric("= Analysed", str(demand.analysed_postings_count))

    st.caption(
        "Adzuna Index Total is an uncleaned platform estimate and must never be treated as analysed posting volume."
    )
    st.write(f"**Summary:** {notes.postings_analysed_summary}")

    st.subheader("1. Clarification Questions & User Answers")
    if notes.questions_asked:
        for idx, question in enumerate(notes.questions_asked, start=1):
            answer = notes.user_answers.get(question, "")
            answer_display = answer if answer.strip() else "(blank / no preference)"
            st.markdown(f"- **Q{idx}:** {question}\n  - **Answer:** {answer_display}")
    else:
        st.write("None — request sufficiently clear.")

    st.subheader("2. Search Queries & Broadening Expansions")
    if notes.search_expansions:
        exp_df = pd.DataFrame(
            [
                {
                    "Attempt": exp.attempt,
                    "Query": exp.query,
                    "Location Filter": exp.location_filter,
                    "Strategy": exp.strategy or "initial",
                    "Reason": exp.reason or "initial_search",
                    "Results Returned": exp.results_returned,
                }
                for exp in notes.search_expansions
            ]
        )
        st.dataframe(exp_df, width="stretch", hide_index=True)
    else:
        st.write("No search expansion records logged.")

    st.subheader("3. Normalization & Scope Assumptions")
    if notes.assumptions:
        for item in notes.assumptions:
            st.markdown(f"- {item}")
    else:
        st.write("None.")

    st.subheader("4. Data Limitations & Warnings")
    merged_limitations: list[str] = []
    seen_limits: set[str] = set()
    for item in [*notes.data_limitations, *(state.get("warnings") or ())]:
        text = str(item).strip()
        if text and text.lower() not in seen_limits:
            seen_limits.add(text.lower())
            merged_limitations.append(text)
    if merged_limitations:
        for item in merged_limitations:
            st.markdown(f"- {item}")
    else:
        st.write("None.")

    st.subheader("5. Data Source Attribution")
    st.write(notes.data_source_attribution)
    if "api_requests_made" in state:
        st.caption(f"Adzuna API requests executed this run: {int(state['api_requests_made'])}")

    st.header("Traceable Posting Evidence")
    filtered_postings = state.get("filtered_postings") or ()
    if not filtered_postings:
        st.info("No analysed postings available in this sample.")
        return

    posting_rows = [
        {
            "ID": str(get_record_field(p, "posting_id", "") or ""),
            "Title": str(get_record_field(p, "title", "") or ""),
            "Company": str(get_record_field(p, "company", None) or "Unavailable"),
            "Location": str(get_record_field(p, "location_display", None) or "Unavailable"),
            "Salary Provenance": _format_posting_salary(p),
            "Link": get_record_field(p, "redirect_url", None) or "",
        }
        for p in filtered_postings
    ]
    postings_df = pd.DataFrame(posting_rows)
    st.dataframe(
        postings_df,
        width="stretch",
        hide_index=True,
        column_config={
            "Link": st.column_config.LinkColumn("Link", display_text="Open Posting"),
        },
    )


def _render_export_tab(
    *,
    brief: TalentMarketBrief,
    brief_markdown: str,
    brief_json: str,
) -> None:
    """Render Tab 3: Export (JSON & Markdown) using cached rendered outputs."""
    st.header("Export Market Brief")
    slug = build_brief_slug(brief.role, brief.location)

    dl_col1, dl_col2 = st.columns(2)
    with dl_col1:
        st.download_button(
            label="Download Markdown (.md)",
            data=brief_markdown,
            file_name=f"{slug}.md",
            mime="text/markdown",
            key="download_brief_md",
            width="stretch",
        )
    with dl_col2:
        st.download_button(
            label="Download JSON (.json)",
            data=brief_json,
            file_name=f"{slug}.json",
            mime="application/json",
            key="download_brief_json",
            width="stretch",
        )

    st.subheader("Markdown Preview")
    with st.expander("Formatted Markdown document", expanded=True):
        st.markdown(brief_markdown)

    st.subheader("Structured JSON Preview")
    with st.expander("Strict Pydantic JSON output", expanded=False):
        try:
            st.json(json.loads(brief_json))
        except (TypeError, ValueError):
            st.code(brief_json, language="json")


def render_market_brief_tabs(
    *,
    brief: TalentMarketBrief,
    brief_json: str,
    brief_markdown: str,
    state: Mapping[str, Any],
) -> None:
    """Render the three Task 24 tabs for a completed or degraded Market Brief."""
    tab_brief, tab_audit, tab_export = st.tabs(
        [TAB_MARKET_BRIEF, TAB_EVIDENCE_AUDIT, TAB_EXPORT]
    )
    with tab_brief:
        _render_brief_tab(brief, state)
    with tab_audit:
        _render_evidence_audit_tab(brief, state)
    with tab_export:
        _render_export_tab(
            brief=brief,
            brief_markdown=brief_markdown,
            brief_json=brief_json,
        )


def render_error_state(
    *,
    error_messages: Sequence[str],
    thread_id: str,
    title: str = "Workflow Error",
) -> bool:
    """Render a calm, secret-redacted fatal error panel and return True if reset clicked."""
    st.title(title)
    combined = " ".join(redact_secrets(msg) for msg in error_messages if str(msg).strip())
    if not combined:
        combined = "An unexpected error prevented completing the market brief."

    st.markdown(
        callout_html(
            "Execution Stopped Safely",
            f"{combined} (Thread reference: {thread_id[:8]})",
            tone="alert",
        ),
        unsafe_allow_html=True,
    )
    st.error(combined)
    return st.button("Start New Search", key="error_reset_btn", type="primary")


def render_cancelled_state(*, thread_id: str) -> bool:
    """Render neutral cancelled confirmation panel and return True if reset clicked."""
    st.title("Search Cancelled")
    st.markdown(
        callout_html(
            "Search Stopped",
            f"Search cancelled before retrieval. 0 Adzuna API calls used. (Thread reference: {thread_id[:8]})",
            tone="info",
        ),
        unsafe_allow_html=True,
    )
    return st.button("New Search / Revise Inputs", key="cancelled_reset_btn", type="primary")
