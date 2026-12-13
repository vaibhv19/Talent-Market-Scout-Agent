"""Deterministic skill normalization, batch merging, and once-per-posting counting (Task 46).

Implements ``docs/NORMALIZATION_RULES.md`` §3 & §5 (`FR-15`, `Decision D-03 Option A`):
- Curated ``EXACT_SKILL_ALIASES``, ``FOLDED_SKILL_ALIASES``, ``AMBIGUOUS_SKILL_TOKENS``,
  and ``GENERIC_SOFT_SKILL_ALIASES`` dictionaries with SemVer versioning and module-load
  pairwise literal + separator-folded disjointness assertions.
- Quarantine of ambiguous short tokens (e.g., ``tf``, ``ts``, ``pm``, ``pg``, bare ``go``).
- Anti-false-merge separation (e.g., ``Java`` vs ``JavaScript``, ``React`` vs ``React Native``,
  ``C`` vs ``C++`` vs ``C#``, ``SQL`` vs ``PostgreSQL``).
- Strict separation of generic soft skills (``Decision D-03 Option A``) into ``soft_skills``.
- Batch merging and duplicate-posting-ID rejection before once-per-posting aggregation.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
import re
from typing import Literal

from pydantic import BaseModel

from talent_scout.schemas.analytics import NormalizedSkillFrequency
from talent_scout.schemas.skills import PostingSkillExtraction, SkillExtractionStatus

SKILL_ALIAS_MAP_VERSION: str = "1.0.0-proposed"

SkillCategory = Literal["technical", "soft", "ambiguous", "empty"]

EXACT_SKILL_ALIASES: dict[str, str] = {
    "sql": "SQL",
    "structured query language": "SQL",
    "structured query language (sql)": "SQL",
    "python": "Python",
    "py": "Python",
    "python3": "Python",
    "python 3": "Python",
    "power bi": "Power BI",
    "ms power bi": "Power BI",
    "power-bi": "Power BI",
    "power_bi": "Power BI",
    "node.js": "Node.js",
    "node js": "Node.js",
    "vue.js": "Vue.js",
    ".net": ".NET",
    "dotnet": ".NET",
    "k8s": "Kubernetes",
    "kubernetes": "Kubernetes",
    "postgres": "PostgreSQL",
    "postgresql": "PostgreSQL",
    "aws": "AWS",
    "amazon web services": "AWS",
    "gcp": "Google Cloud Platform",
    "google cloud": "Google Cloud Platform",
    "google cloud platform": "Google Cloud Platform",
    "azure": "Microsoft Azure",
    "microsoft azure": "Microsoft Azure",
    "ms azure": "Microsoft Azure",
    "excel": "Microsoft Excel",
    "ms excel": "Microsoft Excel",
    "microsoft excel": "Microsoft Excel",
    "react.js": "React",
    "react js": "React",
    "react": "React",
    "react native": "React Native",
    "java": "Java",
    "javascript": "JavaScript",
    "js": "JavaScript",
    "typescript": "TypeScript",
    "c": "C",
    "c++": "C++",
    "c#": "C#",
    "f#": "F#",
    "golang": "Go",
    "go lang": "Go",
    "scikit-learn": "scikit-learn",
    "scikit learn": "scikit-learn",
    "sklearn": "scikit-learn",
    "ci/cd": "CI/CD",
    "ci-cd": "CI/CD",
    "bi": "Business Intelligence",
    "business intelligence": "Business Intelligence",
    "ml": "Machine Learning",
    "machine learning": "Machine Learning",
    "nlp": "Natural Language Processing",
    "natural language processing": "Natural Language Processing",
    "ai": "Artificial Intelligence",
    "artificial intelligence": "Artificial Intelligence",
    "genai": "Generative AI",
    "gen ai": "Generative AI",
    "generative ai": "Generative AI",
    "llm": "Large Language Models",
    "llms": "Large Language Models",
    "large language models": "Large Language Models",
}

# Secondary separator-folded lookup (strictly disjoint from EXACT_SKILL_ALIASES)
FOLDED_SKILL_ALIASES: dict[str, str] = {
    "powerbi": "Power BI",
    "mspowerbi": "Power BI",
    "nodejs": "Node.js",
    "vuejs": "Vue.js",
    "reactjs": "React",
    "reactnative": "React Native",
    "scikitlearn": "scikit-learn",
    "cicd": "CI/CD",
    "generativeai": "Generative AI",
}

# Ambiguous short terms quarantined rather than guessed
AMBIGUOUS_SKILL_TOKENS: dict[str, str] = {
    "tf": "Ambiguous abbreviation 'TF' (Terraform vs. TensorFlow); quarantined from canonical counts.",
    "ts": "Ambiguous abbreviation 'TS' (TypeScript vs. Time Series); quarantined from canonical counts.",
    "pm": "Ambiguous abbreviation 'PM' (Product vs. Project vs. Program Management); quarantined from canonical counts.",
    "pg": "Ambiguous abbreviation 'PG' (PostgreSQL vs. non-technical acronyms); quarantined from canonical counts.",
    "go": "Ambiguous bare token 'Go' (English verb vs. Go programming language; prefer explicit 'Golang' unless disambiguated).",
}

# Generic soft skills separated from technical skills (Decision D-03 Option A)
GENERIC_SOFT_SKILL_ALIASES: dict[str, str] = {
    "communication": "Communication",
    "communication skills": "Communication",
    "comms": "Communication",
    "stakeholder comms": "Communication",
    "stakeholder communication": "Communication",
    "teamwork": "Teamwork",
    "collaboration": "Teamwork",
    "problem solving": "Problem Solving",
    "problem-solving": "Problem Solving",
    "analytical skills": "Analytical Skills",
    "time management": "Time Management",
    "leadership": "Leadership",
}


def _fold_collision_key(token: str) -> str | None:
    """Produce separator-folded key only for safe multi-char, symbol-free tokens."""
    if len(token) <= 1 or "+" in token or "#" in token or token.startswith("."):
        return None
    return re.sub(r"[\s\-_.]+", "", token.lower())


FOLDED_AMBIGUOUS_TOKENS: dict[str, str] = {
    folded: msg
    for tok, msg in AMBIGUOUS_SKILL_TOKENS.items()
    if (folded := _fold_collision_key(tok)) is not None
}

FOLDED_SOFT_SKILL_ALIASES: dict[str, str] = {
    folded: canon
    for tok, canon in GENERIC_SOFT_SKILL_ALIASES.items()
    if (folded := _fold_collision_key(tok)) is not None
}

# Disjointness invariant: pairwise literal AND separator-folded checks across all 4 dictionaries
_exact_keys = set(EXACT_SKILL_ALIASES)
_folded_tech_keys = set(FOLDED_SKILL_ALIASES)
_ambig_keys = set(AMBIGUOUS_SKILL_TOKENS)
_soft_keys = set(GENERIC_SOFT_SKILL_ALIASES)

for _fk in _folded_tech_keys:
    assert _fold_collision_key(_fk) == _fk, (
        f"Invalid folded alias key in FOLDED_SKILL_ALIASES: {_fk!r}"
    )

# All 6 pairwise literal disjointness checks across the 4 dictionaries
assert _exact_keys.isdisjoint(_folded_tech_keys)
assert _exact_keys.isdisjoint(_ambig_keys)
assert _exact_keys.isdisjoint(_soft_keys)
assert _folded_tech_keys.isdisjoint(_ambig_keys)
assert _folded_tech_keys.isdisjoint(_soft_keys)
assert _ambig_keys.isdisjoint(_soft_keys)

# Cross-tier canonical agreement check: if an exact key folds into FOLDED_SKILL_ALIASES, targets match
for _ek, _e_canon in EXACT_SKILL_ALIASES.items():
    _ek_folded = _fold_collision_key(_ek)
    if _ek_folded is not None and _ek_folded in FOLDED_SKILL_ALIASES:
        assert FOLDED_SKILL_ALIASES[_ek_folded] == _e_canon, (
            f"Canonical mismatch between EXACT ({_ek!r}->{_e_canon!r}) "
            f"and FOLDED ({_ek_folded!r}->{FOLDED_SKILL_ALIASES[_ek_folded]!r})"
        )

# Separator-folded collision checks across technical vs ambiguous/soft buckets
_folded_exact = {f for k in _exact_keys if (f := _fold_collision_key(k)) is not None}
_all_folded_tech = _folded_exact | _folded_tech_keys
_folded_ambig = set(FOLDED_AMBIGUOUS_TOKENS)
_folded_soft = set(FOLDED_SOFT_SKILL_ALIASES)

assert _all_folded_tech.isdisjoint(_folded_ambig)
assert _all_folded_tech.isdisjoint(_folded_soft)
assert _folded_ambig.isdisjoint(_folded_soft)

# Language versions safe to fold to parent language
VERSION_FAMILY_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"^python\s*3(?:\.\d+)*$", re.IGNORECASE), "Python"),
    (re.compile(r"^java\s*(?:8|11|17|21|\d+)(?:\.\d+)*$", re.IGNORECASE), "Java"),
]

_STATUS_PRIORITY: dict[SkillExtractionStatus, int] = {
    "failed": 0,
    "empty_description": 1,
    "partial": 2,
    "ok": 3,
}


@dataclass(frozen=True)
class SkillNormalizationResult:
    """Complete deterministic output of per-posting normalization and frequency aggregation."""

    skill_normalization_version: str
    skills: list[NormalizedSkillFrequency]
    soft_skills: list[NormalizedSkillFrequency]
    variant_merges: dict[str, list[str]]
    warnings: list[str]


def _clean_raw_skill_token(raw_skill: str) -> str:
    collapsed = re.sub(r"\s+", " ", raw_skill.strip())
    # Strip leading bullet/list markers & whitespace without breaking leading '.NET'
    cleaned = re.sub(r"^[•\-–—,:;\s]+", "", collapsed)
    # Remove trailing sentence period(s) and trailing separator punctuation
    cleaned = re.sub(r"[,;•\.]+$", "", cleaned).strip()
    # Unwrap matched outer brackets/quotes while keeping balanced inner parens like '(SQL)'
    while len(cleaned) >= 2 and (
        (cleaned[0] == "(" and cleaned[-1] == ")")
        or (cleaned[0] == "[" and cleaned[-1] == "]")
        or (cleaned[0] == "{" and cleaned[-1] == "}")
        or (cleaned[0] == '"' and cleaned[-1] == '"')
        or (cleaned[0] == "'" and cleaned[-1] == "'")
    ):
        cleaned = cleaned[1:-1].strip()
    return re.sub(r"[,;•\.]+$", "", cleaned).strip()


def _fold_skill_key(cleaned: str) -> str | None:
    """Produce separator-folded key using shared collision helper."""
    return _fold_collision_key(cleaned)


def classify_skill_mention(
    raw_skill: str,
) -> tuple[str | None, SkillCategory, str | None]:
    """Map one raw skill mention to ``(canonical_name_or_none, category, warning_or_none)``.

    Ambiguity and soft-skill checks run across BOTH exact and folded keys before technical lookup.
    """
    if not isinstance(raw_skill, str):
        return None, "empty", "Ignored non-string skill mention."

    cleaned = _clean_raw_skill_token(raw_skill)
    if not cleaned:
        return None, "empty", None

    exact_key = cleaned.lower()
    folded_key = _fold_skill_key(cleaned)

    if exact_key in AMBIGUOUS_SKILL_TOKENS:
        return None, "ambiguous", AMBIGUOUS_SKILL_TOKENS[exact_key]
    if folded_key is not None and folded_key in FOLDED_AMBIGUOUS_TOKENS:
        return None, "ambiguous", FOLDED_AMBIGUOUS_TOKENS[folded_key]

    if exact_key in GENERIC_SOFT_SKILL_ALIASES:
        return GENERIC_SOFT_SKILL_ALIASES[exact_key], "soft", None
    if folded_key is not None and folded_key in FOLDED_SOFT_SKILL_ALIASES:
        return FOLDED_SOFT_SKILL_ALIASES[folded_key], "soft", None

    if exact_key in EXACT_SKILL_ALIASES:
        return EXACT_SKILL_ALIASES[exact_key], "technical", None

    if folded_key is not None and folded_key in FOLDED_SKILL_ALIASES:
        return FOLDED_SKILL_ALIASES[folded_key], "technical", None

    for pattern, canonical in VERSION_FAMILY_PATTERNS:
        if pattern.match(cleaned):
            return canonical, "technical", None

    # Preserve cleaned casing for unrecognized long-tail technologies (e.g., LangGraph)
    return cleaned, "technical", None


def _coerce_extraction_item(
    entry: PostingSkillExtraction | Mapping[str, object] | tuple[str, Sequence[str]],
) -> PostingSkillExtraction:
    if isinstance(entry, PostingSkillExtraction):
        return entry
    if isinstance(entry, Mapping):
        return PostingSkillExtraction(
            posting_id=str(entry.get("posting_id", "")),
            raw_skills=list(entry.get("raw_skills") or ()),  # type: ignore[arg-type]
            extraction_status=entry.get("extraction_status", "ok"),  # type: ignore[arg-type]
            extraction_warning=entry.get("extraction_warning"),  # type: ignore[arg-type]
        )
    if isinstance(entry, tuple) and len(entry) == 2:
        posting_id, raw_skills = entry
        return PostingSkillExtraction(
            posting_id=str(posting_id),
            raw_skills=list(raw_skills),
            extraction_status="ok",
        )
    raise TypeError(f"Unsupported skill extraction entry type {type(entry).__name__}.")


def merge_skill_extraction_batches(
    batches: Sequence[Sequence[PostingSkillExtraction | Mapping[str, object] | tuple[str, Sequence[str]]]],
    *,
    valid_posting_ids: set[str] | None = None,
) -> tuple[list[PostingSkillExtraction], list[str]]:
    """Merge extracted items across multiple batches into one record per unique ``posting_id``.

    When duplicate records exist for a ``posting_id`` (for instance across batches or replay):
    - Raw skills are unioned in arrival order without duplicates.
    - Status resolves to the stronger non-empty status (``ok > partial > empty_description > failed``)
      while clearing stale failure warnings on upgrades.
    - Out-of-scope ``posting_id``s (not in ``valid_posting_ids``) are ignored with a warning.
    """
    merged_by_id: dict[str, PostingSkillExtraction] = {}
    warnings: list[str] = []
    duplicate_warned: set[str] = set()

    for batch in batches:
        for raw_entry in batch:
            item = _coerce_extraction_item(raw_entry)
            pid = item.posting_id.strip()
            if valid_posting_ids is not None and pid not in valid_posting_ids:
                warnings.append(
                    f"{pid}: Ignored skill extraction for posting_id outside filtered_postings."
                )
                continue

            if pid not in merged_by_id:
                merged_by_id[pid] = item
                continue

            if pid not in duplicate_warned:
                duplicate_warned.add(pid)
                warnings.append(
                    f"{pid}: Merged duplicate cross-batch extraction records before aggregation."
                )

            existing = merged_by_id[pid]
            combined_skills = list(dict.fromkeys([*existing.raw_skills, *item.raw_skills]))
            existing_rank = _STATUS_PRIORITY.get(existing.extraction_status, 0)
            incoming_rank = _STATUS_PRIORITY.get(item.extraction_status, 0)
            if incoming_rank >= existing_rank:
                chosen_status = item.extraction_status
                chosen_warning = item.extraction_warning
            else:
                chosen_status = existing.extraction_status
                chosen_warning = existing.extraction_warning
            if combined_skills and chosen_status == "empty_description":
                chosen_status = "partial"
                chosen_warning = None

            merged_by_id[pid] = PostingSkillExtraction(
                posting_id=pid,
                raw_skills=combined_skills,
                extraction_status=chosen_status,
                extraction_warning=chosen_warning,
            )

    return list(merged_by_id.values()), warnings


def _build_skill_frequency_list(
    skill_to_postings: dict[str, set[str]],
    skill_to_variants: dict[str, set[str]],
    total_postings_analysed: int,
) -> list[NormalizedSkillFrequency]:
    results: list[NormalizedSkillFrequency] = []
    for canonical, p_ids in sorted(
        skill_to_postings.items(),
        key=lambda item: (-len(item[1]), item[0].lower()),
    ):
        p_count = len(p_ids)
        if p_count > total_postings_analysed:
            raise ValueError(
                f"Skill count invariant violated for {canonical!r}: "
                f"{p_count} > {total_postings_analysed}"
            )
        share_pct = (
            round((p_count / total_postings_analysed) * 100.0, 2)
            if total_postings_analysed > 0
            else 0.0
        )
        results.append(
            NormalizedSkillFrequency(
                skill_name=canonical,
                merged_variants=sorted(skill_to_variants[canonical]),
                posting_count=p_count,
                posting_share_pct=share_pct,
            )
        )
    return results


def count_normalized_skills(
    posting_extractions: Iterable[
        PostingSkillExtraction | Mapping[str, object] | tuple[str, Sequence[str]]
    ],
    total_postings_analysed: int,
    *,
    valid_posting_ids: set[str] | None = None,
    reject_duplicate_posting_ids: bool = True,
) -> SkillNormalizationResult:
    """Count each canonical skill at most once per unique ``posting_id`` (``FR-15``).

    Args:
        posting_extractions: Extracted per-posting skill records (tuples, mappings, or models).
        total_postings_analysed: Exact count of unique filtered postings (``len(filtered_postings)``).
        valid_posting_ids: Optional set of allowed ``posting_id`` values from ``filtered_postings``.
        reject_duplicate_posting_ids: When ``True`` (default), raises ``ValueError`` if two
            records share the same ``posting_id`` so callers merge batches via
            :func:`merge_skill_extraction_batches` before aggregation. When ``False``, merges
            duplicate records deterministically in arrival order with a warning.
    """
    if total_postings_analysed < 0:
        raise ValueError("total_postings_analysed must be >= 0")

    tech_to_postings: dict[str, set[str]] = {}
    soft_to_postings: dict[str, set[str]] = {}
    tech_to_variants: dict[str, set[str]] = {}
    soft_to_variants: dict[str, set[str]] = {}
    warnings: list[str] = []

    merged_raw_by_posting: dict[str, list[str]] = {}
    merged_seen_raw_by_posting: dict[str, set[str]] = {}
    duplicate_posting_warned: set[str] = set()

    for entry in posting_extractions:
        if isinstance(entry, tuple) and len(entry) == 2:
            raw_pid, raw_skills_seq = entry
            posting_id = raw_pid if isinstance(raw_pid, str) else ""
        elif isinstance(entry, BaseModel):
            posting_id = str(getattr(entry, "posting_id", ""))
            raw_skills_seq = list(getattr(entry, "raw_skills", ()))
        elif isinstance(entry, Mapping):
            raw_pid = entry.get("posting_id", "")
            posting_id = raw_pid if isinstance(raw_pid, str) else ""
            raw_skills_val = entry.get("raw_skills")
            raw_skills_seq = list(raw_skills_val) if isinstance(raw_skills_val, Sequence) and not isinstance(raw_skills_val, (str, bytes)) else []
        else:
            raise TypeError(f"Unsupported skill extraction entry type {type(entry).__name__}.")

        if not isinstance(posting_id, str) or not posting_id.strip():
            warnings.append("Skipped skill extraction entry with empty or invalid posting_id.")
            continue

        posting_id = posting_id.strip()
        if valid_posting_ids is not None and posting_id not in valid_posting_ids:
            warnings.append(
                f"{posting_id}: Ignored skill extraction for posting_id outside filtered_postings."
            )
            continue

        if posting_id in merged_raw_by_posting:
            if reject_duplicate_posting_ids:
                raise ValueError(
                    f"Duplicate posting_id {posting_id!r} passed to count_normalized_skills; "
                    "merge extraction batches before aggregation."
                )
            if posting_id not in duplicate_posting_warned:
                duplicate_posting_warned.add(posting_id)
                warnings.append(
                    f"{posting_id}: Duplicate skill extraction records merged before once-per-posting counting."
                )
        else:
            merged_raw_by_posting[posting_id] = []
            merged_seen_raw_by_posting[posting_id] = set()

        for raw_skill in raw_skills_seq:
            if not isinstance(raw_skill, str):
                merged_raw_by_posting[posting_id].append(raw_skill)  # type: ignore[arg-type]
                continue
            stripped = raw_skill.strip()
            if stripped not in merged_seen_raw_by_posting[posting_id]:
                merged_seen_raw_by_posting[posting_id].add(stripped)
                merged_raw_by_posting[posting_id].append(raw_skill)

    if len(merged_raw_by_posting) > total_postings_analysed:
        raise ValueError(
            f"Unique skill-extracted postings ({len(merged_raw_by_posting)}) exceed "
            f"total_postings_analysed ({total_postings_analysed})."
        )

    for posting_id, merged_raw_skills in merged_raw_by_posting.items():
        posting_tech_set: set[str] = set()
        posting_soft_set: set[str] = set()

        for raw_skill in merged_raw_skills:
            canonical, category, warning = classify_skill_mention(raw_skill)
            if warning:
                warnings.append(f"{posting_id}: {warning}")
            if canonical is None:
                continue
            raw_clean = raw_skill.strip()
            if category == "soft":
                posting_soft_set.add(canonical)
                soft_to_variants.setdefault(canonical, set()).add(raw_clean)
            elif category == "technical":
                posting_tech_set.add(canonical)
                tech_to_variants.setdefault(canonical, set()).add(raw_clean)

        for canonical in posting_tech_set:
            tech_to_postings.setdefault(canonical, set()).add(posting_id)
        for canonical in posting_soft_set:
            soft_to_postings.setdefault(canonical, set()).add(posting_id)

    technical_skills = _build_skill_frequency_list(
        tech_to_postings, tech_to_variants, total_postings_analysed
    )
    soft_skills = _build_skill_frequency_list(
        soft_to_postings, soft_to_variants, total_postings_analysed
    )
    variant_merges = {
        k: sorted(v) for k, v in sorted({**tech_to_variants, **soft_to_variants}.items())
    }

    return SkillNormalizationResult(
        skill_normalization_version=SKILL_ALIAS_MAP_VERSION,
        skills=technical_skills,
        soft_skills=soft_skills,
        variant_merges=variant_merges,
        warnings=warnings,
    )
