"""Deterministic clarity evaluator node for Talent Market Scout (Task 31).

Evaluates the normalized hiring request in ``AgentState`` using explainable,
offline domain-specificity rules (no LLM calls, no ``interrupt()``, no routing changes).
"""

from __future__ import annotations

import re

from talent_scout.schemas.clarity import ClarityAssessment
from talent_scout.schemas.state import AgentState

_TOKEN_SPLIT_RE = re.compile(r"[^\w+-]+")
_HAS_ALPHA_RE = re.compile(r"[A-Za-z]")

_SENIORITY_QUALIFIERS: frozenset[str] = frozenset(
    {
        "junior",
        "jr",
        "mid",
        "mid-level",
        "midlevel",
        "senior",
        "sr",
        "entry",
        "entry-level",
        "associate",
        "principal",
        "chief",
        "assistant",
        "deputy",
        "graduate",
        "staff",
    }
)

_PLACEHOLDER_ROLE_TOKENS: frozenset[str] = frozenset(
    {
        "role",
        "job",
        "position",
        "opening",
        "hiring",
        "candidate",
        "staff",
        "worker",
        "employee",
        "resource",
        "talent",
        "any",
        "anything",
        "tbd",
        "na",
        "n/a",
        "none",
        "unknown",
        "other",
        "misc",
        "help",
    }
)

_BROAD_UNSPECIALIZED_ROLES: frozenset[str] = frozenset(
    {
        "engineer",
        "engineers",
        "developer",
        "developers",
        "programmer",
        "programmers",
        "coder",
        "coders",
        "analyst",
        "analysts",
        "manager",
        "managers",
        "lead",
        "director",
        "consultant",
        "consultants",
        "specialist",
        "specialists",
        "associate",
        "coordinator",
        "architect",
        "designer",
        "scientist",
        "researcher",
        "technician",
        "administrator",
        "executive",
        "officer",
        "intern",
        "trainee",
    }
)

_PLACEHOLDER_LOCATION_TOKENS: frozenset[str] = frozenset(
    {
        "anywhere",
        "everywhere",
        "global",
        "worldwide",
        "international",
        "earth",
        "any",
        "tbd",
        "na",
        "n/a",
        "none",
        "unknown",
        "other",
        "remote",
        "wfh",
        "work from home",
        "virtual",
        "online",
    }
)

# Multi-metro countries, states, and macro-regions without city/metro specificity.
_BROAD_GEOGRAPHIC_MARKETS: frozenset[str] = frozenset(
    {
        "india",
        "united states",
        "united states of america",
        "usa",
        "us",
        "u.s.",
        "u.s.a.",
        "uk",
        "united kingdom",
        "great britain",
        "canada",
        "australia",
        "germany",
        "france",
        "brazil",
        "mexico",
        "netherlands",
        "poland",
        "spain",
        "italy",
        "europe",
        "apac",
        "emea",
        "latam",
        "north america",
        "asia",
        "texas",
        "tx",
        "california",
        "ca",
        "florida",
        "fl",
        "karnataka",
        "maharashtra",
        "tamil nadu",
        "telangana",
        "uttar pradesh",
        "ontario",
        "british columbia",
        "new south wales",
        "bavaria",
        "east coast",
        "west coast",
        "midwest",
        "north india",
        "south india",
    }
)


def _normalize_phrase(text: str) -> str:
    """Collapse internal whitespace and lowercase a phrase for deterministic checks."""
    return " ".join(text.strip().lower().split())


