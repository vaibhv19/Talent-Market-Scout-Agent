"""Offline unit tests for Task 43 D-09 hierarchies and search_broadener_node."""

from __future__ import annotations

from talent_scout.graph import route_after_search_broadener
from talent_scout.nodes import search_broadener_node
from talent_scout.schemas import PostingRecord, SearchPlan, create_initial_state
from talent_scout.services import (
    EssentialConstraints,
    lookup_expanded_location,
    lookup_parent_discipline,
    lookup_safe_synonyms,
    query_signature,
    select_next_broadening_step,
)


def _plan(**overrides: object) -> SearchPlan:
    base: dict[str, object] = {
        "primary_query": "rust developer",
        "title_variants": ["Rust Developer"],
        "country_code": "in",
        "location_filter": "Indore",
        "max_days_old": 14,
        "seniority_filter": "Senior",
        "target_posting_count": 50,
        "results_per_page": 50,
        "broadening_attempt": 0,
        "broadening_strategy": None,
    }
    base.update(overrides)
    return SearchPlan(**base)


def test_d09_location_synonym_and_parent_role_lookups() -> None:
    assert lookup_expanded_location("Bangalore", country_code="in") == "Karnataka"
    assert lookup_expanded_location("Indore", country_code="in") == "Madhya Pradesh"
    assert lookup_expanded_location("Austin, TX", country_code="us") == "Texas"
    assert lookup_expanded_location("London", country_code="gb") == "Greater London"
    # Never crosses into a different country endpoint.
    assert lookup_expanded_location("Austin, TX", country_code="in") is None

    assert "bi analyst" in lookup_safe_synonyms("data analyst")
    assert lookup_parent_discipline("rust developer") == "systems engineer"
    assert lookup_parent_discipline("data analyst") == "business analyst"


def test_retry1_and_retry2_execute_in_strict_order_and_never_skip() -> None:
    # Stage 1: relaxes recency + optional filters first, preserving exact location & country.
    state_r0 = create_initial_state(
        {
            "role": "Rust Developer",
            "location": "Indore",
            "effective_role": "Rust Developer",
            "effective_location": "Indore",
            "retry_count": 0,
            "search_plan": _plan(),
        }
    )
    out_r1 = search_broadener_node(state_r0)
    assert out_r1["retry_count"] == 1
    plan_r1 = out_r1["search_plan"]
    assert isinstance(plan_r1, SearchPlan)
    assert plan_r1.broadening_attempt == 1
    assert plan_r1.location_filter == "Indore"
    assert plan_r1.country_code == "in"
    assert plan_r1.max_days_old is None
    assert plan_r1.seniority_filter is None
    assert out_r1["broadening_history"][0]["attempt"] == 1
    assert route_after_search_broadener({**state_r0, **out_r1}) == "job_fetcher"  # type: ignore[arg-type]

    # Stage 2: expands location within same country and/or uses parent discipline.
    state_r1 = create_initial_state(
        {
            "role": "Rust Developer",
            "location": "Indore",
            "effective_role": "Rust Developer",
            "effective_location": "Indore",
            "retry_count": 1,
            "search_plan": plan_r1,
            "search_queries_executed": [
                {
                    "retrieval_key": "r0_q0_p1",
                    "query": "rust developer",
                    "country_code": "in",
                    "location_filter": "Indore",
                    "page": 1,
                    "retry_count": 0,
                    "results_returned": 0,
                    "outcome": "zero_results",
                }
            ],
        }
    )
    out_r2 = search_broadener_node(state_r1)
    assert out_r2["retry_count"] == 2
    plan_r2 = out_r2["search_plan"]
    assert isinstance(plan_r2, SearchPlan)
    assert plan_r2.broadening_attempt == 2
    assert plan_r2.location_filter == "Madhya Pradesh"
    assert plan_r2.country_code == "in"
    assert plan_r2.primary_query == "systems engineer"
    assert out_r2["broadening_history"][0]["attempt"] == 2

    # Hard cap: retry_count == 2 halts without attempting a 3rd retry.
    state_r2 = create_initial_state(
        {
            "retry_count": 2,
            "search_plan": plan_r2,
            "filtered_postings": [],
        }
    )
    out_stop = search_broadener_node(state_r2)
    assert "retry_count" not in out_stop
    assert out_stop["degraded_mode"] is True
    assert out_stop["analysis_mode"] == "degraded_zero"
    assert route_after_search_broadener({**state_r2, **out_stop}) == "brief_generator"  # type: ignore[arg-type]


def test_unavailable_retry1_never_skips_to_retry2() -> None:
    candidate = select_next_broadening_step(
        0,
        current_query="niche custom title",
        current_location="Indore",
        current_max_days_old=None,
        has_optional_qualifiers=False,
        base_role_query="niche custom title",
        safe_synonyms=(),
        expanded_location="Madhya Pradesh",  # Retry 2 option present, must NOT substitute Retry 1
        parent_discipline_query="systems engineer",
        executed_query_signatures={
            query_signature(primary_query="niche custom title", location_filter="Indore", max_days_old=None)
        },
        constraints=EssentialConstraints(),
    )
    assert candidate is None


