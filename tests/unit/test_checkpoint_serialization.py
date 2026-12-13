"""Offline tests for LangGraph MsgPack checkpoint serialization allowlist (Task 66)."""

from __future__ import annotations

from datetime import datetime, timezone
import logging
import os
from pathlib import Path
import subprocess
import sys

from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import state as lg_state
from pydantic import BaseModel

from talent_scout.graph import (
    ALLOWED_CHECKPOINT_MSGPACK_MODULES,
    build_checkpoint_serializer,
    build_memory_checkpointer,
    build_thread_config,
    compile_graph,
    get_thread_state,
    invoke_with_thread,
)
from talent_scout.schemas.analytics import (
    CompensationStats,
    DemandStats,
    EmployerCount,
    NormalizedSkillFrequency,
)
from talent_scout.schemas.brief import (
    DEFAULT_ADZUNA_ATTRIBUTION,
    INSUFFICIENT_DISCLOSED_SALARY_TEXT,
    EvidenceReference,
    HiringRecommendations,
    MarketInsight,
    RunNotes,
    SearchExpansion,
    TalentMarketBrief,
)
from talent_scout.schemas.posting import PostingRecord
from talent_scout.schemas.search import SearchPlan
from talent_scout.schemas.skills import PostingSkillExtraction
from talent_scout.schemas.state import create_initial_state


class _UnregisteredMockModel(BaseModel):
    label: str


def _sample_state_models() -> tuple[
    SearchPlan,
    PostingRecord,
    PostingSkillExtraction,
    DemandStats,
    CompensationStats,
    TalentMarketBrief,
]:
    plan = SearchPlan(
        primary_query="Data Analyst",
        title_variants=["BI Analyst"],
        country_code="in",
        location_filter="Bangalore",
        max_days_old=30,
        target_posting_count=50,
        results_per_page=50,
    )
    posting = PostingRecord(
        posting_id="p-101",
        source="adzuna",
        retrieval_key="r0_q0_p1",
        title="Data Analyst",
        company="Acme Analytics",
        location_display="Bangalore, India",
        description="SQL, Python, Power BI",
        salary_min=800000.0,
        salary_max=1200000.0,
        salary_is_predicted=False,
        inferred_currency="INR",
        salary_period="annual",
        redirect_url="https://www.adzuna.in/details/101",
    )
    skill = PostingSkillExtraction(
        posting_id="p-101",
        raw_skills=["SQL", "Python"],
        extraction_status="ok",
    )
    demand = DemandStats(
        api_total_count=100,
        raw_retrieved_count=1,
        analysed_postings_count=1,
        top_employers=[EmployerCount(employer="Acme Analytics", posting_count=1, share_pct=100.0)],
    )
    comp = CompensationStats(
        reporting_currency="INR",
        salary_period="annual",
        total_postings_analysed=1,
        salary_available_count=1,
        disclosed_salary_count=1,
        median_salary=1000000.0,
        salary_basis_note="1 disclosed closed annual range.",
    )
    brief = TalentMarketBrief(
        role="Data Analyst",
        location="Bangalore",
        generated_at=datetime(2026, 12, 13, 0, 0, tzinfo=timezone.utc),
        analysis_mode="degraded_sparse",
        overall_confidence="LOW",
        summary="One posting retrieved for Data Analyst in Bangalore. Limited sample size.",
        demand_and_volume=demand,
        compensation=comp,
        skills=[
            NormalizedSkillFrequency(
                skill_name="SQL",
                merged_variants=["sql"],
                posting_count=1,
                posting_share_pct=100.0,
            )
        ],
        soft_skills=[],
        insights=[
            MarketInsight(
                finding="SQL appears in the analysed posting.",
                confidence="LOW",
                supporting_postings_count=1,
                evidence_references=[
                    EvidenceReference(
                        posting_id="p-101",
                        title="Data Analyst",
                        company="Acme Analytics",
                        redirect_url="https://www.adzuna.in/details/101",
                    )
                ],
            )
        ],
        recommendations=HiringRecommendations(
            suggested_job_title="Data Analyst",
            recommended_salary_band=INSUFFICIENT_DISCLOSED_SALARY_TEXT,
            skills_to_emphasize=["SQL"],
        ),
        hiring_outlook="COMPETITIVE",
        hiring_outlook_justification="Limited evidence across 1 analysed posting (LOW confidence).",
        run_notes=RunNotes(
            postings_analysed_summary="Analysed 1 posting.",
            search_expansions=[
                SearchExpansion(
                    attempt=0,
                    query="Data Analyst",
                    location_filter="Bangalore",
                    results_returned=1,
                )
            ],
            data_source_attribution=DEFAULT_ADZUNA_ATTRIBUTION,
        ),
    )
    return plan, posting, skill, demand, comp, brief


