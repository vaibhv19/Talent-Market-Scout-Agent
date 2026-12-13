"""Prompt templates for Gemini structured-output nodes."""

from talent_scout.prompts.skill_extraction import (
    SKILL_EXTRACTION_SYSTEM_PROMPT,
    build_skill_extraction_messages,
)

__all__ = [
    "SKILL_EXTRACTION_SYSTEM_PROMPT",
    "build_skill_extraction_messages",
]