def test_essential_constraints_block_forbidden_expansions_and_preserve_locked_work_mode() -> None:
    # Location locked -> Retry 2 may broaden role only, never location.
    loc_locked = select_next_broadening_step(
        1,
        current_query="rust developer",
        current_location="Indore",
        current_max_days_old=None,
        expanded_location="Madhya Pradesh",
        parent_discipline_query="systems engineer",
        executed_query_signatures={
            query_signature(primary_query="rust developer", location_filter="Indore", max_days_old=None)
        },
        constraints=EssentialConstraints(lock_location=True, lock_exact_tech_or_role=False),
    )
    assert loc_locked is not None
    assert loc_locked.location_filter == "Indore"
    assert loc_locked.primary_query == "systems engineer"

    # Both location and role/tech locked -> Retry 1 (with no synonyms/recency) stops cleanly.
    state_locked = create_initial_state(
        {
            "role": "Rust Developer",
            "location": "Indore",
            "effective_role": "Rust Developer",
            "effective_location": "Indore",
            "work_mode": "remote",
            "additional_requirements": "Strictly Indore only, must require Rust, remote-only required.",
            "retry_count": 0,
            "search_plan": _plan(max_days_old=None, seniority_filter=None, work_mode_filter="remote"),
            "filtered_postings": [PostingRecord(posting_id="1", title="Rust Developer")],
        }
    )
    out = search_broadener_node(state_locked)
    assert "retry_count" not in out
    assert out["degraded_mode"] is True
    assert out["analysis_mode"] == "degraded_sparse"
    assert route_after_search_broadener({**state_locked, **out}) == "skill_extractor"  # type: ignore[arg-type]


def test_duplicate_query_signature_never_repeated() -> None:
    executed = {
        query_signature(primary_query="data analyst", location_filter="Bangalore", max_days_old=None),
        query_signature(primary_query="bi analyst", location_filter="Bangalore", max_days_old=None),
    }
    candidate = select_next_broadening_step(
        0,
        current_query="data analyst",
        current_location="Bangalore",
        current_max_days_old=None,
        safe_synonyms=("bi analyst", "business intelligence analyst"),
        executed_query_signatures=executed,
        constraints=EssentialConstraints(),
    )
    assert candidate is not None
    assert candidate.step_number == 1
    assert candidate.primary_query == "business intelligence analyst"


def test_task58_niche_role_and_small_city_hierarchy_without_speculative_substitution() -> None:
    from talent_scout.nodes.search_planner import search_planner_node
    from talent_scout.services.location_resolver import (
        LocationResolutionError,
        resolve_location_and_country,
    )

    assert lookup_expanded_location("Kochi", country_code="in") == "Kerala"
    assert lookup_expanded_location("Bhopal", country_code="in") == "Madhya Pradesh"
    assert lookup_expanded_location("Waterloo", country_code="ca") == "Ontario"
    assert lookup_safe_synonyms("Embedded Rust Firmware Engineer") == (
        "rust systems engineer",
        "embedded systems engineer",
    )
    assert lookup_parent_discipline("Embedded Rust Firmware Engineer") == "embedded systems engineer"

    # Highly specialized title with NO curated synonym and NO parent discipline.
    assert lookup_safe_synonyms("Quantum Cryogenic Hardware Specialist") == ()
    assert lookup_parent_discipline("Quantum Cryogenic Hardware Specialist") is None

    state_no_synonym = create_initial_state(
        {
            "role": "Quantum Cryogenic Hardware Specialist",
            "location": "Bhopal",
            "effective_role": "Quantum Cryogenic Hardware Specialist",
            "effective_location": "Bhopal",
            "retry_count": 0,
            "search_plan": _plan(
                primary_query="quantum cryogenic hardware specialist",
                title_variants=["Quantum Cryogenic Hardware Specialist"],
                location_filter="Bhopal",
                max_days_old=None,
                seniority_filter=None,
            ),
            "filtered_postings": [PostingRecord(posting_id="bh-1", title="Quantum Cryogenic Hardware Specialist")],
        }
    )
    out_stop = search_broadener_node(state_no_synonym)
    assert "retry_count" not in out_stop
    assert out_stop["degraded_mode"] is True
    assert out_stop["analysis_mode"] == "degraded_sparse"
    assert "No valid, non-duplicate" in str(out_stop["insufficiency_reason"])

    # Unlisted/unresolvable small location fails safely pre-request.
    try:
        resolve_location_and_country("Malgudi")
        raise AssertionError("Expected LocationResolutionError for unlisted location")
    except LocationResolutionError as exc:
        assert "Unable to reliably resolve" in str(exc)

    planner_err = search_planner_node(
        create_initial_state(
            {
                "role": "Embedded Rust Firmware Engineer",
                "location": "Malgudi",
                "effective_role": "Embedded Rust Firmware Engineer",
                "effective_location": "Malgudi",
                "is_request_clear": True,
            }
        )
    )
    assert planner_err["is_fatal_error"] is True
    assert planner_err["run_status"] == "failed"
