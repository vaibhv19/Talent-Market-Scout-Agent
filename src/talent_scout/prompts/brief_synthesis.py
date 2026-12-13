"""Prompt templates and structured output contracts for Section A summary generation (Task 50)."""

from __future__ import annotations

import json
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, ConfigDict, Field, field_validator

from talent_scout.schemas.analytics import (
    CompensationStats,
    DemandStats,
    NormalizedSkillFrequency,
)
from talent_scout.schemas.state import AnalysisMode, ConfidenceTag, HiringOutlookLabel

BRIEF_SUMMARY_SYSTEM_PROMPT: str = (
    "You are an objective talent market analyst generating Section A (Summary) of a Joveo "
    "Talent Market Brief.\n"
    "Strict rules:\n"
    "1. Write exactly 2 to 3 concise, clear sentences.\n"
    "2. Cite ONLY facts present in the verified JSON payload (role, location, analysed posting count, "
    "employer-disclosed compensation, normalized technical skills, confidence, and hiring outlook).\n"
    "3. Never invent salaries, percentages, skills, employers, hiring timelines, or candidate supply counts.\n"
    "4. Keep api_total_count strictly distinct from analysed_postings_count.\n"
    "5. Never treat predicted salaries as verified employer-disclosed compensation.\n"
    "6. In degraded_sparse or degraded_zero modes, state evidence limitations clearly without "
    "claiming market certainty."
)


class MarketSummaryOutput(BaseModel):
    """Structured LLM output for the 2-3 sentence Section A market summary."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    summary: str = Field(..., min_length=1)

    @field_validator("summary")
    @classmethod
    def _validate_non_blank_summary(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("summary must not be empty or whitespace.")
        return cleaned


def build_brief_summary_messages(
    *,
    role: str,
    location: str,
    analysis_mode: AnalysisMode,
    overall_confidence: ConfidenceTag,
    hiring_outlook: HiringOutlookLabel,
    demand: DemandStats,
    compensation: CompensationStats,
    skills: list[NormalizedSkillFrequency],
) -> list[Any]:
    """Build deterministic ``[SystemMessage, HumanMessage]`` prompts for Section A summary."""
    payload = {
        "role": role,
        "location": location,
        "analysis_mode": analysis_mode,
        "overall_confidence": overall_confidence,
        "hiring_outlook": hiring_outlook,
        "demand": {
            "analysed_postings_count": demand.analysed_postings_count,
            "api_total_count": demand.api_total_count,
            "top_employers": [e.employer for e in demand.top_employers[:3]],
            "recent_postings_share_pct": demand.recent_postings_share_pct,
        },
        "compensation": {
            "reporting_currency": compensation.reporting_currency,
            "salary_period": compensation.salary_period,
            "disclosed_salary_count": compensation.disclosed_salary_count,
            "disclosure_pct": compensation.disclosure_pct,
            "predicted_share_pct": compensation.predicted_share_pct,
            "median_salary": compensation.median_salary,
            "p25_salary": compensation.p25_salary,
            "p75_salary": compensation.p75_salary,
        },
        "top_technical_skills": [
            {"skill": s.skill_name, "share_pct": s.posting_share_pct}
            for s in skills[:5]
        ],
    }
    human_content = (
        "Write an evidence-grounded 2 to 3 sentence executive summary strictly from this JSON:\n"
        + json.dumps(payload, ensure_ascii=False, indent=2)
    )
    return [
        SystemMessage(content=BRIEF_SUMMARY_SYSTEM_PROMPT),
        HumanMessage(content=human_content),
    ]
