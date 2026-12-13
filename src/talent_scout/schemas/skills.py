"""Pydantic v2 structured skill-extraction contracts for Talent Market Scout (Task 45).

Aligned with ``docs/DATA_CONTRACTS.md`` §2D (``PostingSkillExtraction`` and
``BatchSkillExtraction``) for ``.with_structured_output(BatchSkillExtraction, include_raw=True)``.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

SkillExtractionStatus = Literal["ok", "partial", "empty_description", "failed"]


class PostingSkillExtraction(BaseModel):
    """Structured skill extraction result mapping 1:1 to a single ``posting_id``."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    posting_id: str = Field(..., min_length=1)
    raw_skills: list[str] = Field(default_factory=list)
    extraction_status: SkillExtractionStatus = Field(default="ok")
    extraction_warning: str | None = Field(default=None)

    @field_validator("raw_skills", mode="before")
    @classmethod
    def _clean_and_dedup_raw_skills(cls, value: object) -> list[str]:
        if value is None:
            return []
        if not isinstance(value, list):
            raise ValueError("raw_skills must be a list of strings.")
        cleaned: list[str] = []
        seen: set[str] = set()
        for item in value:
            if not isinstance(item, str):
                raise ValueError("raw_skills entries must be strings.")
            stripped = item.strip()
            if stripped and stripped not in seen:
                seen.add(stripped)
                cleaned.append(stripped)
        return cleaned

    @field_validator("extraction_warning", mode="before")
    @classmethod
    def _normalize_warning(cls, value: object) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("extraction_warning must be a string or None.")
        stripped = value.strip()
        return stripped or None


class BatchSkillExtraction(BaseModel):
    """Structured batch wrapper returned by Gemini for one chunk of job postings."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    items: list[PostingSkillExtraction] = Field(default_factory=list)
