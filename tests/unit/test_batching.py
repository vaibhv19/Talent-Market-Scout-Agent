"""Offline unit tests for Task 44 deterministic >200-posting batching."""

from __future__ import annotations

import pytest

from talent_scout.nodes import post_filter_node
from talent_scout.schemas import PostingRecord, create_initial_state
from talent_scout.services import (
    DEFAULT_EXTRACTION_BATCH_SIZE,
    MAX_UNBATCHED_POSTINGS,
    requires_batching,
    route_extraction_mode,
    split_postings_into_batches,
)


def _synthetic_postings(count: int) -> list[PostingRecord]:
    return [
        PostingRecord(
            posting_id=f"post-{i:04d}",
            title=f"Data Analyst {i}",
            location_display="Bangalore",
        )
        for i in range(count)
    ]


def test_requires_batching_boundaries_and_validation() -> None:
    assert MAX_UNBATCHED_POSTINGS == 200
    assert DEFAULT_EXTRACTION_BATCH_SIZE == 50

    assert requires_batching(0) is False
    assert requires_batching(1) is False
    assert requires_batching(200) is False
    assert requires_batching(201) is True

    with pytest.raises(TypeError):
        requires_batching(True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        requires_batching(-1)


def test_split_postings_handles_zero_small_exact_200_and_over_200() -> None:
    empty_plan = split_postings_into_batches([])
    assert empty_plan.total_postings == 0
    assert empty_plan.batch_mode_required is False
    assert empty_plan.total_batches == 0
    assert empty_plan.batches == ()

    small = _synthetic_postings(15)
    small_plan = split_postings_into_batches(small)
    assert small_plan.batch_mode_required is False
    assert small_plan.total_batches == 1
    assert [p.posting_id for p in small_plan.batches[0].postings] == [p.posting_id for p in small]

    exact_200 = _synthetic_postings(200)
    exact_plan = split_postings_into_batches(exact_200)
    assert exact_plan.batch_mode_required is False
    assert exact_plan.total_batches == 1
    assert len(exact_plan.batches[0].postings) == 200

    single_1 = _synthetic_postings(1)
    single_plan = split_postings_into_batches(single_1)
    assert single_plan.batch_mode_required is False
    assert single_plan.total_batches == 1
    assert [p.posting_id for p in single_plan.batches[0].postings] == ["post-0000"]

    below_199 = _synthetic_postings(199)
    plan_199 = split_postings_into_batches(below_199)
    assert plan_199.batch_mode_required is False
    assert plan_199.total_batches == 1
    assert len(plan_199.batches[0].postings) == 199

    over_201 = _synthetic_postings(201)
    over_plan = split_postings_into_batches(over_201, batch_size=50)
    assert over_plan.batch_mode_required is True
    assert over_plan.total_batches == 5
    assert [len(b.postings) for b in over_plan.batches] == [50, 50, 50, 50, 1]
    reconstructed = [p.posting_id for b in over_plan.batches for p in b.postings]
    assert reconstructed == [p.posting_id for p in over_201]
    assert len(set(reconstructed)) == 201

    complete_250 = _synthetic_postings(250)
    plan_250 = split_postings_into_batches(complete_250, batch_size=50)
    assert plan_250.batch_mode_required is True
    assert plan_250.total_batches == 5
    assert [len(b.postings) for b in plan_250.batches] == [50, 50, 50, 50, 50]
    assert [p.posting_id for b in plan_250.batches for p in b.postings] == [
        p.posting_id for p in complete_250
    ]

    large_455 = _synthetic_postings(455)
    large_plan = split_postings_into_batches(large_455, batch_size=100)
    assert large_plan.batch_mode_required is True
    assert large_plan.total_batches == 5
    assert [len(b.postings) for b in large_plan.batches] == [100, 100, 100, 100, 55]
    assert [p.posting_id for b in large_plan.batches for p in b.postings] == [
        p.posting_id for p in large_455
    ]


def test_split_postings_rejects_invalid_inputs_and_preserves_batch_ids() -> None:
    with pytest.raises(TypeError):
        split_postings_into_batches("not-a-list")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        split_postings_into_batches([], batch_size=0)
    with pytest.raises(ValueError):
        split_postings_into_batches([], batch_size=201)
    with pytest.raises(ValueError):
        split_postings_into_batches([], batch_size=True)  # type: ignore[arg-type]


def test_route_extraction_mode_and_post_filter_batch_counts() -> None:
    assert route_extraction_mode(create_initial_state({"analysis_mode": "degraded_zero"})) == "skip"
    assert route_extraction_mode(create_initial_state({"filtered_postings": []})) == "skip"
    assert route_extraction_mode(
        create_initial_state({"filtered_postings": _synthetic_postings(44)})
    ) == "single"
    assert route_extraction_mode(
        create_initial_state({"filtered_postings": _synthetic_postings(205)})
    ) == "batched"

    postings_205 = _synthetic_postings(205)
    updates = post_filter_node(
        create_initial_state(
            {
                "role": "Data Analyst",
                "location": "Bangalore",
                "effective_role": "Data Analyst",
                "effective_location": "Bangalore",
                "raw_retrieval_batches": {"r0_q0_p1": postings_205},
                "api_requests_made": 1,
            }
        )
    )
    assert updates["batch_mode_required"] is True
    assert updates["skill_batches_total"] == 5
