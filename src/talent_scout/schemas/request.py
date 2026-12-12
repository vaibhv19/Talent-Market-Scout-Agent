"""Pydantic v2 hiring-request input contract for Talent Market Scout (Task 30).

Aligned with ``docs/DATA_CONTRACTS.md`` §2A (``HiringRequest``) and ``Decision D-02``
offline ISO-4217 currency validation.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from talent_scout.config.currencies import is_verified_iso_currency

WorkMode = Literal["remote", "hybrid", "on-site"]

_WORK_MODE_ALIASES: dict[str, WorkMode] = {
    "remote": "remote",
    "hybrid": "hybrid",
    "on-site": "on-site",
    "onsite": "on-site",
    "on site": "on-site",
    "on_site": "on-site",
}


def _coerce_optional_text(value: object, *, field_name: str) -> str | None:
    """Strip optional string input and coerce blank strings to ``None``."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string or None.")
    cleaned = value.strip()
    return cleaned or None


class HiringRequest(BaseModel):
    """Validated external hiring-request contract submitted at workflow intake."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    role: str = Field(..., min_length=1)
    location: str = Field(..., min_length=1)
    seniority: str | None = Field(default=None)
    work_mode: WorkMode | None = Field(default=None)
    currency: str | None = Field(default=None)
    additional_requirements: str | None = Field(default=None, max_length=2000)
    effective_role: str | None = Field(default=None)
    effective_location: str | None = Field(default=None)

    @field_validator("seniority", mode="before")
    @classmethod
    def _validate_seniority(cls, value: object) -> str | None:
        return _coerce_optional_text(value, field_name="seniority")

    @field_validator("additional_requirements", mode="before")
    @classmethod
    def _validate_additional_requirements(cls, value: object) -> str | None:
        return _coerce_optional_text(value, field_name="additional_requirements")

    @field_validator("effective_role", mode="before")
    @classmethod
    def _validate_effective_role(cls, value: object) -> str | None:
        return _coerce_optional_text(value, field_name="effective_role")

    @field_validator("effective_location", mode="before")
    @classmethod
    def _validate_effective_location(cls, value: object) -> str | None:
        return _coerce_optional_text(value, field_name="effective_location")

    @field_validator("work_mode", mode="before")
    @classmethod
    def _validate_work_mode(cls, value: object) -> WorkMode | None:
        cleaned = _coerce_optional_text(value, field_name="work_mode")
        if cleaned is None:
            return None
        normalized_key = " ".join(cleaned.lower().split())
        canonical = _WORK_MODE_ALIASES.get(normalized_key)
        if canonical is None:
            raise ValueError(
                "work_mode must be one of 'remote', 'hybrid', or 'on-site'."
            )
        return canonical

    @field_validator("currency", mode="before")
    @classmethod
    def _validate_currency(cls, value: object) -> str | None:
        cleaned = _coerce_optional_text(value, field_name="currency")
        if cleaned is None:
            return None
        upper = cleaned.upper()
        if not is_verified_iso_currency(upper):
            raise ValueError(
                f"currency must be a valid ISO-4217 currency code, got {upper!r}."
            )
        return upper