def test_allowlist_scope_and_roundtrip_preserve_exact_pydantic_types(caplog: object) -> None:
    """All AgentState Pydantic models round-trip cleanly with zero unregistered-type warnings."""
    assert ALLOWED_CHECKPOINT_MSGPACK_MODULES == (
        ("talent_scout.schemas.search", "SearchPlan"),
        ("talent_scout.schemas.posting", "PostingRecord"),
        ("talent_scout.schemas.skills", "PostingSkillExtraction"),
        ("talent_scout.schemas.analytics", "DemandStats"),
        ("talent_scout.schemas.analytics", "CompensationStats"),
        ("talent_scout.schemas.brief", "TalentMarketBrief"),
    )

    serializer = build_checkpoint_serializer()
    assert isinstance(serializer, JsonPlusSerializer)

    plan, posting, skill, demand, comp, brief = _sample_state_models()

    with caplog.at_level(logging.WARNING, logger="langgraph.checkpoint.serde.jsonplus"):
        for model in (plan, posting, skill, demand, comp, brief):
            encoded = serializer.dumps_typed(model)
            decoded = serializer.loads_typed(encoded)
            assert type(decoded) is type(model)
            assert decoded == model

        # Unregistered models remain blocked (degraded to dict) by the narrow allowlist.
        blocked_encoded = serializer.dumps_typed(_UnregisteredMockModel(label="blocked"))
        blocked_decoded = serializer.loads_typed(blocked_encoded)
        assert isinstance(blocked_decoded, dict)

    unregistered_warnings = [
        rec.getMessage()
        for rec in caplog.records
        if "Deserializing unregistered type" in rec.getMessage()
    ]
    assert unregistered_warnings == []


def test_compile_graph_uses_allowlisted_checkpointer_and_preserves_custom_checkpointer() -> None:
    """Default checkpointer uses allowlisted serializer while custom checkpointer injection remains intact."""
    compiled_default = compile_graph()
    assert isinstance(compiled_default.checkpointer, MemorySaver)
    assert isinstance(compiled_default.checkpointer.serde, JsonPlusSerializer)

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
        thread_id="serde-custom-check",
    )
    custom_tuple = custom_saver.get_tuple(build_thread_config("serde-custom-check"))
    assert custom_tuple is not None
    assert custom_tuple.checkpoint["channel_values"]["role"] == "Engineer"
    assert custom_saver.get_tuple(build_thread_config("serde-thread-a")) is None

    plan, posting, skill, demand, comp, brief = _sample_state_models()

    invoke_with_thread(
        compiled_default,
        create_initial_state(
            {
                "role": "Data Analyst",
                "location": "Bangalore",
                "is_request_clear": True,
                "is_sufficient_postings": True,
                "search_plan": plan,
                "raw_retrieval_batches": {"r0_q0_p1": [posting]},
                "raw_postings": [posting],
                "deduped_postings": [posting],
                "filtered_postings": [posting],
                "extracted_posting_skills": [skill],
                "demand_stats": demand,
                "compensation_stats": comp,
                "market_brief": brief,
            }
        ),
        thread_id="serde-thread-a",
    )
    invoke_with_thread(
        compiled_default,
        create_initial_state(
            {
                "role": "Software Engineer",
                "location": "Austin, TX",
                "is_request_clear": True,
                "is_sufficient_postings": True,
            }
        ),
        thread_id="serde-thread-b",
    )

    direct_saver = build_memory_checkpointer()
    assert isinstance(direct_saver.serde, JsonPlusSerializer)

    snap_a = get_thread_state(compiled_default, thread_id="serde-thread-a")
    snap_b = get_thread_state(compiled_default, thread_id="serde-thread-b")

    assert type(snap_a.values["search_plan"]) is SearchPlan
    assert type(snap_a.values["filtered_postings"][0]) is PostingRecord
    assert type(snap_a.values["extracted_posting_skills"][0]) is PostingSkillExtraction
    assert type(snap_a.values["market_brief"]) is TalentMarketBrief
    assert type(snap_a.values["market_brief"].demand_and_volume) is DemandStats
    assert type(snap_a.values["market_brief"].compensation) is CompensationStats
    assert isinstance(snap_a.values["demand_stats"], dict)
    assert isinstance(snap_a.values["compensation_stats"], dict)
    assert snap_a.values["search_plan"].country_code == "in"
    assert snap_b.values["role"] == "Software Engineer"
    assert type(snap_b.values["search_plan"]) is SearchPlan
    assert snap_b.values["search_plan"].country_code == "us"
    assert snap_b.values["filtered_postings"] == []

    # Verify DemandStats and CompensationStats also round-trip when stored directly at an interrupted checkpoint
    paused_compiled = compile_graph()
    invoke_with_thread(
        paused_compiled,
        create_initial_state(
            {
                "raw_request": {"role": "Engineer", "location": "Texas"},
                "demand_stats": demand,
                "compensation_stats": comp,
            }
        ),
        thread_id="serde-paused-analytics",
    )
    paused_snap = get_thread_state(paused_compiled, thread_id="serde-paused-analytics")
    assert paused_snap.next == ("clarification",)
    assert type(paused_snap.values["demand_stats"]) is DemandStats
    assert type(paused_snap.values["compensation_stats"]) is CompensationStats


