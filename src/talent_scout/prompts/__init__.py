"""Prompt templates for Gemini structured-output nodes."""

from talent_scout.prompts.brief_synthesis import (
    BRIEF_SUMMARY_SYSTEM_PROMPT,
    MarketSummaryOutput,
    build_brief_summary_messages,
)
from talent_scout.prompts.skill_extraction import (
    SKILL_EXTRACTION_SYSTEM_PROMPT,
    build_skill_extraction_messages,
)

__all__ = [
    "BRIEF_SUMMARY_SYSTEM_PROMPT",
    "MarketSummaryOutput",
    "SKILL_EXTRACTION_SYSTEM_PROMPT",
    "build_brief_summary_messages",
    "build_skill_extraction_messages",
]
