"""LangGraph preference loader and saver nodes backed by LangGraph Store (Task 72, FR-28).

Implements cross-thread user currency persistence cleanly around the core workflow:
- ``preference_loader_node`` runs prior to ``request_intake`` and pre-populates ``currency``
  only when the current request omitted it (recording ``applied_preferences`` for Run Notes).
- Explicit request currency inputs (including invalid values) always take precedence and are
  never overwritten by stored defaults.
- ``preference_saver_node`` runs strictly after a successfully completed run and saves only a
  validated, explicitly supplied currency from the current request.
"""

# Note: omit `from __future__ import annotations` so LangGraph resolves `BaseStore`
# runtime annotations cleanly when injecting `compile(store=...)`.

from collections.abc import Callable, Mapping

from langchain_core.runnables import RunnableConfig
from langgraph.store.base import BaseStore

from talent_scout.schemas.state import AgentState, RunNoteEvent
from talent_scout.services.memory_store import (
    extract_user_id_from_config,
    load_user_preferences,
    normalize_preference_currency,
    save_user_preferences,
)
from talent_scout.utils.helpers import utc_now_iso


def _extract_explicit_raw_currency(state: AgentState) -> tuple[bool, object | None]:
    """Return ``(was_explicitly_supplied, raw_value)`` without mutating ``state``."""
    raw_request = state.get("raw_request")
    if isinstance(raw_request, Mapping) and "currency" in raw_request:
        raw_val = raw_request.get("currency")
        if raw_val is not None:
            if not isinstance(raw_val, str) or raw_val.strip() != "":
                return True, raw_val

    top_currency = state.get("currency")
    if top_currency is not None:
        if not isinstance(top_currency, str) or top_currency.strip() != "":
            return True, top_currency

    return False, None


def preference_loader_node(
    state: AgentState,
    config: RunnableConfig,
    *,
    store: BaseStore | None = None,
) -> dict[str, object]:
    """Load stored currency preference into omitted request state before ``request_intake``."""
    if store is None:
        return {}

    try:
        user_id = extract_user_id_from_config(config)
    except ValueError as exc:
        return {"warnings": [f"Preference persistence disabled: {exc}"]}

    if user_id is None:
        return {}

    explicit_supplied, raw_explicit_currency = _extract_explicit_raw_currency(state)
    loaded = load_user_preferences(store=store, user_id=user_id)

    updates: dict[str, object] = {}
    if loaded.warnings:
        updates["warnings"] = list(loaded.warnings)

    if explicit_supplied:
        if loaded.currency is not None:
            try:
                explicit_norm = normalize_preference_currency(raw_explicit_currency)
            except ValueError:
                explicit_norm = None
            if explicit_norm is not None and explicit_norm != loaded.currency:
                note: RunNoteEvent = {
                    "event_id": f"preference_loader_override_{explicit_norm}",
                    "stage": "preference_loader",
                    "message": (
                        f"[user_preference] Explicit request currency={explicit_norm!r} "
                        f"overrode stored preference {loaded.currency!r}."
                    ),
                    "timestamp": utc_now_iso(),
                    "level": "info",
                }
                updates["run_notes"] = [note]
        return updates

    if loaded.currency is None:
        return updates

    updates["currency"] = loaded.currency
    updates["applied_preferences"] = {"currency": loaded.currency}
    return updates


def preference_saver_node(
    state: AgentState,
    config: RunnableConfig,
    *,
    store: BaseStore | None = None,
) -> dict[str, object]:
    """Persist explicit, validated currency after a completed run finishes cleanly."""
    if store is None:
        return {}

    if state.get("is_fatal_error") is True:
        return {}

    run_status = state.get("run_status")
    if run_status not in ("completed", "degraded_completed"):
        return {}

    if state.get("market_brief") is None:
        return {}

    try:
        user_id = extract_user_id_from_config(config)
    except ValueError:
        return {}

    if user_id is None:
        return {}

    applied = state.get("applied_preferences")
    applied_currency = (
        applied.get("currency") if isinstance(applied, Mapping) else None
    )

    explicit_supplied, raw_explicit = _extract_explicit_raw_currency(state)
    if not explicit_supplied:
        return {}

    # Do not re-save a value that came solely from stored defaults rather than explicit user input.
    raw_request = state.get("raw_request")
    explicit_in_raw = (
        isinstance(raw_request, Mapping)
        and isinstance(raw_request.get("currency"), str)
        and bool(str(raw_request.get("currency")).strip())
    )
    if applied_currency is not None and not explicit_in_raw:
        return {}

    try:
        validated_currency = normalize_preference_currency(
            raw_explicit if explicit_in_raw else state.get("currency")
        )
    except ValueError:
        return {}

    save_result = save_user_preferences(
        store=store,
        user_id=user_id,
        currency=validated_currency,
    )
    if save_result.warnings:
        return {"warnings": list(save_result.warnings)}
    return {}


def make_preference_loader_node(
    bound_store: BaseStore | None = None,
) -> Callable[[AgentState, RunnableConfig], dict[str, object]]:
    """Create a ``preference_loader`` node using LangGraph-injected or bound ``Store``."""

    def _loader(
        state: AgentState,
        config: RunnableConfig,
        *,
        store: BaseStore | None = None,
    ) -> dict[str, object]:
        return preference_loader_node(
            state,
            config,
            store=store if store is not None else bound_store,
        )

    return _loader


def make_preference_saver_node(
    bound_store: BaseStore | None = None,
) -> Callable[[AgentState, RunnableConfig], dict[str, object]]:
    """Create a ``preference_saver`` node using LangGraph-injected or bound ``Store``."""

    def _saver(
        state: AgentState,
        config: RunnableConfig,
        *,
        store: BaseStore | None = None,
    ) -> dict[str, object]:
        return preference_saver_node(
            state,
            config,
            store=store if store is not None else bound_store,
        )

    return _saver