def test_strict_msgpack_subprocess_preserves_pydantic_models_without_warnings() -> None:
    """Fresh Python process with LANGGRAPH_STRICT_MSGPACK=true preserves checkpointed models cleanly."""
    repo_root = Path(__file__).resolve().parents[2]
    src_dir = repo_root / "src"
    env = dict(os.environ)
    env["LANGGRAPH_STRICT_MSGPACK"] = "true"
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{src_dir}{os.pathsep}{existing_pp}" if existing_pp else str(src_dir)

    script = """
import logging
from talent_scout.graph import compile_graph, get_thread_state, invoke_with_thread, resume_clarification
from talent_scout.schemas.analytics import CompensationStats, DemandStats
from talent_scout.schemas.brief import TalentMarketBrief
from talent_scout.schemas.posting import PostingRecord
from talent_scout.schemas.search import SearchPlan
from talent_scout.schemas.skills import PostingSkillExtraction
from talent_scout.schemas.state import create_initial_state

records = []
class CaptureHandler(logging.Handler):
    def emit(self, record):
        records.append(record.getMessage())

logger = logging.getLogger("langgraph.checkpoint.serde.jsonplus")
logger.setLevel(logging.WARNING)
logger.addHandler(CaptureHandler())

def mock_fetcher(state):
    return {
        "current_stage": "job_fetcher",
        "api_total_count": 25,
        "api_requests_made": 1,
        "raw_retrieval_batches": {
            "r0_q0_p1": [
                PostingRecord(
                    posting_id=f"p-{i}",
                    source="adzuna",
                    retrieval_key="r0_q0_p1",
                    title="Data Analyst",
                    company=f"Company {i}",
                    location_display="Bangalore",
                    description="SQL, Python, Power BI",
                    salary_min=800000.0 + i * 10000,
                    salary_max=1100000.0 + i * 10000,
                    salary_is_predicted=False,
                    inferred_currency="INR",
                    salary_period="annual",
                    redirect_url=f"https://www.adzuna.in/details/{i}",
                )
                for i in range(12)
            ]
        },
    }

def mock_skill_extractor(state):
    postings = state["filtered_postings"]
    return {
        "current_stage": "skill_extractor",
        "extracted_posting_skills": [
            PostingSkillExtraction(
                posting_id=p.posting_id,
                raw_skills=["SQL", "Python"],
                extraction_status="ok",
            )
            for p in postings
        ],
    }

compiled = compile_graph(job_fetcher=mock_fetcher, skill_extractor=mock_skill_extractor)
tid = "strict-msgpack-e2e"
invoke_with_thread(compiled, create_initial_state({"raw_request": {"role": "Analyst", "location": "India", "currency": "INR"}}), thread_id=tid)
res = resume_clarification(compiled, ["Data Analyst", "Bangalore", "Mid"], thread_id=tid)
snap = get_thread_state(compiled, thread_id=tid)

assert res["run_status"] == "completed"
assert type(snap.values["search_plan"]) is SearchPlan
assert type(snap.values["filtered_postings"][0]) is PostingRecord
assert type(snap.values["extracted_posting_skills"][0]) is PostingSkillExtraction
assert type(snap.values["market_brief"]) is TalentMarketBrief
assert type(snap.values["market_brief"].demand_and_volume) is DemandStats
assert type(snap.values["market_brief"].compensation) is CompensationStats
assert not any("Blocked deserialization" in m or "unregistered type" in m for m in records), records
print("STRICT_MSGPACK_OK")
"""
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(repo_root),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"stderr:\n{proc.stderr}\nstdout:\n{proc.stdout}"
    assert "STRICT_MSGPACK_OK" in proc.stdout
