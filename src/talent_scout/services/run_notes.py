"""Transparent execution Run Notes builder for Section H (Task 54, FR-22).

Captures verbatim clarification questions and user-supplied answers (preserving D-07
single-round cap traceability), deterministic retrieval/filtering funnel counts,
joined ``search_queries_executed`` + ``broadening_history`` entries, source-tagged
assumptions distinct from user answers, and compensation/truncation/degraded caveats.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from talent_scout.schemas.analytics import CompensationStats, DemandStats
from talent_scout.schemas.brief import (
    DEFAULT_ADZUNA_ATTRIBUTION,
    RunNotes,
    SearchExpansion,
)
from talent_scout.schemas.state import (
    AgentState,
    AnalysisMode,
    BroadeningHistoryEntry,
    SearchQueryLogEntry,
)
from talent_scout.utils.redaction import redact_secrets


def _append_unique_redacted(target: list[str], seen: set[str], raw_text: object) -> None:
    if not isinstance(raw_text, str):
        return
    cleaned = redact_secrets(raw_text.strip())
    if not cleaned:
        return
    key = cleaned.lower()
    if key not in seen:
        seen.add(key)
        target.append(cleaned)


def _build_search_expansions(
    queries_executed: Sequence[SearchQueryLogEntry],
    broadening_history: Sequence[BroadeningHistoryEntry],
) -> list[SearchExpansion]:
    by_attempt_broadening: dict[int, BroadeningHistoryEntry] = {}
    for entry in broadening_history:
        if not isinstance(entry, Mapping):
            continue
        raw_attempt = entry.get("attempt")
        if isinstance(raw_attempt, int) and not isinstance(raw_attempt, bool) and 0 <= raw_attempt <= 2:
            by_attempt_broadening[raw_attempt] = entry

    expansions: list[SearchExpansion] = []
    seen_attempts: set[tuple[int, str, str]] = set()

    for q_entry in queries_executed:
        if not isinstance(q_entry, Mapping):
            continue
        raw_attempt = q_entry.get("retry_count", 0)
        attempt = (
            raw_attempt
            if isinstance(raw_attempt, int) and not isinstance(raw_attempt, bool) and 0 <= raw_attempt <= 2
            else 0
        )
        query = str(q_entry.get("query") or "").strip() or "(unspecified query)"
        loc = str(q_entry.get("location_filter") or "").strip() or "(unspecified location)"
        raw_returned = q_entry.get("results_returned", 0)
        results_returned = (
            raw_returned
            if isinstance(raw_returned, int) and not isinstance(raw_returned, bool) and raw_returned >= 0
            else 0
        )
        broad = by_attempt_broadening.get(attempt)
        strategy = str(broad.get("strategy")).strip() if broad and broad.get("strategy") else None
        reason = str(broad.get("reason")).strip() if broad and broad.get("reason") else None

        sig = (attempt, query.lower(), loc.lower())
        if sig in seen_attempts:
            continue
        seen_attempts.add(sig)
        expansions.append(
            SearchExpansion(
                attempt=attempt,
                query=redact_secrets(query),
                location_filter=redact_secrets(loc),
                strategy=redact_secrets(strategy) if strategy else None,
                reason=redact_secrets(reason) if reason else None,
                results_returned=results_returned,
            )
        )

    # Preserve any recorded broadening step whose subsequent query did not complete.
    recorded_attempts = {exp.attempt for exp in expansions}
    for attempt in sorted(by_attempt_broadening):
        if attempt in recorded_attempts:
            continue
        broad = by_attempt_broadening[attempt]
        expansions.append(
            SearchExpansion(
                attempt=attempt,
                query=redact_secrets(str(broad.get("new_query") or broad.get("previous_query") or "(unspecified query)")),
                location_filter=redact_secrets(
                    str(broad.get("new_location") or broad.get("previous_location") or "(unspecified location)")
                ),
                strategy=redact_secrets(str(broad.get("strategy"))) if broad.get("strategy") else None,
                reason=redact_secrets(str(broad.get("reason"))) if broad.get("reason") else None,
                results_returned=0,
            )
        )

    expansions.sort(key=lambda item: item.attempt)
    return expansions


def build_run_notes(
    state: AgentState,
    *,
    demand: DemandStats,
    compensation: CompensationStats,
    truncated_description_pct: float = 0.0,
    analysis_mode: AnalysisMode = "normal",
    data_source_attribution: str = DEFAULT_ADZUNA_ATTRIBUTION,
) -> RunNotes:
    """Build Section H ``RunNotes`` strictly from state provenance and verified analytics."""
    questions = [
        redact_secrets(q.strip())
        for q in (state.get("clarification_questions") or ())
        if isinstance(q, str) and q.strip()
    ]

    raw_answers = state.get("clarification_answers") or {}
    user_answers: dict[str, str] = {}
    if isinstance(raw_answers, Mapping):
        for k, v in raw_answers.items():
            key = redact_secrets(str(k).strip())
            val = redact_secrets(str(v).strip())
            if key:
                user_answers[key] = val

    api_total_label = (
        str(demand.api_total_count) if demand.api_total_count is not None else "unavailable"
    )
    postings_summary = (
        f"API total count: {api_total_label}; fetched: {demand.raw_retrieved_count}; "
        f"duplicates removed: {demand.duplicates_removed_count}; "
        f"irrelevant removed: {demand.irrelevant_removed_count}; "
        f"analysed: {demand.analysed_postings_count}."
    )

    search_expansions = _build_search_expansions(
        list(state.get("search_queries_executed") or ()),
        list(state.get("broadening_history") or ()),
    )

    assumptions: list[str] = []
    seen_assumptions: set[str] = set()

    round_count = state.get("clarification_round_count", 0)
    if questions or user_answers or round_count > 0:
        _append_unique_redacted(
            assumptions,
            seen_assumptions,
            f"[clarification_d07] Completed {round_count} clarification round(s) "
            "(D-07 single-round cap enforced; original questions and user answers preserved separately).",
        )

    for raw_assumption in state.get("clarification_assumptions") or ():
        if isinstance(raw_assumption, str) and raw_assumption.strip():
            text = raw_assumption.strip()
            if not text.startswith("["):
                text = f"[system_assumption] {text}"
            _append_unique_redacted(assumptions, seen_assumptions, text)

    applied_prefs = state.get("applied_preferences") or {}
    if isinstance(applied_prefs, Mapping) and applied_prefs:
        pref_summary = ", ".join(f"{k}={v}" for k, v in sorted(applied_prefs.items()))
        _append_unique_redacted(
            assumptions,
            seen_assumptions,
            f"[user_preference] Applied stored preferences: {pref_summary}.",
        )

    for raw_event in state.get("run_notes") or ():
        if not isinstance(raw_event, Mapping):
            continue
        if raw_event.get("stage") == "preference_loader":
            msg = raw_event.get("message")
            if isinstance(msg, str) and msg.strip().startswith("[user_preference]"):
                _append_unique_redacted(assumptions, seen_assumptions, msg.strip())

    plan = state.get("search_plan")
    country_code = (
        getattr(plan, "country_code", None)
        if not isinstance(plan, Mapping)
        else plan.get("country_code")
    )
    if isinstance(country_code, str) and country_code.strip():
        _append_unique_redacted(
            assumptions,
            seen_assumptions,
            f"[search_planner] Resolved Adzuna country endpoint: country={country_code.strip().lower()!r}.",
        )

    for raw_mod in state.get("plan_modifications") or ():
        if isinstance(raw_mod, str) and raw_mod.strip():
            _append_unique_redacted(
                assumptions,
                seen_assumptions,
                f"[plan_modification] {raw_mod.strip()}",
            )

    data_limitations: list[str] = []
    seen_limitations: set[str] = set()

    for raw_lim in state.get("data_limitations") or ():
        _append_unique_redacted(data_limitations, seen_limitations, raw_lim)
    for raw_warn in state.get("warnings") or ():
        _append_unique_redacted(data_limitations, seen_limitations, raw_warn)
    for raw_sw in state.get("skill_extraction_warnings") or ():
        _append_unique_redacted(data_limitations, seen_limitations, raw_sw)

    if analysis_mode == "degraded_zero" or demand.analysed_postings_count == 0:
        _append_unique_redacted(
            data_limitations,
            seen_limitations,
            "Zero relevant postings remained after bounded search broadening retries (degraded_zero); "
            "posting-dependent metrics were skipped and no estimates were fabricated.",
        )
    elif analysis_mode == "degraded_sparse":
        _append_unique_redacted(
            data_limitations,
            seen_limitations,
            f"Sparse sample ({demand.analysed_postings_count} relevant posting(s) after max broadening retries); "
            "all insights carry LOW directional confidence.",
        )

    if truncated_description_pct >= 90.0:
        _append_unique_redacted(
            data_limitations,
            seen_limitations,
            f"Severe description snippet truncation ({truncated_description_pct:.1f}% >= 90.0%); "
            "skill insights are capped at LOW confidence under D-12.",
        )
    elif truncated_description_pct >= 70.0:
        _append_unique_redacted(
            data_limitations,
            seen_limitations,
            f"Elevated description snippet truncation ({truncated_description_pct:.1f}% in 70.0%-89.9%); "
            "skill insights are capped at MEDIUM confidence under D-12.",
        )

    if compensation.salary_basis_note:
        _append_unique_redacted(
            data_limitations,
            seen_limitations,
            f"Compensation scope & exclusions ({compensation.disclosure_pct:.1f}% disclosed, "
            f"{compensation.predicted_share_pct:.1f}% predicted): {compensation.salary_basis_note}",
        )

    if demand.missing_company_count > 0:
        _append_unique_redacted(
            data_limitations,
            seen_limitations,
            f"{demand.missing_company_count} posting(s) lacked identifiable employer names and were "
            "excluded from top-employer rankings.",
        )

    return RunNotes(
        questions_asked=questions,
        user_answers=user_answers,
        postings_analysed_summary=postings_summary,
        search_expansions=search_expansions,
        assumptions=assumptions,
        data_limitations=data_limitations,
        data_source_attribution=data_source_attribution,
    )
