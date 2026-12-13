"""Unit tests for Task 46 skill normalization, batch merging, and once-per-posting counting."""

from __future__ import annotations

import pytest

from talent_scout.schemas.skills import PostingSkillExtraction
from talent_scout.services.skill_normalization import (
    AMBIGUOUS_SKILL_TOKENS,
    EXACT_SKILL_ALIASES,
    FOLDED_AMBIGUOUS_TOKENS,
    FOLDED_SKILL_ALIASES,
    FOLDED_SOFT_SKILL_ALIASES,
    GENERIC_SOFT_SKILL_ALIASES,
    SKILL_ALIAS_MAP_VERSION,
    classify_skill_mention,
    count_normalized_skills,
    merge_skill_extraction_batches,
)


def test_alias_dictionaries_are_pairwise_and_folded_disjoint() -> None:
    exact_keys = set(EXACT_SKILL_ALIASES)
    folded_keys = set(FOLDED_SKILL_ALIASES)
    ambig_keys = set(AMBIGUOUS_SKILL_TOKENS)
    soft_keys = set(GENERIC_SOFT_SKILL_ALIASES)

    assert exact_keys.isdisjoint(folded_keys)
    assert exact_keys.isdisjoint(ambig_keys)
    assert exact_keys.isdisjoint(soft_keys)
    assert folded_keys.isdisjoint(ambig_keys)
    assert folded_keys.isdisjoint(soft_keys)
    assert ambig_keys.isdisjoint(soft_keys)

    assert set(FOLDED_AMBIGUOUS_TOKENS).isdisjoint(folded_keys)
    assert set(FOLDED_SOFT_SKILL_ALIASES).isdisjoint(folded_keys)
    assert SKILL_ALIAS_MAP_VERSION == "1.0.0-proposed"


def test_normalization_merges_spelling_variants_and_preserves_symbol_tokens() -> None:
    assert classify_skill_mention("PowerBI") == ("Power BI", "technical", None)
    assert classify_skill_mention("power-bi") == ("Power BI", "technical", None)
    assert classify_skill_mention("power_bi") == ("Power BI", "technical", None)
    assert classify_skill_mention("• (Python 3.11).") == ("Python", "technical", None)
    assert classify_skill_mention("Structured Query Language (SQL)") == ("SQL", "technical", None)
    assert classify_skill_mention("Java 17") == ("Java", "technical", None)
    assert classify_skill_mention("k8s") == ("Kubernetes", "technical", None)
    assert classify_skill_mention(".NET") == (".NET", "technical", None)
    assert classify_skill_mention("C++") == ("C++", "technical", None)
    assert classify_skill_mention("C#") == ("C#", "technical", None)
    assert classify_skill_mention("F#") == ("F#", "technical", None)
    assert classify_skill_mention("LangGraph") == ("LangGraph", "technical", None)


def test_anti_false_merge_boundaries_remain_distinct() -> None:
    assert classify_skill_mention("Java")[0] == "Java"
    assert classify_skill_mention("JavaScript")[0] == "JavaScript"
    assert classify_skill_mention("React")[0] == "React"
    assert classify_skill_mention("React Native")[0] == "React Native"
    assert classify_skill_mention("C")[0] == "C"
    assert classify_skill_mention("C++")[0] == "C++"
    assert classify_skill_mention("C#")[0] == "C#"
    assert classify_skill_mention("SQL")[0] == "SQL"
    assert classify_skill_mention("PostgreSQL")[0] == "PostgreSQL"


def test_ambiguous_tokens_and_folded_forms_are_quarantined() -> None:
    for token in ("TF", "TS", "PM", "PG", "Go", "T.F.", "p.m."):
        canon, cat, warning = classify_skill_mention(token)
        assert canon is None
        assert cat == "ambiguous"
        assert warning is not None


def test_d03_separates_generic_soft_skills_from_technical_rankings() -> None:
    extractions = [
        PostingSkillExtraction(
            posting_id="p-1",
            raw_skills=["Python", "Communication", "Stakeholder Comms", "Problem-Solving"],
            extraction_status="ok",
        ),
        PostingSkillExtraction(
            posting_id="p-2",
            raw_skills=["SQL", "Collaboration", "Leadership", "TF"],
            extraction_status="ok",
        ),
    ]

    result = count_normalized_skills(extractions, total_postings_analysed=2)

    tech_names = [item.skill_name for item in result.skills]
    soft_names = [item.skill_name for item in result.soft_skills]
    assert set(tech_names) == {"Python", "SQL"}
    assert set(soft_names) == {"Communication", "Problem Solving", "Teamwork", "Leadership"}
    comm = next(item for item in result.soft_skills if item.skill_name == "Communication")
    assert comm.posting_count == 1
    assert comm.merged_variants == ["Communication", "Stakeholder Comms"]
    assert len(result.warnings) == 1  # TF quarantined


