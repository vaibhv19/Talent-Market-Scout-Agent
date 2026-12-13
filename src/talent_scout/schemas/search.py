"""Pydantic v2 search-planning contract for Talent Market Scout (Task 36, Decision D-04).

Aligned with ``docs/DATA_CONTRACTS.md`` §2B (``SearchPlan``) and ``Decision D-04``
(Option A: default target 50 postings, maximum 1 page per retrieval attempt,
no automatic multi-page pagination).
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from talent_scout.schemas.request import WorkMode

D04_DEFAULT_TARGET_POSTING_COUNT: int = 50
D04_MAX_RESULTS_PER_PAGE: int = 50
D04_MAX_PAGES_PER_ATTEMPT: int = 1

SUPPORTED_ADZUNA_COUNTRY_CODES: frozenset[str] = frozenset(
    {
        "at",
        "au",
        "be",
        "br",
        "ca",
        "ch",
        "de",
        "es",
        "fr",
        "gb",
        "in",
        "it",
        "mx",
        "nl",
        "nz",
        "pl",
        "sg",
        "us",
        "za",
    }
)


class SearchPlan(BaseModel):
    """Structured Adzuna retrieval strategy produced by ``search_planner``."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    primary_query: str = Field(..., min_length=1)
    title_variants: list[str] = Field(default_factory=list)
    country_code: str = Field(..., min_length=2, max_length=2)
    location_filter: str = Field(..., min_length=1)
    max_days_old: int | None = Field(default=None, ge=1)
    target_posting_count: int = Field(
        default=D04_DEFAULT_TARGET_POSTING_COUNT,
        ge=1,
        le=D04_DEFAULT_TARGET_POSTING_COUNT,
    )
    results_per_page: int = Field(
        default=D04_MAX_RESULTS_PER_PAGE,
        ge=1,
        le=D04_MAX_RESULTS_PER_PAGE,
    )
    work_mode_filter: WorkMode | None = Field(default=None)
    seniority_filter: str | None = Field(default=None)
    broadening_attempt: int = Field(default=0, ge=0, le=2)
    broadening_strategy: str | None = Field(default=None)

    @field_validator("country_code", mode="before")
    @classmethod
    def _validate_country_code(cls, value: object) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("country_code must be a 2-letter Adzuna country code.")
        lowered = value.strip().lower()
        if lowered not in SUPPORTED_ADZUNA_COUNTRY_CODES:
            raise ValueError(
                f"Unsupported Adzuna country_code {lowered!r}; supported endpoints: "
                f"{sorted(SUPPORTED_ADZUNA_COUNTRY_CODES)}."
            )
        return lowered

    @field_validator("title_variants", mode="before")
    @classmethod
    def _validate_title_variants(cls, value: object) -> list[str]:
        if value is None:
            return []
        if not isinstance(value, list):
            raise ValueError("title_variants must be a list of non-empty strings.")
        cleaned: list[str] = []
        seen: set[str] = set()
        for item in value:
            if not isinstance(item, str):
                raise ValueError("title_variants entries must be strings.")
            stripped = item.strip()
            if not stripped:
                raise ValueError("title_variants cannot contain blank strings.")
            key = stripped.lower()
            if key not in seen:
                seen.add(key)
                cleaned.append(stripped)
        return cleaned

    @field_validator("seniority_filter", "broadening_strategy", mode="before")
    @classmethod
    def _coerce_blank_optional_to_none(cls, value: object) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("Optional filter/strategy fields must be strings or None.")
        stripped = value.strip()
        return stripped or None

    @field_validator("target_posting_count", "results_per_page", "broadening_attempt", "max_days_old", mode="before")
    @classmethod
    def _reject_bool_ints(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("Boolean value is not valid for integer search-plan fields.")
        return value

    @model_validator(mode="after")
    def _enforce_single_page_and_broadening_consistency(self) -> SearchPlan:
        if self.target_posting_count > self.results_per_page:
            raise ValueError(
                f"Decision D-04 single-page policy requires target_posting_count "
                f"({self.target_posting_count}) <= results_per_page ({self.results_per_page})."
            )
        if self.broadening_attempt == 0 and self.broadening_strategy is not None:
            raise ValueError(
                "broadening_strategy must be None when broadening_attempt is 0."
            )
        return self
