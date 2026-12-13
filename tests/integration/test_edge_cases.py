"""Phase 7 edge-case integration and robustness tests (Tasks 57-63)."""

from __future__ import annotations

import json
from typing import Any

from talent_scout.prompts.brief_synthesis import MarketSummaryOutput
from talent_scout.schemas.skills import BatchSkillExtraction, PostingSkillExtraction
from talent_scout.services.batching import DEFAULT_EXTRACTION_BATCH_SIZE, MAX_UNBATCHED_POSTINGS
from talent_scout.services.evidence import assert_brief_evidence_integrity
from talent_scout.services.runner import TalentMarketScoutRunner
from talent_scout.services.skill_normalization import (
    count_normalized_skills,
    merge_skill_extraction_batches,
)


class _SummaryStubLLM:
    def __init__(self, text: str) -> None:
        self._text = text

    def with_structured_output(self, schema: Any, *, include_raw: bool = False) -> Any:
        assert schema is MarketSummaryOutput
        assert include_raw is True
        text = self._text

        class _Runnable:
            def invoke(self, _messages: list[Any]) -> dict[str, Any]:
                return {
                    "raw": None,
                    "parsed": MarketSummaryOutput(summary=text),
                    "parsing_error": None,
                }

        return _Runnable()


# ---------------------------------------------------------------------------
# Task 57 — More Than 200 Postings
# ---------------------------------------------------------------------------


def test_task57_end_to_end_over_200_postings_batched_extraction_merging_and_analytics() -> None:
    assert MAX_UNBATCHED_POSTINGS == 200
    assert DEFAULT_EXTRACTION_BATCH_SIZE == 50

    unique_count = 251  # 5 full batches of 50 + 1 partial batch of 1
    base_postings = [
        {
            "posting_id": f"bulk-{i:03d}",
            "source": "adzuna",
            "title": f"Data Analyst #{i}",
            "company": f"Employer {(i % 25) + 1}",
            "location_display": "Bengaluru, India",
            "description": "Python, SQL, and Power BI required.",
            "description_truncated": i <= 50,  # 50/251 truncated (~19.92%)
            "salary_min": 800000 + (i % 10) * 50000,
            "salary_max": 1200000 + (i % 10) * 50000,
            "salary_is_predicted": False,
            "inferred_currency": "INR",
            "salary_period": "annual",
            "redirect_url": f"https://www.adzuna.in/details/bulk-{i:03d}",
            "created_at": "2026-12-10T10:00:00+00:00",
        }
        for i in range(1, unique_count + 1)
    ]
    # Include 5 duplicates to confirm dedup + no duplicate IDs enter batching.
    raw_with_dups = [*base_postings, *base_postings[:5]]

    batch_sizes_seen: list[int] = []

    class _BatchTrackingSkillLLM:
        def with_structured_output(self, schema: Any, *, include_raw: bool = False) -> Any:
            assert schema is BatchSkillExtraction
            assert include_raw is True

            class _Runnable:
                def invoke(self, messages: list[Any]) -> dict[str, Any]:
                    rows = json.loads(messages[1].content.split(":\n", 1)[1])
                    batch_sizes_seen.append(len(rows))
                    items: list[PostingSkillExtraction] = []
                    for row in rows:
                        idx = int(row["posting_id"].split("-")[1])
                        # Vary variants across batches + ensure partial final batch (#251) contributes.
                        skills = ["SQL", "python3" if idx > 200 else "Python"]
                        if idx % 2 == 0 or idx == 251:
                            skills.append("powerbi" if idx > 150 else "Power BI")
                        items.append(
                            PostingSkillExtraction(
                                posting_id=row["posting_id"],
                                raw_skills=skills,
                                extraction_status="ok",
                            )
                        )
                    return {
                        "raw": None,
                        "parsed": BatchSkillExtraction(items=items),
                        "parsing_error": None,
                    }

            return _Runnable()

    def _mock_fetcher(_state: Any) -> dict[str, object]:
        return {
            "current_stage": "job_fetcher",
            "api_total_count": 256,
            "api_requests_made": 1,  # bounded retrieval preserved (D-04)
            "raw_retrieval_batches": {"r0_bulk": raw_with_dups},
        }

    runner = TalentMarketScoutRunner(
        job_fetcher=_mock_fetcher,
        skill_extractor_llm=_BatchTrackingSkillLLM(),
        brief_generator_llm=_SummaryStubLLM(
            "Analysis across 251 unique Data Analyst postings in Bengaluru highlights strong SQL and Python demand. "
            "Employer-disclosed INR closed-range compensation shows consistent market bands across employers."
        ),
    )

    result = runner.start_run(
        thread_id="task57-over-200",
        raw_request={"role": "Data Analyst", "location": "Bengaluru", "currency": "INR"},
    )
    assert result.interrupted is False
    assert result.market_brief is not None

    state = result.state
    assert state["api_requests_made"] == 1
    assert state["duplicates_removed_count"] == 5
    assert state["batch_mode_required"] is True
    assert state["skill_batches_total"] == 6
    assert state["skill_batches_completed"] == 6
    assert batch_sizes_seen == [50, 50, 50, 50, 50, 1]

    extracted_ids = [item.posting_id for item in state["extracted_posting_skills"]]
    assert len(extracted_ids) == 251
    assert len(set(extracted_ids)) == 251

    brief = result.market_brief
    assert brief.demand_and_volume.analysed_postings_count == 251
    assert brief.demand_and_volume.duplicates_removed_count == 5
    assert state["truncated_description_count"] == 50
    assert abs(float(state["truncated_description_pct"]) - round(50 / 251 * 100.0, 2)) < 0.05

    skills_by_name = {s.skill_name: s for s in brief.skills}
    assert skills_by_name["SQL"].posting_count == 251
    assert skills_by_name["Python"].posting_count == 251
    assert skills_by_name["Python"].merged_variants == ["Python", "python3"]
    # Even indices in 1..250 (125 postings) + #251 (partial final batch) = 126
    assert skills_by_name["Power BI"].posting_count == 126
    assert skills_by_name["Power BI"].merged_variants == ["Power BI", "powerbi"]

    assert brief.compensation.disclosed_salary_count == 251
    assert brief.compensation.median_salary is not None
    assert brief.overall_confidence == "HIGH"
    assert_brief_evidence_integrity(
        brief,
        state["filtered_postings"],
        verified_disclosed_salary_count=brief.compensation.disclosed_salary_count,
    )

    # Batch order independence: reversed batch processing merges identically.
    batches = [
        [
            PostingSkillExtraction(
                posting_id=f"bulk-{i:03d}",
                raw_skills=["SQL", "python3" if i > 200 else "Python"],
                extraction_status="ok",
            )
            for i in range(start, min(start + 50, unique_count + 1))
        ]
        for start in range(1, unique_count + 1, 50)
    ]
    forward_merged, _ = merge_skill_extraction_batches(batches)
    reversed_merged, _ = merge_skill_extraction_batches(list(reversed(batches)))
    forward_norm = count_normalized_skills(forward_merged, total_postings_analysed=unique_count)
    reversed_norm = count_normalized_skills(reversed_merged, total_postings_analysed=unique_count)
    assert forward_norm.skills == reversed_norm.skills
    assert forward_norm.variant_merges == reversed_norm.variant_merges
