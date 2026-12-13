"""Pydantic v2 job-posting contracts for Talent Market Scout (Task 37, Decision D-01).

Aligned with ``docs/DATA_CONTRACTS.md`` §2C (``PostingRecord``), ``docs/NORMALIZATION_RULES.md``
§2.1–2.3, and ``Decision D-01`` (six canonical ``salary_period`` values with ``"annual"`` and
``"unknown"`` default).
"""

from __future__ import annotations

from datetime import datetime, timezone
import math
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from talent_scout.config.currencies import is_verified_iso_currency
from talent_scout.schemas.request import WorkMode

SalaryPeriod = Literal["hourly", "daily", "weekly", "monthly", "annual", "unknown"]

SALARY_PERIOD_VALUES: tuple[SalaryPeriod, ...] = (
    "hourly",
    "daily",
    "weekly",
    "monthly",
    "annual",
    "unknown",
)


def _coerce_optional_stripped_str(value: object, *, field_name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string or None.")
    cleaned = value.strip()
    return cleaned or None


def _validate_finite_non_negative_salary(value: object, *, field_name: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field_name} must be a finite non-negative number or None.")
    numeric = float(value)
    if not math.isfinite(numeric) or numeric < 0.0:
        raise ValueError(f"{field_name} must be a finite number >= 0.")
    return numeric


class PostingRecord(BaseModel):
    """Normalized Adzuna job-posting record preserving source fidelity (``extra='ignore'``)."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="ignore")

    posting_id: str = Field(..., min_length=1)
    source: Literal["adzuna"] = "adzuna"
    retrieval_key: str | None = Field(default=None)
    title: str = Field(..., min_length=1)
    company: str | None = Field(default=None)
    location_display: str | None = Field(default=None)
    location_area: list[str] = Field(default_factory=list)
    description: str = Field(default="")
    description_truncated: bool = Field(default=False)
    contract_type: str | None = Field(default=None)
    contract_time: str | None = Field(default=None)
    work_mode: WorkMode | None = Field(default=None)
    category_label: str | None = Field(default=None)
    salary_min: float | None = Field(default=None, ge=0.0)
    salary_max: float | None = Field(default=None, ge=0.0)
    salary_is_predicted: bool | None = Field(default=None)
    salary_currency: str | None = Field(default=None)
    inferred_currency: str | None = Field(default=None)
    salary_period: SalaryPeriod = Field(default="unknown")
    redirect_url: str | None = Field(default=None)
    created_at: datetime | None = Field(default=None)

    @field_validator("posting_id", mode="before")
    @classmethod
    def _validate_posting_id(cls, value: object) -> str:
        if isinstance(value, bool) or value is None:
            raise ValueError("posting_id must be a non-empty string or integer.")
        if isinstance(value, int):
            return str(value)
        if not isinstance(value, str) or not value.strip():
            raise ValueError("posting_id must be a non-empty string.")
        return value.strip()

    @field_validator(
        "retrieval_key",
        "company",
        "location_display",
        "contract_type",
        "contract_time",
        "category_label",
        mode="before",
    )
    @classmethod
    def _normalize_optional_strings(cls, value: object, info: object) -> str | None:
        field_name = getattr(info, "field_name", "field")
        return _coerce_optional_stripped_str(value, field_name=field_name)

    @field_validator("location_area", mode="before")
    @classmethod
    def _validate_location_area(cls, value: object) -> list[str]:
        if value is None:
            return []
        if not isinstance(value, list):
            raise ValueError("location_area must be a list of strings.")
        cleaned: list[str] = []
        for item in value:
            if not isinstance(item, str):
                raise ValueError("location_area entries must be strings.")
            stripped = item.strip()
            if stripped:
                cleaned.append(stripped)
        return cleaned

    @field_validator("description", mode="before")
    @classmethod
    def _normalize_description(cls, value: object) -> str:
        if value is None:
            return ""
        if not isinstance(value, str):
            raise ValueError("description must be a string.")
        return value.strip()

    @field_validator("salary_min", "salary_max", mode="before")
    @classmethod
    def _validate_salary_bound(cls, value: object, info: object) -> float | None:
        field_name = getattr(info, "field_name", "salary")
        return _validate_finite_non_negative_salary(value, field_name=field_name)

    @field_validator("salary_is_predicted", mode="before")
    @classmethod
    def _validate_salary_is_predicted(cls, value: object) -> bool | None:
        if value is None or value == "":
            return None
        if isinstance(value, bool):
            return value
        if isinstance(value, int) and value in (0, 1):
            return bool(value)
        if isinstance(value, str):
            lowered = value.strip().lower()
            if lowered in {"1", "true"}:
                return True
            if lowered in {"0", "false"}:
                return False
            if lowered == "":
                return None
        raise ValueError("salary_is_predicted must be a boolean, '0'/'1', or None.")

    @field_validator("salary_currency", "inferred_currency", mode="before")
    @classmethod
    def _validate_currency_code(cls, value: object, info: object) -> str | None:
        field_name = getattr(info, "field_name", "currency")
        cleaned = _coerce_optional_stripped_str(value, field_name=field_name)
        if cleaned is None:
            return None
        upper = cleaned.upper()
        if not is_verified_iso_currency(upper):
            raise ValueError(
                f"{field_name} {upper!r} is not a verified ISO-4217 currency code."
            )
        return upper

    @field_validator("redirect_url", mode="before")
    @classmethod
    def _validate_redirect_url(cls, value: object) -> str | None:
        cleaned = _coerce_optional_stripped_str(value, field_name="redirect_url")
        if cleaned is None:
            return None
        parsed = urlparse(cleaned)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
            raise ValueError("redirect_url must be a valid HTTP/HTTPS URL.")
        return cleaned

    @field_validator("created_at", mode="after")
    @classmethod
    def _normalize_created_at_utc(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    @model_validator(mode="after")
    def _validate_salary_range(self) -> PostingRecord:
        if (
            self.salary_min is not None
            and self.salary_max is not None
            and self.salary_max < self.salary_min
        ):
            raise ValueError(
                f"salary_max ({self.salary_max}) cannot be less than salary_min ({self.salary_min})."
            )
        return self


class AdzunaSearchResult(BaseModel):
    """Typed normalized result returned by a single D-04-bounded Adzuna search call."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    retrieval_key: str | None = Field(default=None)
    country_code: str = Field(..., min_length=2, max_length=2)
    query: str = Field(..., min_length=1)
    location_filter: str = Field(..., min_length=1)
    page: int = Field(default=1, ge=1, le=1)
    results_per_page: int = Field(..., ge=1, le=50)
    api_total_count: int | None = Field(default=None, ge=0)
    postings: list[PostingRecord] = Field(default_factory=list)
    skipped_records_count: int = Field(default=0, ge=0)
    parse_warnings: list[str] = Field(default_factory=list)
