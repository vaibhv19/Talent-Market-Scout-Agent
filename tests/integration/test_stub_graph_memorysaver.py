"""Offline integration tests for Task 29 MemorySaver checkpointing and thread_id isolation."""

from __future__ import annotations

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import state as lg_state
from langgraph.types import Command
import pytest

from talent_scout.graph import (
    build_graph,
    build_thread_config,
    compile_graph,
    get_thread_history,
    get_thread_state,
    invoke_with_thread,
    validate_thread_config,
)
from talent_scout.schemas import AgentState, create_initial_state


def test_compile_graph_attaches_isolated_memorysaver_and_keeps_state_clean() -> None:
    compiled_a = compile_graph()
    compiled_b = compile_graph()

    assert isinstance(compiled_a.checkpointer, MemorySaver)
    assert isinstance(compiled_b.checkpointer, MemorySaver)
    assert compiled_a.checkpointer is not compiled_b.checkpointer
    assert "thread_id" not in AgentState.__annotations__

    custom_saver = MemorySaver()
    compiled_custom = compile_graph(checkpointer=custom_saver)
    if lg_state._serde.STRICT_MSGPACK_ENABLED:
        assert isinstance(compiled_custom.checkpointer, MemorySaver)
        assert compiled_custom.checkpointer.storage is custom_saver.storage
        assert compiled_custom.checkpointer.writes is custom_saver.writes
    else:
        assert compiled_custom.checkpointer is custom_saver
    invoke_with_thread(
        compiled_custom,
        create_initial_state(
            {
                "raw_request": {"role": "Engineer", "location": "Texas"},
            }
        ),
        thread_id="custom-saver-smoke",
    )
    assert custom_saver.get_tuple(build_thread_config("custom-saver-smoke")) is not None


def test_valid_thread_id_executes_and_persists_retrievable_checkpoint() -> None:
    compiled = compile_graph()
    cfg = build_thread_config("  csm-session-001  ")
    assert cfg == {"configurable": {"thread_id": "csm-session-001"}}

    result = invoke_with_thread(
        compiled,
        create_initial_state(
            {
                "role": "Data Analyst",
                "location": "Bangalore",
                "currency": "INR",
                "is_request_clear": True,
                "is_sufficient_postings": True,
            }
        ),
        config=cfg,
    )
    assert result["role"] == "Data Analyst"
    assert result["run_status"] == "completed"

    snapshot = get_thread_state(compiled, thread_id="csm-session-001")
    assert snapshot.values["role"] == "Data Analyst"
    assert snapshot.values["effective_location"] == "Bangalore"
    assert snapshot.values["currency"] == "INR"
    assert snapshot.values["run_status"] == "completed"
    assert snapshot.next == ()

    history = get_thread_history(compiled, thread_id="csm-session-001")
    assert len(history) > 1
    assert history[0].values["run_status"] == "completed"


def test_second_invocation_resumes_same_thread_without_losing_prior_state() -> None:
    compiled = compile_graph()
    thread_id = "resume-thread-42"

    first = invoke_with_thread(
        compiled,
        create_initial_state(
            {
                "role": "Software Engineer",
                "location": "Austin, TX",
                "is_request_clear": True,
                "is_sufficient_postings": True,
                "warnings": ["initial warning"],
                "run_notes": [
                    {"event_id": "ev_1", "stage": "intake", "message": "initial run"}
                ],
            }
        ),
        thread_id=thread_id,
    )
    history_after_first = get_thread_history(compiled, thread_id=thread_id)
    assert first["warnings"] == ["initial warning"]

    # Second invocation on the same thread reads previously checkpointed state and appends safely.
    second = invoke_with_thread(
        compiled,
        {
            "warnings": ["initial warning", "follow-up warning"],
            "run_notes": [
                {"event_id": "ev_1", "stage": "intake", "message": "initial run"},
                {"event_id": "ev_2", "stage": "audit", "message": "second pass"},
            ],
        },
        thread_id=thread_id,
    )
    assert second["role"] == "Software Engineer"
    assert second["location"] == "Austin, TX"
    assert second["warnings"] == ["initial warning", "follow-up warning"]
    assert [ev["event_id"] for ev in second["run_notes"]] == ["ev_1", "ev_2"]

    history_after_second = get_thread_history(compiled, thread_id=thread_id)
    assert len(history_after_second) > len(history_after_first)

    # Command(update=...) style resume also operates cleanly on the checkpointed thread.
    third = invoke_with_thread(
        compiled,
        Command(update={"plan_modifications": ["adjusted recency window"]}),
        thread_id=thread_id,
    )
    assert third["plan_modifications"] == ["adjusted recency window"]
    assert third["role"] == "Software Engineer"


