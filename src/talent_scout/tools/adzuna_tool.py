"""LangChain ``@tool`` boundary for D-04-bounded Adzuna job retrieval (Task 39).

Wraps ``AdzunaClient`` behind a typed ``@tool`` interface (``search_adzuna_jobs``) with
strict Pydantic v2 argument validation (`AdzunaSearchToolInput`), preserving all Task 37
normalizations, Task 38 retry boundaries, credential redaction, and single-page D-04 caps.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from talent_scout.config.settings import Settings
from talent_scout.schemas.search import (
    D04_MAX_PAGES_PER_ATTEMPT,
    D04_MAX_RESULTS_PER_PAGE,
    SUPPORTED_ADZUNA_COUNTRY_CODES,
    SearchPlan,
)
from talent_scout.tools.adzuna_client import AdzunaClient

ADZUNA_SEARCH_TOOL_NAME = "search_adzuna_jobs"


class AdzunaSearchToolInput(BaseModel):
    """Typed argument schema exposed to Gemini when selecting Adzuna search parameters."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    country_code: str = Field(
        ...,
        min_length=2,
        max_length=2,
        description="Two-letter Adzuna country code (e.g. 'in', 'us', 'gb').",
    )
    primary_query: str = Field(
        ...,
        min_length=1,
        description="Core job title or role keywords to search on Adzuna.",
    )
    location_filter: str = Field(
        ...,
        min_length=1,
        description="Target city, state, or region within the validated country_code.",
    )
    results_per_page: int = Field(
        default=D04_MAX_RESULTS_PER_PAGE,
        ge=1,
        le=D04_MAX_RESULTS_PER_PAGE,
        description="Number of postings to retrieve on page 1 (D-04 cap: 1..50).",
    )
    max_days_old: int | None = Field(
        default=None,
        ge=1,
        description="Optional maximum posting age in days (omit unless requested).",
    )
    page: int = Field(
        default=D04_MAX_PAGES_PER_ATTEMPT,
        ge=D04_MAX_PAGES_PER_ATTEMPT,
        le=D04_MAX_PAGES_PER_ATTEMPT,
        description="Single page number (D-04 strictly restricts this to 1).",
    )
    retrieval_key: str | None = Field(
        default=None,
        description="Optional deterministic provenance key linking results to state batches.",
    )

    @field_validator("country_code", mode="before")
    @classmethod
    def _validate_country_code(cls, value: object) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("country_code must be a non-empty 2-letter ISO endpoint code.")
        lowered = value.strip().lower()
        if lowered not in SUPPORTED_ADZUNA_COUNTRY_CODES:
            raise ValueError(
                f"Unsupported Adzuna country_code {lowered!r}; supported endpoints: "
                f"{sorted(SUPPORTED_ADZUNA_COUNTRY_CODES)}."
            )
        return lowered

    @field_validator("results_per_page", "max_days_old", "page", mode="before")
    @classmethod
    def _reject_bool_ints(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("Boolean value is not valid for integer tool arguments.")
        return value

    @field_validator("retrieval_key", mode="before")
    @classmethod
    def _normalize_retrieval_key(cls, value: object) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("retrieval_key must be a string or None.")
        stripped = value.strip()
        return stripped or None

    def to_search_plan(self, *, broadening_attempt: int = 0) -> SearchPlan:
        """Convert validated tool arguments into a ``SearchPlan`` for ``AdzunaClient``."""
        return SearchPlan(
            primary_query=self.primary_query,
            title_variants=[self.primary_query],
            country_code=self.country_code,
            location_filter=self.location_filter,
            max_days_old=self.max_days_old,
            target_posting_count=self.results_per_page,
            results_per_page=self.results_per_page,
            broadening_attempt=broadening_attempt,
            broadening_strategy="broadened_tool_call" if broadening_attempt > 0 else None,
        )


def validate_adzuna_tool_args(args: Mapping[str, object] | BaseModel) -> AdzunaSearchToolInput:
    """Validate raw tool-call arguments against ``AdzunaSearchToolInput`` before execution."""
    if isinstance(args, AdzunaSearchToolInput):
        return args
    if isinstance(args, BaseModel):
        return AdzunaSearchToolInput.model_validate(args.model_dump())
    if not isinstance(args, Mapping):
        raise ValueError(f"Tool arguments must be a mapping, got {type(args).__name__}.")
    return AdzunaSearchToolInput.model_validate(dict(args))


def create_adzuna_search_tool(
    client: AdzunaClient | None = None,
    *,
    settings: Settings | None = None,
) -> BaseTool:
    """Create the typed LangChain ``@tool`` bound to an ``AdzunaClient`` boundary."""

    @tool(ADZUNA_SEARCH_TOOL_NAME, args_schema=AdzunaSearchToolInput)
    def search_adzuna_jobs(
        country_code: str,
        primary_query: str,
        location_filter: str,
        results_per_page: int = D04_MAX_RESULTS_PER_PAGE,
        max_days_old: int | None = None,
        page: int = D04_MAX_PAGES_PER_ATTEMPT,
        retrieval_key: str | None = None,
    ) -> dict[str, Any]:
        """Search live or mocked Adzuna job postings using D-04-bounded single-page arguments."""
        try:
            validated_args = AdzunaSearchToolInput(
                country_code=country_code,
                primary_query=primary_query,
                location_filter=location_filter,
                results_per_page=results_per_page,
                max_days_old=max_days_old,
                page=page,
                retrieval_key=retrieval_key,
            )
        except ValidationError as exc:
            raise ValueError(f"Invalid Adzuna tool arguments: {exc}") from None

        active_client = client if client is not None else AdzunaClient(settings=settings)
        plan = validated_args.to_search_plan()
        result = active_client.fetch_postings(
            plan,
            page=validated_args.page,
            retrieval_key=validated_args.retrieval_key,
        )
        return result.model_dump(mode="json")

    return search_adzuna_jobs
