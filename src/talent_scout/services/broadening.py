"""Deterministic bounded search-broadening logic and D-09 hierarchies (Task 43, FR-12).

Aligned with ``docs/SEARCH_SUFFICIENCY_RULES.md`` §3–§4, §8–§9 and ``Decision D-09``:
- Strictly caps broadening at ``MAX_BROADENING_RETRIES = 2`` retries.
- Enforces strict stage separation:
  - ``Retry 1`` (``retry_count == 0 -> step_number == 1``): relaxes optional recency
    (``max_days_old -> None``), strips optional seniority modifiers, clears non-locked
    optional work-mode/seniority filters, or tries curated safe synonyms within the exact
    requested location and ``country_code``.
  - ``Retry 2`` (``retry_count == 1 -> step_number == 2``): executes ONLY after Retry 1,
    expanding geography one tier outward within the same ``country_code`` (via D-09 curated
    hierarchy) and/or widening to a same-discipline parent role when unlocked.
- Enforces ``EssentialConstraints`` so locked locations, locked roles/keywords, and locked
  work modes are never silently weakened.
- Never skips Retry 1 to execute Retry 2 directly, and never repeats an already-executed
  ``(primary_query, location_filter, max_days_old)`` signature.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import re

from talent_scout.schemas.search import SearchPlan
from talent_scout.schemas.state import (
    BroadeningHistoryEntry,
    SearchQueryLogEntry,
)
from talent_scout.services.filtering import EssentialConstraints
from talent_scout.services.sufficiency import MAX_BROADENING_RETRIES

QuerySignature = tuple[str, str, int | None]

_OPTIONAL_SENIORITY_RE = re.compile(
    r"\b(?:jr\.?|junior|mid[- ]?level|midlevel|sr\.?|senior|staff|principal|lead|associate|entry[- ]?level|graduate)\b",
    flags=re.IGNORECASE,
)

# Decision D-09 curated geographic parent hierarchy: location_lower -> (expanded_region, country_code)
LOCATION_EXPANSION_HIERARCHY: dict[str, tuple[str, str]] = {
    # India ("in")
    "bangalore": ("Karnataka", "in"),
    "bengaluru": ("Karnataka", "in"),
    "pune": ("Maharashtra", "in"),
    "mumbai": ("Maharashtra", "in"),
    "hyderabad": ("Telangana", "in"),
    "chennai": ("Tamil Nadu", "in"),
    "indore": ("Madhya Pradesh", "in"),
    "bhopal": ("Madhya Pradesh", "in"),
    "kochi": ("Kerala", "in"),
    "gurgaon": ("Delhi NCR", "in"),
    "gurugram": ("Delhi NCR", "in"),
    "noida": ("Delhi NCR", "in"),
    "new delhi": ("Delhi NCR", "in"),
    "delhi": ("Delhi NCR", "in"),
    "delhi ncr": ("India", "in"),
    "ncr": ("India", "in"),
    "kolkata": ("West Bengal", "in"),
    "ahmedabad": ("Gujarat", "in"),
    "jaipur": ("Rajasthan", "in"),
    "chandigarh": ("India", "in"),
    "karnataka": ("India", "in"),
    "maharashtra": ("India", "in"),
    "telangana": ("India", "in"),
    "tamil nadu": ("India", "in"),
    "madhya pradesh": ("India", "in"),
    "kerala": ("India", "in"),
    # United States ("us")
    "austin": ("Texas", "us"),
    "dallas": ("Texas", "us"),
    "houston": ("Texas", "us"),
    "san francisco": ("California", "us"),
    "san jose": ("California", "us"),
    "los angeles": ("California", "us"),
    "san diego": ("California", "us"),
    "sacramento": ("California", "us"),
    "seattle": ("Washington", "us"),
    "chicago": ("Illinois", "us"),
    "boston": ("Massachusetts", "us"),
    "new york": ("New York", "us"),
    "manhattan": ("New York", "us"),
    "brooklyn": ("New York", "us"),
    "atlanta": ("Georgia", "us"),
    "denver": ("Colorado", "us"),
    "miami": ("Florida", "us"),
    "phoenix": ("Arizona", "us"),
    "raleigh": ("North Carolina", "us"),
    "charlotte": ("North Carolina", "us"),
    "indianapolis": ("Indiana", "us"),
    "wilmington": ("Delaware", "us"),
    "texas": ("United States", "us"),
    "california": ("United States", "us"),
    "new york state": ("United States", "us"),
    # United Kingdom ("gb")
    "london": ("Greater London", "gb"),
    "manchester": ("North West England", "gb"),
    "birmingham": ("West Midlands", "gb"),
    "edinburgh": ("Scotland", "gb"),
    "glasgow": ("Scotland", "gb"),
    "bristol": ("South West England", "gb"),
    "leeds": ("Yorkshire", "gb"),
    "oxford": ("South East England", "gb"),
    "cambridge": ("East of England", "gb"),
    # Canada ("ca")
    "toronto": ("Ontario", "ca"),
    "ottawa": ("Ontario", "ca"),
    "waterloo": ("Ontario", "ca"),
    "vancouver": ("British Columbia", "ca"),
    "montreal": ("Quebec", "ca"),
    "calgary": ("Alberta", "ca"),
    # Australia ("au")
    "sydney": ("New South Wales", "au"),
    "melbourne": ("Victoria", "au"),
    "brisbane": ("Queensland", "au"),
    "perth": ("Western Australia", "au"),
    "adelaide": ("South Australia", "au"),
    # Singapore / Europe
    "berlin": ("Germany", "de"),
    "munich": ("Bavaria", "de"),
    "frankfurt": ("Hesse", "de"),
    "hamburg": ("Germany", "de"),
    "paris": ("Ile-de-France", "fr"),
    "lyon": ("Auvergne-Rhone-Alpes", "fr"),
    "amsterdam": ("North Holland", "nl"),
    "rotterdam": ("South Holland", "nl"),
    "zurich": ("Switzerland", "ch"),
    "geneva": ("Switzerland", "ch"),
    "dublin_disabled": ("Ireland", "gb"),  # Ireland is unsupported; never mapped.
}

LOCATION_EXPANSION_HIERARCHY.pop("dublin_disabled", None)

# Decision D-09 safe title synonym map (Retry 1 — preserves role & mandatory tech)
SAFE_ROLE_SYNONYMS: dict[str, tuple[str, ...]] = {
    "data analyst": ("bi analyst", "business intelligence analyst"),
    "software engineer": ("software developer", "backend engineer"),
    "rust developer": ("rust engineer", "rust software engineer"),
    "embedded rust firmware engineer": ("rust systems engineer", "embedded systems engineer"),
    "python developer": ("python engineer", "python software engineer"),
    "java developer": ("java engineer", "java software engineer"),
    "ml engineer": ("machine learning engineer", "applied ml engineer"),
    "machine learning engineer": ("ml engineer", "ai engineer"),
    "data scientist": ("applied scientist", "machine learning scientist"),
    "data engineer": ("analytics engineer", "data pipeline engineer"),
    "devops engineer": ("site reliability engineer", "platform engineer"),
    "site reliability engineer": ("sre", "platform engineer"),
    "staff reliability engineer": ("site reliability engineer", "reliability engineer"),
    "reliability engineer": ("site reliability engineer", "platform engineer"),
    "frontend engineer": ("frontend developer", "ui engineer"),
    "backend engineer": ("backend developer", "software engineer"),
    "full stack engineer": ("full stack developer", "software engineer"),
    "product manager": ("technical product manager", "product owner"),
}

# Decision D-09 same-discipline parent role map (Retry 2 — never crosses unrelated job families)
PARENT_DISCIPLINE_MAP: dict[str, str] = {
    "data analyst": "business analyst",
    "bi analyst": "data analyst",
    "business intelligence analyst": "data analyst",
    "rust developer": "systems engineer",
    "rust engineer": "systems engineer",
    "rust software engineer": "systems engineer",
    "embedded rust firmware engineer": "embedded systems engineer",
    "python developer": "software engineer",
    "python engineer": "software engineer",
    "java developer": "software engineer",
    "java engineer": "software engineer",
    "frontend engineer": "software engineer",
    "frontend developer": "software engineer",
    "backend engineer": "software engineer",
    "backend developer": "software engineer",
    "full stack engineer": "software engineer",
    "full stack developer": "software engineer",
    "software developer": "software engineer",
    "ml engineer": "data scientist",
    "machine learning engineer": "data scientist",
    "data engineer": "data platform engineer",
    "devops engineer": "platform engineer",
    "site reliability engineer": "infrastructure engineer",
    "staff reliability engineer": "infrastructure engineer",
    "reliability engineer": "infrastructure engineer",
}


@dataclass(frozen=True)
class BroadeningCandidate:
    """Deterministic query transformation for a bounded broadening step."""

    step_number: int
    strategy_name: str
    primary_query: str
    title_variants: tuple[str, ...]
    location_filter: str
    max_days_old: int | None
    drop_optional_qualifiers: bool
    rationale: str


def strip_optional_seniority_modifiers(query: str) -> str:
    """Remove optional seniority prefixes/qualifiers cleanly while keeping core role."""
    cleaned = " ".join(_OPTIONAL_SENIORITY_RE.sub(" ", query).split())
    return cleaned if cleaned else " ".join(query.split())


def lookup_expanded_location(location_filter: str, *, country_code: str) -> str | None:
    """Look up a single outward geographic tier strictly within *country_code*."""
    cleaned = " ".join(location_filter.strip().split())
    if not cleaned:
        return None
    normalized_country = country_code.strip().lower()
    segments = [seg.strip().lower() for seg in cleaned.split(",") if seg.strip()]

    candidates = [cleaned.lower(), *segments]
    for token in candidates:
        entry = LOCATION_EXPANSION_HIERARCHY.get(token)
        if entry is not None:
            parent_region, expected_country = entry
            if expected_country == normalized_country and parent_region.lower() != cleaned.lower():
                return parent_region
    return None


def lookup_safe_synonyms(query: str, *, base_role_query: str | None = None) -> tuple[str, ...]:
    """Look up safe same-discipline synonyms for *query* or *base_role_query*."""
    keys = [" ".join(query.lower().split())]
    if base_role_query:
        base_key = " ".join(base_role_query.lower().split())
        if base_key not in keys:
            keys.append(base_key)
    for key in keys:
        if key in SAFE_ROLE_SYNONYMS:
            return SAFE_ROLE_SYNONYMS[key]
    return ()


def lookup_parent_discipline(query: str, *, base_role_query: str | None = None) -> str | None:
    """Look up a same-discipline parent occupation role for Retry 2."""
    keys = [" ".join(query.lower().split())]
    if base_role_query:
        base_key = " ".join(base_role_query.lower().split())
        if base_key not in keys:
            keys.append(base_key)
    for key in keys:
        parent = PARENT_DISCIPLINE_MAP.get(key)
        if parent and parent.lower() != keys[0]:
            return parent
    return None


def query_signature(
    *,
    primary_query: str,
    location_filter: str,
    max_days_old: int | None,
) -> QuerySignature:
    """Build normalized deduplication signature for executed/planned search queries."""
    return (
        " ".join(primary_query.lower().split()),
        " ".join(location_filter.lower().split()),
        max_days_old,
    )


def collect_executed_query_signatures(
    *,
    search_queries_executed: Sequence[SearchQueryLogEntry] = (),
    current_plan: SearchPlan | Mapping[str, object] | None = None,
    broadening_history: Sequence[BroadeningHistoryEntry] = (),
) -> set[QuerySignature]:
    """Collect executed and active search signatures so broadening never repeats a query."""
    signatures: set[QuerySignature] = set()

    if isinstance(current_plan, SearchPlan):
        signatures.add(
            query_signature(
                primary_query=current_plan.primary_query,
                location_filter=current_plan.location_filter,
                max_days_old=current_plan.max_days_old,
            )
        )
    elif isinstance(current_plan, Mapping):
        pq = current_plan.get("primary_query")
        lf = current_plan.get("location_filter")
        mdo = current_plan.get("max_days_old")
        if isinstance(pq, str) and pq.strip() and isinstance(lf, str) and lf.strip():
            signatures.add(
                query_signature(
                    primary_query=pq,
                    location_filter=lf,
                    max_days_old=mdo if isinstance(mdo, int) and not isinstance(mdo, bool) else None,
                )
            )

    for entry in search_queries_executed:
        q = entry.get("query")
        loc = entry.get("location_filter")
        if isinstance(q, str) and q.strip() and isinstance(loc, str) and loc.strip():
            # Executed logs track query + location; mark both None and current max_days_old safely.
            signatures.add(query_signature(primary_query=q, location_filter=loc, max_days_old=None))
            if isinstance(current_plan, SearchPlan):
                signatures.add(
                    query_signature(
                        primary_query=q,
                        location_filter=loc,
                        max_days_old=current_plan.max_days_old,
                    )
                )

    for hist in broadening_history:
        nq = hist.get("new_query")
        nloc = hist.get("new_location")
        if isinstance(nq, str) and nq.strip() and isinstance(nloc, str) and nloc.strip():
            signatures.add(query_signature(primary_query=nq, location_filter=nloc, max_days_old=None))

    return signatures


def select_next_broadening_step(
    current_retry_count: int,
    *,
    current_query: str,
    current_location: str,
    current_max_days_old: int | None,
    has_optional_qualifiers: bool = False,
    base_role_query: str | None = None,
    safe_synonyms: tuple[str, ...] = (),
    expanded_location: str | None = None,
    parent_discipline_query: str | None = None,
    executed_query_signatures: set[QuerySignature],
    constraints: EssentialConstraints,
) -> BroadeningCandidate | None:
    """Return the exact candidate for ``step_number = current_retry_count + 1`` or ``None`` to stop."""
    if (
        isinstance(current_retry_count, bool)
        or not isinstance(current_retry_count, int)
        or current_retry_count < 0
        or current_retry_count >= MAX_BROADENING_RETRIES
    ):
        return None

    next_attempt = current_retry_count + 1
    norm_current_q = " ".join(current_query.lower().split())

    # Stage 1 ONLY (retry_count == 0 -> step_number == 1):
    # Relax optional recency/qualifiers or try safe synonyms while preserving location & country.
    if next_attempt == 1:
        relaxed_query = (
            " ".join(base_role_query.lower().split())
            if (base_role_query and not constraints.lock_exact_tech_or_role)
            else norm_current_q
        )
        can_relax_filters = (
            current_max_days_old is not None
            or has_optional_qualifiers
            or relaxed_query != norm_current_q
        )
        if can_relax_filters:
            candidate_sig = query_signature(
                primary_query=relaxed_query,
                location_filter=current_location,
                max_days_old=None,
            )
            if candidate_sig not in executed_query_signatures or has_optional_qualifiers:
                return BroadeningCandidate(
                    step_number=1,
                    strategy_name="relax_recency_and_optional_filters",
                    primary_query=relaxed_query,
                    title_variants=safe_synonyms if not constraints.lock_exact_tech_or_role else (relaxed_query,),
                    location_filter=current_location,
                    max_days_old=None,
                    drop_optional_qualifiers=True,
                    rationale=(
                        f"Retry 1: relaxed recency/optional filters for {relaxed_query!r} "
                        f"while preserving requested location {current_location!r}."
                    ),
                )

        if not constraints.lock_exact_tech_or_role:
            for synonym in safe_synonyms:
                syn_norm = " ".join(synonym.lower().split())
                syn_sig = query_signature(
                    primary_query=syn_norm,
                    location_filter=current_location,
                    max_days_old=None,
                )
                if syn_sig not in executed_query_signatures:
                    return BroadeningCandidate(
                        step_number=1,
                        strategy_name="safe_title_synonym_expansion",
                        primary_query=syn_norm,
                        title_variants=safe_synonyms,
                        location_filter=current_location,
                        max_days_old=None,
                        drop_optional_qualifiers=True,
                        rationale=(
                            f"Retry 1: broadened phrasing to safe synonym {syn_norm!r} "
                            f"within exact location {current_location!r}."
                        ),
                    )

        # Retry 2 must NEVER run as a substitute when Retry 1 has no valid candidate.
        return None

    # Stage 2 ONLY (retry_count == 1 -> step_number == 2):
    # Expand geography outward within same country_code and/or use same-discipline parent role.
    if next_attempt == 2:
        new_location = (
            expanded_location
            if (expanded_location and not constraints.lock_location)
            else current_location
        )
        new_query = (
            " ".join(parent_discipline_query.lower().split())
            if (parent_discipline_query and not constraints.lock_exact_tech_or_role)
            else norm_current_q
        )
        changed = (
            new_location.lower() != current_location.lower()
            or new_query.lower() != norm_current_q
        )
        candidate_sig = query_signature(
            primary_query=new_query,
            location_filter=new_location,
            max_days_old=None,
        )
        if changed and candidate_sig not in executed_query_signatures:
            return BroadeningCandidate(
                step_number=2,
                strategy_name="controlled_location_and_parent_role_expansion",
                primary_query=new_query,
                title_variants=safe_synonyms if not constraints.lock_exact_tech_or_role else (),
                location_filter=new_location,
                max_days_old=None,
                drop_optional_qualifiers=True,
                rationale=(
                    f"Retry 2: expanded scope within same country to query={new_query!r}, "
                    f"location={new_location!r} while honoring essential constraints."
                ),
            )

    return None
