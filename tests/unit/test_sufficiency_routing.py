"""Offline unit and routing tests for Task 42 sufficiency evaluation & routing."""

from __future__ import annotations

from langgraph.graph import END
import pytest

from talent_scout.graph import route_after_post_filter
from talent_scout.nodes import post_filter_node
from talent_scout.schemas import PostingRecord, create_initial_state
from talent_scout.services import (
    MAX_BROADENING_RETRIES,
    SUFFICIENCY_MIN_POSTINGS,
    assess_postings_sufficiency,
    evaluate_sufficiency,
)


def test_evaluate_sufficiency_threshold_boundary_and_validation() -> None:
    assert SUFFICIENCY_MIN_POSTINGS == 10
    assert MAX_BROADENING_RETRIES == 2

    assert evaluate_sufficiency(0) is False
    assert evaluate_sufficiency(9) is False
    assert evaluate_sufficiency(10) is True
    assert evaluate_sufficiency(44) is True

    with pytest.raises(TypeError):
        evaluate_sufficiency(True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        evaluate_sufficiency(-1)


def test_assess_postings_sufficiency_ignores_api_count_and_covers_all_modes() -> None:
    # 5 relevant postings fails even when api_total_count=634.
    insufficient = assess_postings_sufficiency(
        filtered_count=5,
        retry_count=0,
        api_total_count=634,
    )
    assert insufficient.is_sufficient is False
    assert insufficient.next_action == "broaden"
    assert insufficient.analysis_mode is None
    assert insufficient.degraded_mode is False
    assert "634" in (insufficient.insufficiency_reason or "")

    # >= 10 passes regardless of retry_count.
    sufficient = assess_postings_sufficiency(filtered_count=10, retry_count=1, api_total_count=50)
    assert sufficient.is_sufficient is True
    assert sufficient.next_action == "analyse"
    assert sufficient.analysis_mode == "normal"
    assert sufficient.degraded_mode is False
    assert sufficient.insufficiency_reason is None

    # Exhausted sparse (1..9) vs exhausted zero (0).
    sparse = assess_postings_sufficiency(filtered_count=4, retry_count=2)
    assert sparse.next_action == "degraded_sparse"
    assert sparse.analysis_mode == "degraded_sparse"
    assert sparse.degraded_mode is True

    zero = assess_postings_sufficiency(filtered_count=0, retry_count=2)
    assert zero.next_action == "degraded_zero"
    assert zero.analysis_mode == "degraded_zero"
    assert zero.degraded_mode is True

    # Early broadening stop (can_broaden=False at retry_count=0) enters degraded immediately.
    early_sparse = assess_postings_sufficiency(filtered_count=3, retry_count=0, can_broaden=False)
    assert early_sparse.next_action == "degraded_sparse"
    assert early_sparse.degraded_mode is True


def test_duplicate_heavy_batch_does_not_falsely_pass_sufficiency() -> None:
    duplicate_records = [
        PostingRecord(
            posting_id=f"dup-{i // 2}",  # 8 unique IDs across 15 records -> 7 duplicates
            title="Data Analyst",
            company=f"Company {i // 2}",
            location_display="Bangalore",
        )
        for i in range(15)
    ]
    state = create_initial_state(
        {
            "role": "Data Analyst",
            "location": "Bangalore",
            "effective_role": "Data Analyst",
            "effective_location": "Bangalore",
            "raw_retrieval_batches": {"r0_q0_p1": duplicate_records},
            "api_requests_made": 1,
            "api_total_count": 634,
            "retry_count": 0,
        }
    )

    updates = post_filter_node(state)

    assert len(updates["raw_postings"]) == 15
    assert updates["duplicates_removed_count"] == 7
    assert len(updates["filtered_postings"]) == 8
    assert updates["is_sufficient_postings"] is False
    assert route_after_post_filter({**state, **updates}) == "search_broadener"  # type: ignore[arg-type]


def test_route_after_post_filter_covers_all_destinations_and_defensive_errors() -> None:
    assert (
        route_after_post_filter(
            create_initial_state({"is_sufficient_postings": True, "retry_count": 0})
        )
        == "skill_extractor"
    )
    assert (
        route_after_post_filter(
            create_initial_state({"is_sufficient_postings": False, "retry_count": 0})
        )
        == "search_broadener"
    )
    assert (
        route_after_post_filter(
            create_initial_state({"is_sufficient_postings": False, "retry_count": 1})
        )
        == "search_broadener"
    )
    assert (
        route_after_post_filter(
            create_initial_state(
                {
                    "is_sufficient_postings": False,
                    "retry_count": 2,
                    "filtered_postings": [{"posting_id": "1", "title": "Role"}],
                }
            )
        )
        == "skill_extractor"
    )
    assert (
        route_after_post_filter(
            create_initial_state(
                {
                    "is_sufficient_postings": False,
                    "retry_count": 2,
                    "filtered_postings": [],
                }
            )
        )
        == "brief_generator"
    )
    # Early-stopped broadening (degraded_mode=True) bypasses further broadening even when retry_count < 2.
    assert (
        route_after_post_filter(
            create_initial_state(
                {
                    "is_sufficient_postings": False,
                    "retry_count": 0,
                    "degraded_mode": True,
                    "filtered_postings": [{"posting_id": "1", "title": "Role"}],
                }
            )
        )
        == "skill_extractor"
    )
    assert route_after_post_filter(create_initial_state({"is_fatal_error": True})) == END

    with pytest.raises(TypeError):
        route_after_post_filter("invalid")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        route_after_post_filter({"is_sufficient_postings": "yes"})  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        route_after_post_filter(
            {"is_sufficient_postings": False, "retry_count": True}  # type: ignore[arg-type]
        )
    with pytest.raises(TypeError):
        route_after_post_filter(
            {
                "is_sufficient_postings": False,
                "retry_count": 2,
                "filtered_postings": "not-a-list",
            }  # type: ignore[arg-type]
        )


def test_task64_assess_sufficiency_invalid_retry_and_early_stop_zero() -> None:
    with pytest.raises(ValueError, match="retry_count"):
        assess_postings_sufficiency(filtered_count=5, retry_count=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="retry_count"):
        assess_postings_sufficiency(filtered_count=5, retry_count=-1)

    early_zero = assess_postings_sufficiency(filtered_count=0, retry_count=0, can_broaden=False)
    assert early_zero.is_sufficient is False
    assert early_zero.next_action == "degraded_zero"
    assert early_zero.analysis_mode == "degraded_zero"
    assert early_zero.degraded_mode is True
    assert "early broadening stop" in (early_zero.insufficiency_reason or "")