def test_once_per_posting_counting_and_variant_preservation() -> None:
    extractions = [
        ("p-1", ["SQL", "Structured Query Language", "power bi", "PowerBI", "MS Power BI"]),
        ("p-2", ["sql", "Python3", "py"]),
        ("p-3", ["Python"]),
    ]

    result = count_normalized_skills(extractions, total_postings_analysed=3)

    by_name = {item.skill_name: item for item in result.skills}
    assert by_name["SQL"].posting_count == 2
    assert by_name["SQL"].posting_share_pct == pytest.approx(66.67, abs=0.01)
    assert by_name["SQL"].merged_variants == ["SQL", "Structured Query Language", "sql"]
    assert by_name["Power BI"].posting_count == 1
    assert by_name["Power BI"].merged_variants == ["MS Power BI", "PowerBI", "power bi"]
    assert by_name["Python"].posting_count == 2
    assert all(item.posting_count <= 3 for item in result.skills)


def test_rejects_duplicate_posting_ids_unless_batches_merged_first() -> None:
    dup_batch_1 = [
        PostingSkillExtraction(
            posting_id="p-1",
            raw_skills=["SQL"],
            extraction_status="failed",
            extraction_warning="timeout",
        ),
        PostingSkillExtraction(
            posting_id="p-2",
            raw_skills=["Python"],
            extraction_status="ok",
        ),
    ]
    dup_batch_2 = [
        PostingSkillExtraction(
            posting_id="p-1",
            raw_skills=["PowerBI", "SQL"],
            extraction_status="ok",
        ),
        PostingSkillExtraction(
            posting_id="p-outside",
            raw_skills=["Excel"],
            extraction_status="ok",
        ),
    ]

    with pytest.raises(ValueError, match="Duplicate posting_id 'p-1'"):
        count_normalized_skills([*dup_batch_1, dup_batch_2[0]], total_postings_analysed=2)

    merged, merge_warnings = merge_skill_extraction_batches(
        [dup_batch_1, dup_batch_2],
        valid_posting_ids={"p-1", "p-2"},
    )
    assert [m.posting_id for m in merged] == ["p-1", "p-2"]
    assert merged[0].extraction_status == "ok"
    assert merged[0].extraction_warning is None
    assert merged[0].raw_skills == ["SQL", "PowerBI"]
    assert len(merge_warnings) == 2

    result = count_normalized_skills(merged, total_postings_analysed=2)
    by_name = {item.skill_name: item for item in result.skills}
    assert by_name["SQL"].posting_count == 1
    assert by_name["Power BI"].posting_count == 1
    assert by_name["Python"].posting_count == 1


def test_enforces_posting_count_upper_bound_and_zero_postings() -> None:
    empty = count_normalized_skills([], total_postings_analysed=0)
    assert empty.skills == []
    assert empty.soft_skills == []
    assert empty.variant_merges == {}

    with pytest.raises(ValueError, match="exceed"):
        count_normalized_skills(
            [("p-1", ["SQL"]), ("p-2", ["Python"])],
            total_postings_analysed=1,
        )


def test_task64_non_string_punctuation_nested_brackets_dup_merge_and_empty_promotion() -> None:
    # Non-string, blank/punctuation-only, and nested bracket stripping
    assert classify_skill_mention(123) == (None, "empty", "Ignored non-string skill mention.")  # type: ignore[arg-type]
    assert classify_skill_mention("   ") == (None, "empty", None)
    assert classify_skill_mention("---") == (None, "empty", None)
    assert classify_skill_mention("••") == (None, "empty", None)
    assert classify_skill_mention("[(SQL)]") == ("SQL", "technical", None)
    assert classify_skill_mention('("Power BI")') == ("Power BI", "technical", None)
    assert classify_skill_mention("['Python']") == ("Python", "technical", None)

    # reject_duplicate_posting_ids=False merges duplicate records on arrival with warning
    merged_res = count_normalized_skills(
        [
            ("p-1", ["SQL", "---", 42]),  # type: ignore[list-item]
            ("p-1", ["Python"]),
        ],
        total_postings_analysed=1,
        reject_duplicate_posting_ids=False,
    )
    assert {s.skill_name: s.posting_count for s in merged_res.skills} == {"Python": 1, "SQL": 1}
    assert any("Duplicate skill extraction records merged" in w for w in merged_res.warnings)
    assert any("Ignored non-string skill mention" in w for w in merged_res.warnings)

    # empty_description with non-empty merged raw_skills promotes to partial
    promoted, _ = merge_skill_extraction_batches(
        [
            [
                PostingSkillExtraction(
                    posting_id="p-empty",
                    raw_skills=[],
                    extraction_status="empty_description",
                    extraction_warning="No description",
                )
            ],
            [
                PostingSkillExtraction(
                    posting_id="p-empty",
                    raw_skills=["SQL"],
                    extraction_status="empty_description",
                )
            ],
        ]
    )
    assert len(promoted) == 1
    assert promoted[0].extraction_status == "partial"
    assert promoted[0].extraction_warning is None

