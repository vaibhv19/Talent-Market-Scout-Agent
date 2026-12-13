"""Deterministic posting relevance filtering and essential constraints (Task 41, FR-10).

Aligned with ``docs/SEARCH_SUFFICIENCY_RULES.md`` §3.2 & §5:
- Extracts ``EssentialConstraints`` deterministically from ``additional_requirements``,
  ``work_mode``, and ``clarification_answers`` so non-negotiable user rules
  (exact location lock, exact tech/role lock, mandatory work mode) are enforced uniformly
  by both relevance filtering (Task 41) and bounded broadening (Task 43).
- Preserves original posting objects without mutation and records explainable per-posting
  removal reasons.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
import re

from talent_scout.schemas.request import WorkMode
from talent_scout.schemas.search import SearchPlan
from talent_scout.schemas.state import AgentState, PostingRecordState
from talent_scout.utils.helpers import get_record_field

_VALID_WORK_MODES: dict[str, WorkMode] = {
    "remote": "remote",
    "hybrid": "hybrid",
    "on-site": "on-site",
}

_TOKEN_RE = re.compile(r"[a-z0-9+#.-]+")

_LOCK_LOCATION_RE = re.compile(
    r"\b(?:strictly|only\s+in|exact\s+location|must\s+be\s+(?:located\s+)?in|do\s+not\s+expand\s+(?:outside|location)|no\s+location\s+expansion|in\s+[a-z]+\s+only)\b",
    flags=re.IGNORECASE,
)
_LOCK_TECH_ROLE_RE = re.compile(
    r"\b(?:strictly|must\s+(?:require|know|use|be)|exact\s+(?:role|title|stack|tech)|only\s+(?:rust|python|java|sql|golang|go|react|c\+\+|typescript|kotlin|scala)|no\s+alternative\s+(?:languages|roles|titles)|mandatory\s+(?:skill|tech|stack))\b",
    flags=re.IGNORECASE,
)
_LOCK_WORK_MODE_RE = re.compile(
    r"\b(?:remote[- ]only|strictly\s+remote|must\s+be\s+remote|hybrid[- ]only|strictly\s+hybrid|on[- ]?site[- ]only|strictly\s+on[- ]?site)\b",
    flags=re.IGNORECASE,
)

_KNOWN_REQUIRED_TECH_KEYWORDS: tuple[str, ...] = (
    "rust",
    "python",
    "sql",
    "java",
    "javascript",
    "typescript",
    "golang",
    "c++",
    "c#",
    "scala",
    "kotlin",
    "react",
    "angular",
    "kubernetes",
    "spark",
    "pyspark",
    "power bi",
    "tableau",
    "snowflake",
    "databricks",
    "aws",
    "azure",
    "gcp",
)

_STOPWORD_ROLE_TOKENS: frozenset[str] = frozenset(
    {
        "a",
        "an",
        "and",
        "the",
        "of",
        "for",
        "in",
        "to",
        "with",
        "or",
        "sr",
        "jr",
        "senior",
        "junior",
        "mid",
        "mid-level",
        "midlevel",
        "entry",
        "entry-level",
        "staff",
        "principal",
        "lead",
        "associate",
        "ii",
        "iii",
        "iv",
    }
)

_GENERIC_ROLE_HEAD_TOKENS: frozenset[str] = frozenset(
    {
        "engineer",
        "developer",
        "analyst",
        "scientist",
        "architect",
        "manager",
        "specialist",
        "consultant",
        "administrator",
        "designer",
        "director",
    }
)


@dataclass(frozen=True)
class EssentialConstraints:
    """Explicit non-negotiable user constraints preserved across filtering and broadening."""

    lock_location: bool = False
    lock_exact_tech_or_role: bool = False
    lock_work_mode: bool = False
    required_keywords: tuple[str, ...] = ()
    required_work_mode: WorkMode | None = None


@dataclass(frozen=True)
class FilteredOutPosting:
    """Traceable record explaining why one posting was excluded during filtering."""

    posting_id: str
    title: str
    reason_code: str
    explanation: str


@dataclass(frozen=True)
class FilteringResult:
    """Deterministic output of posting relevance filtering."""

    filtered_postings: list[PostingRecordState]
    irrelevant_removed_count: int
    removed_records: list[FilteredOutPosting] = field(default_factory=list)
    reason_counts: dict[str, int] = field(default_factory=dict)
    constraints: EssentialConstraints = field(default_factory=EssentialConstraints)


def _normalize_space(text: object) -> str:
    if not isinstance(text, str):
        return ""
    return " ".join(text.lower().split())


def _contains_whole_term(haystack: str, term: str) -> bool:
    escaped = re.escape(term.lower())
    pattern = rf"(?<![a-z0-9]){escaped}(?![a-z0-9])"
    return re.search(pattern, haystack.lower()) is not None


def _extract_location_tokens(location: str) -> list[str]:
    if not location:
        return []
    parts = [p.strip().lower() for p in re.split(r"[,/|]+", location) if p.strip()]
    tokens: list[str] = []
    for part in parts:
        cleaned = " ".join(part.split())
        if len(cleaned) >= 3 and cleaned not in tokens:
            tokens.append(cleaned)
    return tokens


def extract_essential_constraints(
    *,
    role: str = "",
    additional_requirements: str | None = None,
    work_mode: WorkMode | None = None,
    clarification_answers: Mapping[str, str] | None = None,
) -> EssentialConstraints:
    """Deterministically extract ``EssentialConstraints`` from request and clarification text."""
    text_chunks: list[str] = []
    if isinstance(additional_requirements, str) and additional_requirements.strip():
        text_chunks.append(additional_requirements.strip())
    if clarification_answers:
        for val in clarification_answers.values():
            if isinstance(val, str) and val.strip():
                text_chunks.append(val.strip())
    combined_notes = " ".join(text_chunks)

    lock_location = bool(combined_notes and _LOCK_LOCATION_RE.search(combined_notes))
    lock_exact_tech_or_role = bool(combined_notes and _LOCK_TECH_ROLE_RE.search(combined_notes))
    lock_work_mode = bool(combined_notes and _LOCK_WORK_MODE_RE.search(combined_notes))

    detected_work_mode: WorkMode | None = work_mode
    if lock_work_mode and detected_work_mode is None:
        lowered_notes = combined_notes.lower()
        if "remote" in lowered_notes:
            detected_work_mode = "remote"
        elif "hybrid" in lowered_notes:
            detected_work_mode = "hybrid"
        elif "on-site" in lowered_notes or "onsite" in lowered_notes or "on site" in lowered_notes:
            detected_work_mode = "on-site"

    required_keywords: list[str] = []
    if lock_exact_tech_or_role:
        role_and_notes = f"{role} {combined_notes}".lower()
        for kw in _KNOWN_REQUIRED_TECH_KEYWORDS:
            if _contains_whole_term(role_and_notes, kw) and kw not in required_keywords:
                required_keywords.append(kw)

    return EssentialConstraints(
        lock_location=lock_location,
        lock_exact_tech_or_role=lock_exact_tech_or_role,
        lock_work_mode=lock_work_mode,
        required_keywords=tuple(required_keywords),
        required_work_mode=detected_work_mode,
    )


def _core_role_tokens(role_text: str) -> list[str]:
    raw_tokens = _TOKEN_RE.findall(role_text.lower())
    return [tok for tok in raw_tokens if len(tok) >= 2 and tok not in _STOPWORD_ROLE_TOKENS]


def _check_role_relevance(
    *,
    title: str,
    description: str,
    requested_role: str,
    active_queries: Sequence[str],
    constraints: EssentialConstraints,
) -> tuple[bool, str, str]:
    norm_title = _normalize_space(title)
    norm_text = f"{norm_title} {_normalize_space(description)}".strip()

    if constraints.lock_exact_tech_or_role:
        for kw in constraints.required_keywords:
            if not _contains_whole_term(norm_text, kw):
                return (
                    False,
                    "missing_essential_keyword",
                    f"Missing mandatory technical keyword {kw!r} in title/description.",
                )

    candidate_roles = [q for q in active_queries if isinstance(q, str) and q.strip()]
    if requested_role.strip() and requested_role.strip() not in candidate_roles:
        candidate_roles.insert(0, requested_role.strip())

    # If the user locked exact role/tech, do not accept widened queries beyond original role tokens.
    if constraints.lock_exact_tech_or_role and requested_role.strip():
        candidate_roles = [requested_role.strip()]

    if not candidate_roles:
        return True, "", ""

    for role_phrase in candidate_roles:
        core_tokens = _core_role_tokens(role_phrase)
        if not core_tokens:
            return True, "", ""

        specific_tokens = [t for t in core_tokens if t not in _GENERIC_ROLE_HEAD_TOKENS]
        # Exact role phrase or all specific domain tokens match in title -> strong pass.
        if _contains_whole_term(norm_title, role_phrase):
            return True, "", ""

        title_matches = [t for t in core_tokens if _contains_whole_term(norm_title, t)]
        text_matches = [t for t in core_tokens if _contains_whole_term(norm_text, t)]

        if specific_tokens:
            # At least one specific domain token (e.g., "data", "rust", "software", "backend")
            # in the title/description AND at least one role token in the title.
            if any(_contains_whole_term(norm_title, t) for t in specific_tokens):
                return True, "", ""
            if any(_contains_whole_term(norm_text, t) for t in specific_tokens) and len(title_matches) >= 1:
                return True, "", ""
        else:
            # Broad single-word generic role (e.g., "Engineer"): any core token in title passes.
            if len(title_matches) >= 1 or len(text_matches) >= 1:
                return True, "", ""

    return (
        False,
        "off_target_role",
        f"Title {title!r} lacks relevant core tokens for requested role {requested_role!r}.",
    )


def _check_work_mode_relevance(
    *,
    title: str,
    description: str,
    posting_work_mode: WorkMode | None,
    requested_work_mode: WorkMode | None,
    locked: bool,
) -> tuple[bool, str, str]:
    if requested_work_mode is None:
        return True, "", ""

    combined = f"{title} {description}".lower()
    if posting_work_mode is not None and posting_work_mode != requested_work_mode:
        if locked or requested_work_mode == "remote":
            return (
                False,
                "work_mode_mismatch",
                f"Posting work_mode={posting_work_mode!r} conflicts with requested {requested_work_mode!r}.",
            )

    if locked:
        if requested_work_mode == "remote":
            if posting_work_mode != "remote" and not re.search(r"\bremote\b", combined):
                return (
                    False,
                    "missing_locked_work_mode",
                    "Posting does not confirm mandatory 'remote' work mode.",
                )
        elif requested_work_mode == "hybrid":
            if posting_work_mode != "hybrid" and not re.search(r"\bhybrid\b", combined):
                return (
                    False,
                    "missing_locked_work_mode",
                    "Posting does not confirm mandatory 'hybrid' work mode.",
                )
        elif requested_work_mode == "on-site":
            if posting_work_mode != "on-site" and not re.search(r"\bon[- ]?site\b|\bin[- ]?office\b", combined):
                return (
                    False,
                    "missing_locked_work_mode",
                    "Posting does not confirm mandatory 'on-site' work mode.",
                )

    return True, "", ""


def _check_location_relevance(
    *,
    location_display: str | None,
    location_area: Sequence[str],
    effective_location: str,
    active_location_filter: str,
    locked: bool,
) -> tuple[bool, str, str]:
    if not locked:
        return True, "", ""

    target = effective_location or active_location_filter
    target_tokens = _extract_location_tokens(target)
    if not target_tokens:
        return True, "", ""

    haystack_parts = []
    if isinstance(location_display, str) and location_display.strip():
        haystack_parts.append(location_display.strip().lower())
    haystack_parts.extend(a.strip().lower() for a in location_area if isinstance(a, str) and a.strip())
    haystack = " | ".join(haystack_parts)

    if not haystack:
        return (
            False,
            "missing_locked_location",
            f"Posting lacks location metadata while location is strictly locked to {target!r}.",
        )

    primary_city = target_tokens[0]
    if _contains_whole_term(haystack, primary_city):
        return True, "", ""

    return (
        False,
        "locked_location_mismatch",
        f"Posting location ({location_display!r}) does not match locked target {target!r}.",
    )


def filter_postings(
    postings: Sequence[PostingRecordState],
    *,
    effective_role: str,
    effective_location: str,
    search_plan: SearchPlan | Mapping[str, object] | None = None,
    work_mode: WorkMode | None = None,
    additional_requirements: str | None = None,
    clarification_answers: Mapping[str, str] | None = None,
    constraints: EssentialConstraints | None = None,
) -> FilteringResult:
    """Filter deduplicated postings against role relevance and ``EssentialConstraints``."""
    active_constraints = constraints or extract_essential_constraints(
        role=effective_role,
        additional_requirements=additional_requirements,
        work_mode=work_mode,
        clarification_answers=clarification_answers,
    )

    active_queries: list[str] = []
    active_location_filter = effective_location
    if isinstance(search_plan, SearchPlan):
        active_queries = [search_plan.primary_query, *search_plan.title_variants]
        active_location_filter = search_plan.location_filter
    elif isinstance(search_plan, Mapping):
        pq = search_plan.get("primary_query")
        if isinstance(pq, str) and pq.strip():
            active_queries.append(pq.strip())
        tv = search_plan.get("title_variants")
        if isinstance(tv, Sequence) and not isinstance(tv, (str, bytes)):
            active_queries.extend(str(item).strip() for item in tv if str(item).strip())
        lf = search_plan.get("location_filter")
        if isinstance(lf, str) and lf.strip():
            active_location_filter = lf.strip()

    kept: list[PostingRecordState] = []
    removed: list[FilteredOutPosting] = []
    reason_counts: dict[str, int] = {}

    for posting in postings:
        posting_id = str(get_record_field(posting, "posting_id", "") or "")
        title = str(get_record_field(posting, "title", "") or "")
        description = str(get_record_field(posting, "description", "") or "")
        raw_location_display = get_record_field(posting, "location_display")
        location_display = raw_location_display if isinstance(raw_location_display, str) else None
        raw_area = get_record_field(posting, "location_area", ())
        location_area = (
            [str(item) for item in raw_area]
            if isinstance(raw_area, Sequence) and not isinstance(raw_area, (str, bytes))
            else []
        )
        raw_work_mode = get_record_field(posting, "work_mode")
        posting_work_mode = (
            _VALID_WORK_MODES.get(raw_work_mode.strip().lower())
            if isinstance(raw_work_mode, str)
            else None
        )

        ok_role, reason_code, explanation = _check_role_relevance(
            title=title,
            description=description,
            requested_role=effective_role,
            active_queries=active_queries,
            constraints=active_constraints,
        )
        if not ok_role:
            removed.append(
                FilteredOutPosting(
                    posting_id=posting_id,
                    title=title,
                    reason_code=reason_code,
                    explanation=explanation,
                )
            )
            reason_counts[reason_code] = reason_counts.get(reason_code, 0) + 1
            continue

        ok_loc, reason_code, explanation = _check_location_relevance(
            location_display=location_display,
            location_area=location_area,
            effective_location=effective_location,
            active_location_filter=active_location_filter,
            locked=active_constraints.lock_location,
        )
        if not ok_loc:
            removed.append(
                FilteredOutPosting(
                    posting_id=posting_id,
                    title=title,
                    reason_code=reason_code,
                    explanation=explanation,
                )
            )
            reason_counts[reason_code] = reason_counts.get(reason_code, 0) + 1
            continue

        ok_wm, reason_code, explanation = _check_work_mode_relevance(
            title=title,
            description=description,
            posting_work_mode=posting_work_mode,
            requested_work_mode=active_constraints.required_work_mode,
            locked=active_constraints.lock_work_mode,
        )
        if not ok_wm:
            removed.append(
                FilteredOutPosting(
                    posting_id=posting_id,
                    title=title,
                    reason_code=reason_code,
                    explanation=explanation,
                )
            )
            reason_counts[reason_code] = reason_counts.get(reason_code, 0) + 1
            continue

        kept.append(posting)

    return FilteringResult(
        filtered_postings=kept,
        irrelevant_removed_count=len(postings) - len(kept),
        removed_records=removed,
        reason_counts=reason_counts,
        constraints=active_constraints,
    )


def filter_state_postings(
    deduped_postings: Sequence[PostingRecordState],
    state: AgentState,
) -> FilteringResult:
    """Apply relevance filtering to *deduped_postings* using ``AgentState`` inputs."""
    effective_role = (state.get("effective_role") or state.get("role") or "").strip()
    effective_location = (state.get("effective_location") or state.get("location") or "").strip()
    work_mode = state.get("work_mode")
    return filter_postings(
        deduped_postings,
        effective_role=effective_role,
        effective_location=effective_location,
        search_plan=state.get("search_plan"),
        work_mode=work_mode,  # type: ignore[arg-type]
        additional_requirements=state.get("additional_requirements"),
        clarification_answers=state.get("clarification_answers"),
    )
