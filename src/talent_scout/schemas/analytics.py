"""Deterministic market analytics Pydantic models for Talent Market Scout (Tasks 46-48).

Aligned with ``docs/DATA_CONTRACTS.md`` §2E and ``docs/STATE_SCHEMA.md``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from talent_scout.config.currencies import is_verified_iso_currency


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


class EmployerCount(BaseModel):
    """Frequency and share of analysed postings for one normalized employer."""

    model_config = ConfigDict(extra="forbid")

    employer: str = Field(..., min_length=1)
    posting_count: int = Field(..., ge=1)
    share_pct: float = Field(..., ge=0.0, le=100.0)

    @field_validator("employer")
    @classmethod
    def _validate_non_blank_employer(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("employer must not be empty or whitespace.")
        return cleaned


class DemandStats(BaseModel):
    """Deterministic demand, volume, recency, and top-employer metrics (`NFR-02`)."""

    model_config = ConfigDict(extra="forbid")

    api_total_count: int | None = Field(default=None, ge=0)
    raw_retrieved_count: int = Field(default=0, ge=0)
    duplicates_removed_count: int = Field(default=0, ge=0)
    irrelevant_removed_count: int = Field(default=0, ge=0)
    analysed_postings_count: int = Field(default=0, ge=0)
    oldest_posting_at: datetime | None = Field(default=None)
    newest_posting_at: datetime | None = Field(default=None)
    recent_postings_share_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    top_employers: list[EmployerCount] = Field(default_factory=list)
    missing_company_count: int = Field(default=0, ge=0)


CompensationPeriod = Literal["annual", "monthly", "hourly", "unknown"]


class CompensationStats(BaseModel):
    """Deterministic compensation statistics over closed-range disclosed postings (`NFR-02`).

    Enforces Decision D-05 (closed salary ranges only), D-06 (pure-Python linear
    interpolation percentiles), and D-10 (predicted salaries excluded from primary
    median/P25/P75/IQR and tracked separately).
    """

    model_config = ConfigDict(extra="forbid")

    reporting_currency: str | None = Field(default=None)
    salary_period: CompensationPeriod = Field(default="unknown")
    total_postings_analysed: int = Field(default=0, ge=0)
    salary_available_count: int = Field(default=0, ge=0)
    disclosed_salary_count: int = Field(default=0, ge=0)
    predicted_salary_count: int = Field(default=0, ge=0)
    unknown_classification_salary_count: int = Field(default=0, ge=0)
    unknown_period_excluded_count: int = Field(default=0, ge=0)
    disclosure_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    predicted_share_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    median_salary: float | None = Field(default=None, ge=0.0)
    p25_salary: float | None = Field(default=None, ge=0.0)
    p75_salary: float | None = Field(default=None, ge=0.0)
    salary_basis_note: str = Field(..., min_length=1)

    @field_validator("reporting_currency", mode="before")
    @classmethod
    def _validate_reporting_currency(cls, value: object) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("reporting_currency must be a 3-letter ISO-4217 code or None.")
        cleaned = value.strip().upper()
        if not cleaned:
            return None
        if not is_verified_iso_currency(cleaned):
            raise ValueError(f"Unverified ISO-4217 reporting_currency: {cleaned!r}.")
        return cleaned

    @field_validator("salary_basis_note")
    @classmethod
    def _validate_basis_note(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("salary_basis_note must not be empty.")
        return cleaned

    @model_validator(mode="after")
    def _validate_quartile_order(self) -> CompensationStats:
        if (
            self.p25_salary is not None
            and self.median_salary is not None
            and self.p25_salary > self.median_salary
        ):
            raise ValueError("p25_salary cannot exceed median_salary.")
        if (
            self.median_salary is not None
            and self.p75_salary is not None
            and self.median_salary > self.p75_salary
        ):
            raise ValueError("median_salary cannot exceed p75_salary.")
        if self.salary_available_count > self.total_postings_analysed:
            raise ValueError("salary_available_count cannot exceed total_postings_analysed.")
        return self