def test_distinct_thread_ids_maintain_isolated_checkpoints() -> None:
    compiled = compile_graph()

    invoke_with_thread(
        compiled,
        create_initial_state(
            {
                "role": "Data Analyst",
                "location": "Bangalore",
                "is_request_clear": True,
                "is_sufficient_postings": True,
                "warnings": ["alpha warning"],
            }
        ),
        thread_id="thread-alpha",
    )
    invoke_with_thread(
        compiled,
        create_initial_state(
            {
                "role": "Rust Developer",
                "location": "Indore",
                "is_request_clear": False,
                "is_sufficient_postings": False,
                "warnings": ["beta warning"],
            }
        ),
        thread_id="thread-beta",
    )

    alpha_state = get_thread_state(compiled, thread_id="thread-alpha")
    beta_state = get_thread_state(compiled, thread_id="thread-beta")
    unused_state = get_thread_state(compiled, thread_id="thread-unused")

    assert alpha_state.values["role"] == "Data Analyst"
    assert alpha_state.values["analysis_mode"] == "normal"
    assert alpha_state.values["retry_count"] == 0
    assert alpha_state.values["run_status"] == "completed"
    assert alpha_state.values["warnings"] == ["alpha warning"]

    assert beta_state.values["role"] == "Rust Developer"
    assert beta_state.values["analysis_mode"] == "degraded_zero"
    assert beta_state.values["retry_count"] == 2
    assert beta_state.values["run_status"] == "degraded_completed"
    assert beta_state.values["warnings"] == ["beta warning"]

    assert unused_state.values == {}


@pytest.mark.parametrize("bad_thread_id", ["", "   ", "\t\n"])
def test_blank_thread_ids_are_rejected(bad_thread_id: str) -> None:
    compiled = compile_graph()

    with pytest.raises(ValueError, match="non-empty"):
        build_thread_config(bad_thread_id)
    with pytest.raises(ValueError, match="non-empty"):
        validate_thread_config({"configurable": {"thread_id": bad_thread_id}})
    with pytest.raises(ValueError, match="non-empty"):
        invoke_with_thread(compiled, create_initial_state(), thread_id=bad_thread_id)


def test_missing_conflicting_and_secret_configs_are_rejected() -> None:
    compiled = compile_graph()
    uncheckpointed = build_graph().compile()

    with pytest.raises(TypeError, match="non-empty string"):
        build_thread_config(None)  # type: ignore[arg-type]

    for bad_cfg in (None, {}, {"configurable": {}}, {"configurable": {"thread_id": None}}):
        with pytest.raises(ValueError):
            validate_thread_config(bad_cfg)  # type: ignore[arg-type]

    with pytest.raises(ValueError, match="Either 'thread_id' or 'config'"):
        invoke_with_thread(compiled, create_initial_state())

    with pytest.raises(ValueError, match="conflicts"):
        invoke_with_thread(
            compiled,
            create_initial_state(),
            thread_id="thread-a",
            config={"configurable": {"thread_id": "thread-b"}},
        )

    with pytest.raises(ValueError, match="Credential or secret"):
        validate_thread_config(
            {
                "configurable": {
                    "thread_id": "safe-thread",
                    "gemini_api_key": "must-never-leak-value",
                }
            }
        )

    with pytest.raises(ValueError, match="active checkpointer"):
        invoke_with_thread(uncheckpointed, create_initial_state(), thread_id="t1")
    with pytest.raises(ValueError, match="active checkpointer"):
        get_thread_state(uncheckpointed, thread_id="t1")


def test_task28_execution_paths_work_under_memorysaver() -> None:
    compiled = compile_graph()

    clear_out = compiled.invoke(
        create_initial_state(
            {
                "role": "Data Analyst",
                "location": "Bangalore",
                "is_request_clear": True,
                "is_sufficient_postings": True,
                "filtered_postings": [{"posting_id": "1", "title": "Data Analyst"}],
            }
        ),
        config=build_thread_config("path-clear"),
    )
    assert clear_out["run_status"] == "completed"
    assert clear_out["analysis_mode"] == "normal"

    cancelled_out = compiled.invoke(
        create_initial_state(
            {
                "role": "Data Analyst",
                "location": "Bangalore",
                "is_request_clear": True,
                "plan_approval_enabled": True,
                "plan_approved": False,
            }
        ),
        config=build_thread_config("path-cancelled"),
    )
    assert cancelled_out["run_status"] == "cancelled"

    sparse_out = compiled.invoke(
        create_initial_state(
            {
                "role": "ML Engineer",
                "location": "Pune",
                "is_request_clear": True,
                "is_sufficient_postings": False,
                "retry_count": 2,
                "filtered_postings": [{"posting_id": "2", "title": "ML Engineer"}],
            }
        ),
        config=build_thread_config("path-sparse"),
    )
    assert sparse_out["analysis_mode"] == "degraded_sparse"
    assert sparse_out["run_status"] == "degraded_completed"

    fatal_out = compiled.invoke(
        create_initial_state(
            {
                "role": "Data Analyst",
                "location": "Bangalore",
                "is_request_clear": True,
                "is_fatal_error": True,
            }
        ),
        config=build_thread_config("path-fatal"),
    )
    assert fatal_out["is_fatal_error"] is True
    assert get_thread_state(compiled, thread_id="path-cancelled").values["run_status"] == "cancelled"