def _assess_role(role: str) -> tuple[bool, str | None, str | None]:
    """Return ``(is_clear, reason, question)`` for the requested role."""
    cleaned = role.strip()
    if not cleaned:
        return (
            False,
            "role is missing or blank",
            "What specific job title or functional role should we research (for example, Data Analyst or Software Engineer)?",
        )

    if not _HAS_ALPHA_RE.search(cleaned) or len(cleaned) < 2:
        return (
            False,
            f"role '{cleaned}' lacks a descriptive occupation title",
            f"Could you clarify the target job title instead of '{cleaned}' (for example, Backend Engineer or Financial Analyst)?",
        )

    normalized = _normalize_phrase(cleaned)
    tokens = [tok for tok in _TOKEN_SPLIT_RE.split(normalized) if tok]
    core_tokens = [tok for tok in tokens if tok not in _SENIORITY_QUALIFIERS]
    core_phrase = " ".join(core_tokens)

    if normalized in _PLACEHOLDER_ROLE_TOKENS or (core_phrase and core_phrase in _PLACEHOLDER_ROLE_TOKENS):
        return (
            False,
            f"role '{cleaned}' is a non-specific placeholder",
            "What specific occupation or role title should this market brief cover?",
        )

    if not core_tokens:
        return (
            False,
            f"role '{cleaned}' specifies a seniority qualifier without an occupation",
            f"Which functional role or discipline should we pair with '{cleaned}' (for example, '{cleaned} Software Engineer')?",
        )

    if normalized in _BROAD_UNSPECIALIZED_ROLES or core_phrase in _BROAD_UNSPECIALIZED_ROLES:
        if core_phrase in {"engineer", "engineers"}:
            question = (
                f"Which engineering discipline or specialization should we research instead of broad '{cleaned}' "
                "(for example, Software Engineer, Data Engineer, or Mechanical Engineer)?"
            )
        elif core_phrase in {"developer", "developers", "programmer", "programmers", "coder", "coders"}:
            question = (
                f"Which development specialization should we target instead of '{cleaned}' "
                "(for example, Backend Developer, Frontend Developer, or Full-Stack Developer)?"
            )
        elif core_phrase in {"analyst", "analysts"}:
            question = (
                f"Which analyst specialization should we benchmark instead of '{cleaned}' "
                "(for example, Data Analyst, Business Analyst, or Financial Analyst)?"
            )
        else:
            question = (
                f"Role '{cleaned}' spans multiple domains; which functional specialization should we target "
                f"(for example, Product {core_phrase.title()} or Engineering {core_phrase.title()})?"
            )
        return False, f"role '{cleaned}' is too broad and spans multiple distinct disciplines", question

    return True, None, None


def _assess_location(location: str) -> tuple[bool, str | None, str | None]:
    """Return ``(is_clear, reason, question)`` for the requested geographic market."""
    cleaned = location.strip()
    if not cleaned:
        return (
            False,
            "location is missing or blank",
            "Which city or metro market (and country, if not obvious) should we research (for example, Bangalore or Austin, TX)?",
        )

    if not _HAS_ALPHA_RE.search(cleaned) or len(cleaned) < 2:
        return (
            False,
            f"location '{cleaned}' is not a recognizable geographic market",
            f"Could you specify a valid city or metro market instead of '{cleaned}'?",
        )

    normalized = _normalize_phrase(cleaned)
    if normalized in _PLACEHOLDER_LOCATION_TOKENS or normalized.startswith("anywhere in "):
        return (
            False,
            f"location '{cleaned}' lacks a concrete geographic market",
            "Which target city, metro area, and country market should we benchmark (for example, Bangalore or Austin, TX)?",
        )

    if normalized in _BROAD_GEOGRAPHIC_MARKETS or normalized.endswith(" statewide"):
        return (
            False,
            f"location '{cleaned}' is a broad multi-market region or country",
            f"Should we focus on a specific city/metro area within {cleaned} (for example, a primary hiring hub) or run a {cleaned}-wide scan?",
        )

    return True, None, None


def evaluate_request_clarity(state: AgentState) -> ClarityAssessment:
    """Deterministically evaluate request clarity and produce ``ClarityAssessment``."""
    role = state.get("role", "") if isinstance(state.get("role"), str) else ""
    location = state.get("location", "") if isinstance(state.get("location"), str) else ""

    role_ok, role_reason, role_question = _assess_role(role)
    location_ok, location_reason, location_question = _assess_location(location)

    if role_ok and location_ok:
        return ClarityAssessment(
            is_clear=True,
            rationale=(
                f"Role '{role.strip()}' and location '{location.strip()}' provide "
                "sufficiently specific scope to plan job-market retrieval."
            ),
            questions=[],
        )

    reasons = [reason for reason in (role_reason, location_reason) if reason]
    questions = [q for q in (role_question, location_question) if q]

    seniority = state.get("seniority")
    if (not isinstance(seniority, str) or not seniority.strip()) and len(questions) < 3:
        questions.append(
            "What target seniority level (for example, Junior, Mid-level, or Senior) should we benchmark?"
        )

    return ClarityAssessment(
        is_clear=False,
        rationale="Clarification required because " + "; and ".join(reasons) + ".",
        questions=questions[:3],
    )


def clarity_evaluator_node(state: AgentState) -> dict[str, object]:
    """Evaluate request clarity and populate clarity fields in ``AgentState``."""
    assessment = evaluate_request_clarity(state)
    updates: dict[str, object] = {
        "current_stage": "clarity_evaluator",
        "is_request_clear": assessment.is_clear,
        "clarity_rationale": assessment.rationale,
        "clarification_questions": assessment.questions,
    }
    if assessment.is_clear:
        role_val = state["role"].strip()
        location_val = state["location"].strip()
        updates["effective_role"] = state.get("effective_role") or role_val
        updates["effective_location"] = state.get("effective_location") or location_val
    return updates
