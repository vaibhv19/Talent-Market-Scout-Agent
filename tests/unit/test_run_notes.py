"""Unit tests for Task 54 transparent Section H Run Notes builder."""

from __future__ import annotations

from talent_scout.schemas.analytics import CompensationStats, DemandStats
from talent_scout.schemas.state import create_initial_state
from talent_scout.services.run_notes import build_run_notes


def test_run_notes_preserves_clarification_history_and_separates_system_assumptions() -> None:
    state = create_initial_state(
        {
            "clarification_questions": [
                "Which specific role should I focus on?",
                "Which city or metro in Texas?",
            ],
            "clarification_answers": {
                "Which specific role should I focus on?": "Software Engineer",
                "Which city or metro in Texas?": "Not sure",
            },
            "clarification_round_count": 1,
            "clarification_assumptions": [
                "Kept Texas statewide scope because location reply 'Not sure' did not narrow city."
            ],
            "search_queries_executed": [
                {
                    "retrieval_key": "r0",
                    "query": "Software Engineer",
                    "country_code": "us",
                    "location_filter": "Texas",
                    "retry_count": 0,
                    "results_returned": 4,
                },
                {
                    "retrieval_key": "r1",
                    "query": "Software Developer",
                    "country_code": "us",
                    "location_filter": "Texas",
                    "retry_count": 1,
                    "results_returned": 18,
                },
            ],
            "broadening_history": [
                {
                    "attempt": 1,
                    "strategy": "safe_role_synonym",
                    "previous_query": "Software Engineer",
                    "new_query": "Software Developer",
                    "previous_location": "Texas",
                    "new_location": "Texas",
                    "reason": "insufficient_postings",
                }
            ],
            "search_plan": {"country_code": "us"},
            "data_limitations": ["High Adzuna predicted salary share in US market."],
        }
    )

    notes = build_run_notes(
        state,
        demand=DemandStats(
            api_total_count=1200,
            raw_retrieved_count=22,
            duplicates_removed_count=2,
            irrelevant_removed_count=2,
            analysed_postings_count=18,
            missing_company_count=1,
        ),
        compensation=CompensationStats(
            total_postings_analysed=18,
            salary_available_count=18,
            disclosed_salary_count=2,
            predicted_salary_count=16,
            disclosure_pct=11.11,
            predicted_share_pct=88.89,
            salary_basis_note="Excluded 16 predicted record(s) under D-10.",
        ),
        truncated_description_pct=94.0,
        analysis_mode="normal",
    )

    assert notes.questions_asked == [
        "Which specific role should I focus on?",
        "Which city or metro in Texas?",
    ]
    assert notes.user_answers == {
        "Which specific role should I focus on?": "Software Engineer",
        "Which city or metro in Texas?": "Not sure",
    }
    assert any("[clarification_d07]" in a and "1 clarification round(s)" in a for a in notes.assumptions)
    assert any("[system_assumption]" in a and "Not sure" in a for a in notes.assumptions)
    assert any("[search_planner]" in a and "country='us'" in a for a in notes.assumptions)
    assert "API total count: 1200; fetched: 22; duplicates removed: 2; irrelevant removed: 2; analysed: 18." == notes.postings_analysed_summary
    assert len(notes.search_expansions) == 2
    assert notes.search_expansions[1].attempt == 1
    assert notes.search_expansions[1].strategy == "safe_role_synonym"
    assert any("94.0% >= 90.0%" in lim for lim in notes.data_limitations)
    assert any("Excluded 16 predicted" in lim for lim in notes.data_limitations)
    assert any("lacked identifiable employer names" in lim for lim in notes.data_limitations)
    assert "Adzuna" in notes.data_source_attribution


def test_run_notes_clear_request_and_degraded_zero_does_not_fabricate_qa_and_redacts_secrets() -> None:
    secret = "AIzaSecretLeakRunNotes987"
    state = create_initial_state(
        {
            "warnings": [f"Upstream warning with token={secret}"],
            "analysis_mode": "degraded_zero",
        }
    )
    notes = build_run_notes(
        state,
        demand=DemandStats(api_total_count=0, raw_retrieved_count=0, analysed_postings_count=0),
        compensation=CompensationStats(
            total_postings_analysed=0,
            salary_basis_note="Insufficient disclosed salary data",
        ),
        analysis_mode="degraded_zero",
    )

    assert notes.questions_asked == []
    assert notes.user_answers == {}
    assert any("degraded_zero" in lim for lim in notes.data_limitations)
    assert all(secret not in lim for lim in notes.data_limitations)


def test_run_notes_surfaces_and_redacts_plan_modifications() -> None:
    secret = "AdzunaKeyLeak555"
    state = create_initial_state(
        {
            "plan_modifications": [
                "max_days_old: None -> 30",
                f"primary_query: 'a' -> 'b' app_key={secret}",
            ]
        }
    )
    notes = build_run_notes(
        state,
        demand=DemandStats(api_total_count=0, raw_retrieved_count=0, analysed_postings_count=0),
        compensation=CompensationStats(
            total_postings_analysed=0,
            salary_basis_note="Insufficient disclosed salary data",
        ),
        analysis_mode="degraded_zero",
    )
    assert any("[plan_modification] max_days_old: None -> 30" == a for a in notes.assumptions)
    assert all(secret not in a for a in notes.assumptions)
    assert any("[REDACTED]" in a for a in notes.assumptions)
