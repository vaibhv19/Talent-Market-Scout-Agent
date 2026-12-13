"""Deterministic market analytics Pydantic models for Talent Market Scout (Tasks 46-48).

Aligned with ``docs/DATA_CONTRACTS.md`` §2E and ``docs/STATE_SCHEMA.md``.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator


class NormalizedSkillFrequency(BaseModel):
    """Frequency and variant traceability for one canonical skill across analysed postings."""

    model_config = ConfigDict(extra="forbid")

    skill_name: str = Field(..., min_length=1)
    merged_variants: list[str] = Field(default_factory=list)
    posting_count: int = Field(..., ge=1)
    posting_share_pct: float = Field(..., gt=0.0, le=100.0)

    @field_validator("skill_name")
    @classmethod
    def _validate_non_blank_skill_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("skill_name must not be empty or whitespace.")
        return cleaned

    @field_validator("merged_variants")
    @classmethod
    def _clean_variants(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        seen: set[str] = set()
        for item in values:
            stripped = item.strip()
            if stripped and stripped not in seen:
                seen.add(stripped)
                cleaned.append(stripped)
        return cleaned
