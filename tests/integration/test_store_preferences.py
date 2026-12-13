"""Offline integration tests for cross-session LangGraph Store user preferences (Task 72, FR-28)."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from types import SimpleNamespace
from typing import Any
import uuid

from langgraph.graph import END, START
from langgraph.store.base import BaseStore, GetOp, PutOp
from langgraph.store.memory import InMemoryStore
import pytest
from streamlit.testing.v1 import AppTest

from talent_scout.config.settings import Settings
from talent_scout.graph import (
    WORKFLOW_NODE_NAMES,
    build_thread_config,
    compile_graph,
    invoke_with_thread,
)
from talent_scout.prompts.brief_synthesis import MarketSummaryOutput
from talent_scout.schemas.posting import AdzunaSearchResult, PostingRecord
from talent_scout.schemas.skills import BatchSkillExtraction, PostingSkillExtraction
from talent_scout.schemas.state import create_initial_state
from talent_scout.services.memory_store import (
    PREFERENCE_NAMESPACE_ROOT,
    PREFERENCE_RECORD_KEY,
    build_user_preference_namespace,
    create_preference_store,
    resolve_preference_user_id,
)
from talent_scout.services.runner import TalentMarketScoutRunner
from talent_scout.ui import app as ui_app

REPO_ROOT = Path(__file__).resolve().parents[2]
APP_FILE = str(REPO_ROOT / "app.py")


def _sample_postings(currency: str = "INR", count: int = 12) -> list[dict[str, Any]]:
    return [
        {
            "posting_id": f"pref-p-{i}",
            "source": "adzuna",
            "title": "Data Analyst",
            "company": f"Company {i}",
            "location_display": "Bengaluru, India",
            "description": "SQL, Python, and Power BI required.",
            "description_truncated": False,
            "salary_min": 800000.0 + i * 25000.0,
            "salary_max": 1200000.0 + i * 25000.0,
            "salary_is_predicted": False,
            "inferred_currency": currency,
            "salary_period": "annual",
            "redirect_url": f"https://www.adzuna.in/details/{i}",
            "created_at": "2026-12-12T10:00:00+00:00",
        }
        for i in range(1, count + 1)
    ]


class _FakeSkillLLM:
    def with_structured_output(self, schema: Any, *, include_raw: bool = False) -> Any:
        assert schema is BatchSkillExtraction
        assert include_raw is True

        class _R:
            def invoke(self, messages: list[Any]) -> dict[str, Any]:
                import json

                rows = json.loads(messages[1].content.split(":\n", 1)[1])
                return {
                    "raw": None,
                    "parsed": BatchSkillExtraction(
                        items=[
                            PostingSkillExtraction(
                                posting_id=row["posting_id"],
                                raw_skills=["SQL", "Python"],
                                extraction_status="ok",
                            )
                            for row in rows
                        ]
                    ),
                    "parsing_error": None,
                }

        return _R()


class _FakeSummaryLLM:
    def with_structured_output(self, schema: Any, *, include_raw: bool = False) -> Any:
        assert schema is MarketSummaryOutput
        assert include_raw is True

        class _R:
            def invoke(self, _messages: list[Any]) -> dict[str, Any]:
                return {
                    "raw": None,
                    "parsed": MarketSummaryOutput(
                        summary=(
                            "Research across 12 unique postings highlights steady SQL and Python demand. "
                            "Employer-disclosed pay benchmarks align cleanly with verified ranges."
                        )
                    ),
                    "parsing_error": None,
                }

        return _R()


def _build_offline_runner(
    *,
    store: BaseStore | None = None,
    user_id: str | None = None,
    postings_currency: str = "INR",
    fail_fetcher: bool = False,
) -> TalentMarketScoutRunner:
    def _mock_fetcher(_state: Any) -> dict[str, object]:
        if fail_fetcher:
            return {
                "current_stage": "job_fetcher",
                "is_fatal_error": True,
                "run_status": "failed",
                "errors": ["Adzuna API failed with HTTP 503."],
            }
        rows = _sample_postings(currency=postings_currency, count=12)
        return {
            "current_stage": "job_fetcher",
            "api_total_count": len(rows),
            "api_requests_made": 1,
            "raw_retrieval_batches": {"r0_q0_p1": rows},
        }

    return TalentMarketScoutRunner(
        store=store,
        user_id=user_id,
        job_fetcher=_mock_fetcher,
        skill_extractor_llm=_FakeSkillLLM(),
        brief_generator_llm=_FakeSummaryLLM(),
    )


def test_run1_saves_currency_and_run2_recalls_across_different_thread_id() -> None:
    store = create_preference_store()
    runner = _build_offline_runner(store=store)

    res1 = runner.start_run(
        thread_id="thread-pref-1",
        user_id="csm_alice",
        raw_request={"role": "Data Analyst", "location": "Bengaluru", "currency": "INR"},
    )
    assert res1.interrupted is False
    assert res1.market_brief is not None
    assert res1.state["applied_preferences"] == {}
    assert res1.market_brief.compensation.reporting_currency == "INR"

    stored_item = store.get(build_user_preference_namespace("csm_alice"), PREFERENCE_RECORD_KEY)
    assert stored_item is not None
    assert stored_item.value == {"currency": "INR"}

    # Separate thread_id omits currency -> automatically recalls INR from Store.
    res2 = runner.start_run(
        thread_id="thread-pref-2",
        user_id="csm_alice",
        raw_request={"role": "Python Developer", "location": "Bengaluru"},
    )
    assert res2.interrupted is False
    assert res2.market_brief is not None
    assert res2.state["currency"] == "INR"
    assert res2.state["applied_preferences"] == {"currency": "INR"}
    assert res2.market_brief.compensation.reporting_currency == "INR"
    assert any(
        "[user_preference] Applied stored preferences: currency=INR." in a
        for a in res2.market_brief.run_notes.assumptions
    )
    # Never expose raw user_id or internal Store namespace/key names in exported reports.
    assert res2.brief_json is not None and res2.brief_markdown is not None
    for exported in (res2.brief_json, res2.brief_markdown):
        assert "csm_alice" not in exported
        assert "user_preferences" not in exported


def test_explicit_currency_overrides_stored_value_and_updates_preference() -> None:
    store = create_preference_store()
    runner = _build_offline_runner(store=store)

    # Seed stored currency as INR via Run 1.
    runner.start_run(
        thread_id="thread-ov-1",
        user_id="csm_alice",
        raw_request={"role": "Data Analyst", "location": "Bengaluru", "currency": "INR"},
    )

    # Run 2 passes explicit USD -> must override INR and update Store to USD.
    res2 = runner.start_run(
        thread_id="thread-ov-2",
        user_id="csm_alice",
        raw_request={"role": "Data Analyst", "location": "Bengaluru", "currency": "USD"},
    )
    assert res2.market_brief is not None
    assert res2.state["currency"] == "USD"
    assert res2.state["applied_preferences"] == {}
    assert res2.market_brief.compensation.reporting_currency == "USD"
    assert any(
        "overrode stored preference 'INR'" in a and "USD" in a
        for a in res2.market_brief.run_notes.assumptions
    )
    stored_updated = store.get(build_user_preference_namespace("csm_alice"), PREFERENCE_RECORD_KEY)
    assert stored_updated is not None and stored_updated.value == {"currency": "USD"}

    # Run 3 omits currency -> recalls updated USD.
    res3 = runner.start_run(
        thread_id="thread-ov-3",
        user_id="csm_alice",
        raw_request={"role": "Data Analyst", "location": "Bengaluru"},
    )
    assert res3.state["currency"] == "USD"
    assert res3.state["applied_preferences"] == {"currency": "USD"}


def test_missing_stored_preference_preserves_default_behavior() -> None:
    store = create_preference_store()
    runner = _build_offline_runner(store=store)

    res = runner.start_run(
        thread_id="thread-missing-1",
        user_id="new_csm",
        raw_request={"role": "Data Analyst", "location": "Bengaluru"},
    )
    assert res.market_brief is not None
    assert res.state["currency"] is None
    assert res.state["applied_preferences"] == {}
    assert not any("[user_preference]" in a for a in res.market_brief.run_notes.assumptions)
    assert store.get(build_user_preference_namespace("new_csm"), PREFERENCE_RECORD_KEY) is None


def test_user_namespaces_are_strictly_isolated_and_identity_is_required() -> None:
    store = create_preference_store()
    runner = _build_offline_runner(store=store)

    runner.start_run(
        thread_id="thread-iso-alice",
        user_id="alice",
        raw_request={"role": "Data Analyst", "location": "Bengaluru", "currency": "INR"},
    )

    # Bob cannot see Alice's stored INR preference.
    bob_res = runner.start_run(
        thread_id="thread-iso-bob",
        user_id="bob",
        raw_request={"role": "Data Analyst", "location": "Bengaluru"},
    )
    assert bob_res.state["currency"] is None
    assert bob_res.state["applied_preferences"] == {}

    # Missing or blank user_id raises ValueError when Store is enabled (never falls back to default_user).
    with pytest.raises(ValueError, match="user_id"):
        runner.start_run(
            thread_id="thread-no-user",
            raw_request={"role": "Data Analyst", "location": "Bengaluru", "currency": "INR"},
        )
    with pytest.raises(ValueError, match="user_id"):
        resolve_preference_user_id("   ")

    # Direct invoke_with_thread on a Store-compiled graph also rejects missing user_id.
    compiled = compile_graph(store=store)
    with pytest.raises(ValueError, match="user_id"):
        invoke_with_thread(
            compiled,
            create_initial_state({"raw_request": {"role": "Data Analyst", "location": "Bengaluru"}}),
            thread_id="direct-missing-user",
        )
    # Direct low-level compiled.invoke without user_id disables persistence with zero shared fallback writes.
    compiled.invoke(
        create_initial_state(
            {
                "raw_request": {"role": "Data Analyst", "location": "Bengaluru", "currency": "EUR"},
                "is_request_clear": True,
                "is_sufficient_postings": True,
                "filtered_postings": _sample_postings(),
            }
        ),
        config=build_thread_config("lowlevel-no-user"),
    )
    assert list(store.search(PREFERENCE_NAMESPACE_ROOT)) == [
        store.get(build_user_preference_namespace("alice"), PREFERENCE_RECORD_KEY)
    ]


@pytest.mark.parametrize(
    "corrupted_payload",
    [
        {"currency": "INVALID_CODE"},
        {"currency": 12345},
        {"currency": True},
        {"unexpected_field": "INR"},
        {"currency": "INR", "extra_hack": True},
    ],
)
def test_corrupted_or_invalid_stored_values_are_ignored_safely(corrupted_payload: Any) -> None:
    store = create_preference_store()
    store.put(build_user_preference_namespace("csm_corrupt"), PREFERENCE_RECORD_KEY, corrupted_payload)

    runner = _build_offline_runner(store=store)
    res = runner.start_run(
        thread_id="thread-corrupt-1",
        user_id="csm_corrupt",
        raw_request={"role": "Data Analyst", "location": "Bengaluru"},
    )
    assert res.interrupted is False
    assert res.market_brief is not None
    assert res.state["currency"] is None
    assert res.state["applied_preferences"] == {}
    assert any("stored" in w.lower() for w in res.state["warnings"])

    # Also guard direct load_user_preferences when a non-dict Item.value is returned by a custom Store.
    from types import SimpleNamespace
    from talent_scout.services.memory_store import load_user_preferences

    class _NonDictStore(InMemoryStore):
        def get(self, namespace: Any, key: str, *, refresh_ttl: bool | None = None) -> Any:
            return SimpleNamespace(value="not-a-dict")

    loaded_bad = load_user_preferences(store=_NonDictStore(), user_id="csm_corrupt")
    assert loaded_bad.currency is None
    assert loaded_bad.warnings and "malformed" in loaded_bad.warnings[0].lower()


def test_invalid_explicit_currency_is_not_replaced_by_stored_value() -> None:
    store = create_preference_store()
    store.put(build_user_preference_namespace("csm_alice"), PREFERENCE_RECORD_KEY, {"currency": "INR"})

    runner = _build_offline_runner(store=store)
    res = runner.start_run(
        thread_id="thread-invalid-explicit",
        user_id="csm_alice",
        raw_request={"role": "Data Analyst", "location": "Bengaluru", "currency": "FAKE"},
    )
    assert res.state["is_fatal_error"] is True
    assert res.state["run_status"] == "failed"
    assert res.market_brief is None
    assert res.state["applied_preferences"] == {}
    assert any("currency" in err.lower() for err in res.state["errors"])
    # Existing stored preference remains intact.
    assert store.get(build_user_preference_namespace("csm_alice"), PREFERENCE_RECORD_KEY).value == {
        "currency": "INR"
    }


def test_failed_and_cancelled_runs_do_not_overwrite_stored_preferences() -> None:
    store = create_preference_store()
    store.put(build_user_preference_namespace("csm_alice"), PREFERENCE_RECORD_KEY, {"currency": "INR"})

    # 1. Failed workflow execution does not overwrite INR with USD.
    failing_runner = _build_offline_runner(store=store, fail_fetcher=True)
    fail_res = failing_runner.start_run(
        thread_id="thread-fail-1",
        user_id="csm_alice",
        raw_request={"role": "Data Analyst", "location": "Bengaluru", "currency": "USD"},
    )
    assert fail_res.state["run_status"] == "failed"
    assert store.get(build_user_preference_namespace("csm_alice"), PREFERENCE_RECORD_KEY).value == {
        "currency": "INR"
    }

    # 2. Search-plan cancelled run does not overwrite INR with GBP.
    runner = _build_offline_runner(store=store)
    paused = runner.start_run(
        thread_id="thread-cancel-1",
        user_id="csm_alice",
        raw_request={"role": "Data Analyst", "location": "Bengaluru", "currency": "GBP"},
        initial_overrides={"plan_approval_enabled": True},
    )
    assert paused.interrupted is True
    assert store.get(build_user_preference_namespace("csm_alice"), PREFERENCE_RECORD_KEY).value == {
        "currency": "INR"
    }
    cancelled = runner.resume_run(
        thread_id="thread-cancel-1",
        user_id="csm_alice",
        resume_payload={"approved": False},
    )
    assert cancelled.state["run_status"] == "cancelled"
    assert store.get(build_user_preference_namespace("csm_alice"), PREFERENCE_RECORD_KEY).value == {
        "currency": "INR"
    }


class _FailingStore(BaseStore):
    """Store stub raising RuntimeError on every read/write operation."""

    def batch(self, ops: Iterable[GetOp | PutOp | Any]) -> list[Any]:
        raise RuntimeError("Simulated LangGraph Store backend failure")

    async def abatch(self, ops: Iterable[GetOp | PutOp | Any]) -> list[Any]:
        raise RuntimeError("Simulated async LangGraph Store backend failure")


def test_store_read_and_write_failures_degrade_gracefully_without_exposing_user_id() -> None:
    failing_store = _FailingStore()
    runner = _build_offline_runner(store=failing_store)

    res = runner.start_run(
        thread_id="thread-store-err-1",
        user_id="sensitive_user_id_xyz",
        raw_request={"role": "Data Analyst", "location": "Bengaluru", "currency": "INR"},
    )
    assert res.interrupted is False
    assert res.market_brief is not None
    assert res.state["run_status"] == "completed"
    assert any("store read failed" in w.lower() for w in res.state["warnings"])
    assert any("store write failed" in w.lower() for w in res.state["warnings"])
    for warning in res.state["warnings"]:
        assert "sensitive_user_id_xyz" not in warning
    assert "sensitive_user_id_xyz" not in (res.brief_json or "")


def test_graph_omitting_store_preserves_exact_existing_topology() -> None:
    compiled_default = compile_graph()
    drawable = compiled_default.get_graph()
    assert set(drawable.nodes.keys()) == set(WORKFLOW_NODE_NAMES) | {START, END}
    assert "preference_loader" not in drawable.nodes
    assert "preference_saver" not in drawable.nodes

    runner_no_store = _build_offline_runner(store=None)
    res = runner_no_store.start_run(
        thread_id="thread-nostore-1",
        raw_request={"role": "Data Analyst", "location": "Bengaluru", "currency": "INR"},
    )
    assert res.market_brief is not None
    assert res.state["run_status"] == "completed"


def test_streamlit_session_uses_distinct_ui_user_id_and_recalls_across_new_search(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Two independent browser sessions generate distinct UUID4 ui_user_id values.
    at_session_a = AppTest.from_file(APP_FILE).run()
    at_session_b = AppTest.from_file(APP_FILE).run()
    uid_a = at_session_a.session_state["ui_user_id"]
    uid_b = at_session_b.session_state["ui_user_id"]
    assert uuid.UUID(uid_a).version == 4
    assert uuid.UUID(uid_b).version == 4
    assert uid_a != uid_b

    # Within one browser session, Store-backed runner saves currency in search 1 and recalls it in search 2.
    session_store = InMemoryStore()
    real_runner = _build_offline_runner(store=session_store)
    monkeypatch.setattr(ui_app, "build_default_runner", lambda: real_runner)

    at = AppTest.from_file(APP_FILE).run()
    session_uid = at.session_state["ui_user_id"]
    first_tid = at.session_state["ui_thread_id"]
    at.checkbox(key="sidebar_plan_approval_toggle").uncheck().run()

    at.text_input(key="intake_role").set_value("Data Analyst")
    at.text_input(key="intake_location").set_value("Bengaluru")
    at.text_input(key="intake_currency").set_value("INR")
    at.form_submit_button[0].click().run()
    assert at.session_state["ui_run_status"] == "completed"
    assert at.session_state["ui_user_id"] == session_uid
    assert session_store.get(build_user_preference_namespace(session_uid), PREFERENCE_RECORD_KEY).value == {
        "currency": "INR"
    }

    # Click New Search -> new thread_id, same ui_user_id -> omit currency -> recalls INR automatically.
    at.button(key="top_new_search").click().run()
    assert at.session_state["ui_thread_id"] != first_tid
    assert at.session_state["ui_user_id"] == session_uid
    assert at.text_input(key="intake_currency").value == ""

    at.text_input(key="intake_role").set_value("BI Analyst")
    at.text_input(key="intake_location").set_value("Bengaluru")
    at.form_submit_button[0].click().run()
    assert at.session_state["ui_run_status"] == "completed"
    second_brief = at.session_state["ui_last_result"]["market_brief"]
    assert second_brief.compensation.reporting_currency == "INR"
    assert any(
        "[user_preference] Applied stored preferences: currency=INR." in a
        for a in second_brief.run_notes.assumptions
    )


def test_runner_enforces_store_graph_consistency() -> None:
    store_a = create_preference_store()
    store_b = create_preference_store()

    # 1. compiled_graph has no Store, separate store passed -> ValueError
    graph_without_store = compile_graph()
    with pytest.raises(ValueError, match="without a Store"):
        TalentMarketScoutRunner(compiled_graph=graph_without_store, store=store_a)

    # 2. compiled_graph has Store A, different Store B passed -> ValueError
    graph_with_store_a = compile_graph(store=store_a)
    with pytest.raises(ValueError, match="same Store instance"):
        TalentMarketScoutRunner(compiled_graph=graph_with_store_a, store=store_b)

    # 3. compiled_graph has Store A and store=None -> derives store_a and still requires user_id
    derived_runner = TalentMarketScoutRunner(compiled_graph=graph_with_store_a)
    assert derived_runner.store is store_a
    with pytest.raises(ValueError, match="user_id"):
        derived_runner.start_run(
            thread_id="runner-derived-missing-user",
            raw_request={"role": "Data Analyst", "location": "Bengaluru"},
        )

    # 4. compiled_graph has Store A and exact same store_a passed -> succeeds and keeps store_a
    matching_runner = TalentMarketScoutRunner(
        compiled_graph=graph_with_store_a,
        store=store_a,
        user_id="explicit_csm",
    )
    assert matching_runner.store is store_a
    assert matching_runner.user_id == "explicit_csm"

    # 5. compiled_graph=None and store=store_a -> compiles graph with store_a
    self_compiled_runner = TalentMarketScoutRunner(store=store_a)
    assert self_compiled_runner.store is store_a
    assert getattr(self_compiled_runner.graph, "store", None) is store_a


def test_two_streamlit_sessions_via_build_default_runner_isolate_stores_and_recall(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _FakeBoundAdzunaModel:
        def invoke(self, messages: list[Any]) -> SimpleNamespace:
            content = str(messages[1].content)
            parsed_fields: dict[str, str] = {}
            for line in content.splitlines():
                if line.startswith("- ") and ":" in line:
                    k, v = line[2:].split(":", 1)
                    parsed_fields[k.strip()] = v.strip()
            return SimpleNamespace(
                tool_calls=[
                    {
                        "name": "search_adzuna_jobs",
                        "args": {
                            "country_code": parsed_fields["country_code"],
                            "primary_query": parsed_fields["primary_query"],
                            "location_filter": parsed_fields["location_filter"],
                            "results_per_page": int(parsed_fields.get("results_per_page", "20")),
                            "page": 1,
                        },
                    }
                ],
                invalid_tool_calls=[],
            )

    class _FakeAdzunaTool:
        def invoke(self, invoke_args: dict[str, Any]) -> AdzunaSearchResult:
            rows = _sample_postings(currency="USD", count=12)
            for row in rows:
                row["title"] = invoke_args["primary_query"]
            return AdzunaSearchResult(
                retrieval_key=invoke_args.get("retrieval_key"),
                country_code=invoke_args["country_code"],
                query=invoke_args["primary_query"],
                location_filter=invoke_args["location_filter"],
                page=1,
                results_per_page=invoke_args["results_per_page"],
                api_total_count=12,
                postings=[PostingRecord.model_validate(row) for row in rows],
            )

    class _FakeGeminiChatModel:
        def with_structured_output(self, schema: Any, *, include_raw: bool = False) -> Any:
            if schema is BatchSkillExtraction:
                return _FakeSkillLLM().with_structured_output(schema, include_raw=include_raw)
            if schema is MarketSummaryOutput:
                return _FakeSummaryLLM().with_structured_output(schema, include_raw=include_raw)
            raise AssertionError(f"Unexpected structured output schema: {schema!r}")

    monkeypatch.setattr(
        ui_app,
        "load_settings",
        lambda: Settings(
            adzuna_app_id="offline-test-app-id",
            adzuna_app_key="offline-test-app-key",
            gemini_api_key="offline-test-gemini-key",
        ),
    )
    monkeypatch.setattr(
        ui_app,
        "create_bound_adzuna_model",
        lambda _settings: (_FakeBoundAdzunaModel(), _FakeAdzunaTool()),
    )
    monkeypatch.setattr(
        ui_app,
        "create_gemini_chat_model",
        lambda _settings: _FakeGeminiChatModel(),
    )

    # Session A saves INR using the normal build_default_runner construction path.
    at_a = AppTest.from_file(APP_FILE).run()
    uid_a = at_a.session_state["ui_user_id"]
    first_tid_a = at_a.session_state["ui_thread_id"]
    at_a.checkbox(key="sidebar_plan_approval_toggle").uncheck().run()
    at_a.text_input(key="intake_role").set_value("Data Analyst")
    at_a.text_input(key="intake_location").set_value("Bengaluru")
    at_a.text_input(key="intake_currency").set_value("INR")
    at_a.form_submit_button[0].click().run()
    assert at_a.session_state["ui_run_status"] == "completed"

    runner_a = at_a.session_state["ui_runner"]
    assert isinstance(runner_a, TalentMarketScoutRunner)
    assert isinstance(runner_a.store, InMemoryStore)
    assert runner_a.store.get(build_user_preference_namespace(uid_a), PREFERENCE_RECORD_KEY).value == {
        "currency": "INR"
    }

    # Session B uses its own independently constructed default runner and Store, omitting currency.
    at_b = AppTest.from_file(APP_FILE).run()
    uid_b = at_b.session_state["ui_user_id"]
    at_b.checkbox(key="sidebar_plan_approval_toggle").uncheck().run()
    at_b.text_input(key="intake_role").set_value("Data Analyst")
    at_b.text_input(key="intake_location").set_value("Bengaluru")
    at_b.form_submit_button[0].click().run()
    assert at_b.session_state["ui_run_status"] == "completed"

    runner_b = at_b.session_state["ui_runner"]
    assert isinstance(runner_b, TalentMarketScoutRunner)
    assert isinstance(runner_b.store, InMemoryStore)

    # Distinct identity, distinct runner, distinct Store instance.
    assert uuid.UUID(uid_a).version == 4
    assert uuid.UUID(uid_b).version == 4
    assert uid_a != uid_b
    assert runner_a is not runner_b
    assert runner_a.store is not runner_b.store

    # Session A's saved preference is completely invisible in Session B.
    assert list(runner_b.store.search(PREFERENCE_NAMESPACE_ROOT)) == []
    assert runner_b.store.get(build_user_preference_namespace(uid_a), PREFERENCE_RECORD_KEY) is None
    assert runner_b.store.get(build_user_preference_namespace(uid_b), PREFERENCE_RECORD_KEY) is None
    snapshot_b = runner_b.inspect_state(thread_id=at_b.session_state["ui_thread_id"])
    assert snapshot_b.values["currency"] is None
    assert snapshot_b.values["applied_preferences"] == {}
    brief_b = at_b.session_state["ui_last_result"]["market_brief"]
    assert brief_b.compensation.reporting_currency == "USD"
    assert not any("[user_preference]" in a for a in brief_b.run_notes.assumptions)

    # Same-session New Search in Session A retains its runner/Store/uid and recalls INR.
    at_a.button(key="top_new_search").click().run()
    assert at_a.session_state["ui_thread_id"] != first_tid_a
    assert at_a.session_state["ui_user_id"] == uid_a
    assert at_a.session_state["ui_runner"] is runner_a
    at_a.text_input(key="intake_role").set_value("BI Analyst")
    at_a.text_input(key="intake_location").set_value("Bengaluru")
    at_a.form_submit_button[0].click().run()
    assert at_a.session_state["ui_run_status"] == "completed"
    second_brief_a = at_a.session_state["ui_last_result"]["market_brief"]
    assert second_brief_a.compensation.reporting_currency == "INR"
    assert any(
        "[user_preference] Applied stored preferences: currency=INR." in a
        for a in second_brief_a.run_notes.assumptions
    )


def test_hitl_resumed_run_saves_preference_only_on_completion_and_recalls_in_new_thread() -> None:
    store = create_preference_store()
    runner = _build_offline_runner(store=store, postings_currency="USD")

    # Thread 1 supplies INR with search-plan approval enabled -> pauses before completion.
    paused = runner.start_run(
        thread_id="thread-hitl-1",
        user_id="csm_alice",
        raw_request={"role": "Data Analyst", "location": "Bengaluru", "currency": "INR"},
        initial_overrides={"plan_approval_enabled": True},
    )
    assert paused.interrupted is True
    assert paused.interrupt_payload["interrupt_type"] == "search_plan_approval"
    assert store.get(build_user_preference_namespace("csm_alice"), PREFERENCE_RECORD_KEY) is None

    # Resuming Thread 1 through HITL to completion saves INR into Store.
    completed = runner.resume_run(
        thread_id="thread-hitl-1",
        user_id="csm_alice",
        resume_payload={"approved": True},
    )
    assert completed.interrupted is False
    assert completed.state["run_status"] == "completed"
    assert completed.market_brief is not None
    stored = store.get(build_user_preference_namespace("csm_alice"), PREFERENCE_RECORD_KEY)
    assert stored is not None and stored.value == {"currency": "INR"}

    # Thread 2 uses a new thread_id, same user_id, and omits currency -> recalls INR over USD postings.
    res2 = runner.start_run(
        thread_id="thread-hitl-2",
        user_id="csm_alice",
        raw_request={"role": "Python Developer", "location": "Bengaluru"},
    )
    assert res2.interrupted is False
    assert res2.market_brief is not None
    assert res2.state["currency"] == "INR"
    assert res2.state["applied_preferences"] == {"currency": "INR"}
    assert res2.market_brief.compensation.reporting_currency == "INR"
    assert any(
        "[user_preference] Applied stored preferences: currency=INR." in a
        for a in res2.market_brief.run_notes.assumptions
    )
