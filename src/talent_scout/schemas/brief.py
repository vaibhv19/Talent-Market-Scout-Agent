"""Top-level Pydantic v2 market brief and supporting contracts (Task 49, FR-20).

Aligned with ``docs/DATA_CONTRACTS.md`` §2E.5, §2F, §3, ``docs/PRD.md`` §5, and
approved decisions ``D-01``, ``D-03`` (Option A), ``D-05``, ``D-10``, ``D-12``,
``D-13``, and ``D-14``.
"""

from __future__ import annotations

from datetime import datetime, timezone
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from talent_scout.schemas.analytics import (
    CompensationStats,
    DemandStats,
    NormalizedSkillFrequency,
)
from talent_scout.schemas.state import (
    AnalysisMode,
    ConfidenceTag,
    HiringOutlookLabel,
)

INSUFFICIENT_DISCLOSED_SALARY_TEXT: str = "Insufficient disclosed salary data"
DEFAULT_ADZUNA_ATTRIBUTION: str = (
    "Job posting data sourced from the Adzuna Jobs API "
    "(with redirect_url references preserved)."
)


def _ensure_utc_datetime(value: object) -> datetime:
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            raise ValueError("generated_at must not be empty.")
        if text.endswith("Z"):
            text = f"{text[:-1]}+00:00"
        dt = datetime.fromisoformat(text)
    else:
        raise ValueError("generated_at must be a datetime or ISO-8601 string.")

    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class ConfidenceFactors(BaseModel):
    """Deterministic confidence inputs aligned with ``DATA_CONTRACTS.md`` §2E.5."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    evidence_quantity: int = Field(default=0, ge=0)
    salary_disclosure_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    description_truncated_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    consistency_note: str = Field(..., min_length=1)
    recommended_baseline_confidence: ConfidenceTag = Field(default="LOW")

    @field_validator("consistency_note")
    @classmethod
    def _validate_non_blank_note(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("consistency_note must not be empty.")
        return cleaned


class EvidenceReference(BaseModel):
    """Traceable source job posting reference grounded in ``filtered_postings``."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    posting_id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    company: str | None = Field(default=None)
    redirect_url: str | None = Field(default=None)

    @field_validator("posting_id", "title")
    @classmethod
    def _validate_required_non_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Required evidence identifier/title must not be empty.")
        return cleaned

    @field_validator("company", mode="before")
    @classmethod
    def _clean_optional_company(cls, value: object) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("company must be a string or None.")
        cleaned = value.strip()
        return cleaned or None

    @field_validator("redirect_url", mode="before")
    @classmethod
    def _validate_optional_url(cls, value: object) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("redirect_url must be a URL string or None.")
        cleaned = value.strip()
        if not cleaned:
            return None
        parsed = urlparse(cleaned)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError(f"Invalid redirect_url {cleaned!r}; expected http/https URL.")
        return cleaned


class MarketInsight(BaseModel):
    """Section E analytical insight with confidence tag, count, and traceable evidence."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    finding: str = Field(..., min_length=1)
    confidence: ConfidenceTag
    supporting_postings_count: int = Field(..., ge=0)
    evidence_references: list[EvidenceReference] = Field(default_factory=list)

    @field_validator("finding")
    @classmethod
    def _validate_finding_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("MarketInsight.finding must not be empty.")
        return cleaned

    @model_validator(mode="after")
    def _validate_evidence_coverage(self) -> MarketInsight:
        if self.supporting_postings_count > 0 and len(self.evidence_references) == 0:
            raise ValueError(
                "MarketInsight.evidence_references must be non-empty when "
                "supporting_postings_count > 0."
            )
        return self


class HiringRecommendations(BaseModel):
    """Section F actionable client/CSM guidance adhering strictly to Decision D-14."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    suggested_job_title: str = Field(..., min_length=1)
    recommended_salary_band: str = Field(..., min_length=1)
    skills_to_emphasize: list[str] = Field(default_factory=list, max_length=5)

    @field_validator("suggested_job_title", "recommended_salary_band")
    @classmethod
    def _validate_required_fields(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Recommendation field must not be empty.")
        return cleaned

    @field_validator("skills_to_emphasize", mode="before")
    @classmethod
    def _clean_skills_list(cls, value: object) -> list[str]:
        if value is None:
            return []
        if not isinstance(value, list):
            raise ValueError("skills_to_emphasize must be a list of strings.")
        cleaned: list[str] = []
        seen: set[str] = set()
        for item in value:
            if not isinstance(item, str) or not item.strip():
                raise ValueError("skills_to_emphasize entries must be non-empty strings.")
            token = item.strip()
            key = token.lower()
            if key not in seen:
                seen.add(key)
                cleaned.append(token)
        if len(cleaned) > 5:
            raise ValueError(
                "Decision D-14 limits skills_to_emphasize to a maximum of 5 technical skills."
            )
        return cleaned


class SearchExpansion(BaseModel):
    """Structured Section H entry capturing initial search and up to 2 broadening attempts."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    attempt: int = Field(..., ge=0, le=2)
    query: str = Field(..., min_length=1)
    location_filter: str = Field(..., min_length=1)
    strategy: str | None = Field(default=None)
    reason: str | None = Field(default=None)
    results_returned: int = Field(..., ge=0)

    @field_validator("query", "location_filter")
    @classmethod
    def _validate_search_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("SearchExpansion query and location_filter must not be empty.")
        return cleaned

    @field_validator("strategy", "reason", mode="before")
    @classmethod
    def _clean_optional_text(cls, value: object) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("Optional SearchExpansion text must be a string or None.")
        cleaned = value.strip()
        return cleaned or None


class RunNotes(BaseModel):
    """Section H audit trail of clarification history, funnel, expansions, and caveats."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    questions_asked: list[str] = Field(default_factory=list)
    user_answers: dict[str, str] = Field(default_factory=dict)
    postings_analysed_summary: str = Field(..., min_length=1)
    search_expansions: list[SearchExpansion] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    data_limitations: list[str] = Field(default_factory=list)
    data_source_attribution: str = Field(..., min_length=1)

    @field_validator("postings_analysed_summary", "data_source_attribution")
    @classmethod
    def _validate_non_blank_strings(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("RunNotes summary and data_source_attribution must not be empty.")
        return cleaned


class TalentMarketBrief(BaseModel):
    """Canonical Section A-H Talent Market Brief Pydantic v2 contract (`FR-20`, `NFR-10`)."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    role: str = Field(..., min_length=1)
    location: str = Field(..., min_length=1)
    generated_at: datetime
    analysis_mode: AnalysisMode
    overall_confidence: ConfidenceTag
    summary: str = Field(..., min_length=1)
    demand_and_volume: DemandStats
    compensation: CompensationStats
    skills: list[NormalizedSkillFrequency] = Field(default_factory=list)
    soft_skills: list[NormalizedSkillFrequency] = Field(default_factory=list)
    insights: list[MarketInsight] = Field(..., min_length=1)
    recommendations: HiringRecommendations
    hiring_outlook: HiringOutlookLabel
    hiring_outlook_justification: str = Field(..., min_length=1)
    run_notes: RunNotes

    @field_validator("generated_at", mode="before")
    @classmethod
    def _validate_generated_at(cls, value: object) -> datetime:
        return _ensure_utc_datetime(value)

    @field_validator("role", "location", "summary")
    @classmethod
    def _validate_non_blank_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Brief header/summary text fields must not be empty.")
        return cleaned

    @field_validator("hiring_outlook_justification")
    @classmethod
    def _validate_single_line_justification(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("hiring_outlook_justification must not be empty.")
        if "\n" in cleaned or "\r" in cleaned:
            raise ValueError("hiring_outlook_justification must be a single line (no newlines).")
        return cleaned

    @model_validator(mode="after")
    def _validate_cross_section_invariants(self) -> TalentMarketBrief:
        analysed_count = self.demand_and_volume.analysed_postings_count

        if self.analysis_mode != "normal" and self.overall_confidence != "LOW":
            raise ValueError(
                f"overall_confidence must be 'LOW' when analysis_mode={self.analysis_mode!r}."
            )

        if self.compensation.total_postings_analysed != analysed_count:
            raise ValueError(
                "compensation.total_postings_analysed "
                f"({self.compensation.total_postings_analysed}) must match "
                f"demand_and_volume.analysed_postings_count ({analysed_count})."
            )

        for idx, insight in enumerate(self.insights):
            if insight.supporting_postings_count > analysed_count:
                raise ValueError(
                    f"insights[{idx}].supporting_postings_count "
                    f"({insight.supporting_postings_count}) cannot exceed "
                    f"analysed_postings_count ({analysed_count})."
                )

        # Decision D-03 Option A: generic soft skills stay isolated from technical rankings & JD list.
        soft_names = {entry.skill_name.lower() for entry in self.soft_skills}
        tech_names = {entry.skill_name.lower() for entry in self.skills}
        overlap = soft_names & tech_names
        if overlap:
            raise ValueError(
                f"Decision D-03 violation: soft skills cannot appear in primary skills: {sorted(overlap)}"
            )
        for rec_skill in self.recommendations.skills_to_emphasize:
            lowered = rec_skill.lower()
            if lowered in soft_names:
                raise ValueError(
                    f"Decision D-03/D-14 violation: soft skill {rec_skill!r} cannot enter skills_to_emphasize."
                )
            if lowered not in tech_names:
                raise ValueError(
                    f"Decision D-14 violation: skills_to_emphasize entry {rec_skill!r} "
                    "is not present in normalized TalentMarketBrief.skills."
                )

        # Degraded-zero structural guards: never fabricate posting metrics or recommendations.
        if self.analysis_mode == "degraded_zero":
            if analysed_count != 0:
                raise ValueError("degraded_zero brief must have analysed_postings_count == 0.")
            if self.compensation.median_salary is not None:
                raise ValueError("degraded_zero brief must not fabricate median_salary.")
            if self.skills or self.soft_skills:
                raise ValueError("degraded_zero brief must have empty skills and soft_skills.")
            if self.recommendations.skills_to_emphasize:
                raise ValueError(
                    "degraded_zero brief must have empty recommendations.skills_to_emphasize."
                )
            if (
                self.recommendations.recommended_salary_band
                != INSUFFICIENT_DISCLOSED_SALARY_TEXT
            ):
                raise ValueError(
                    "degraded_zero brief must report "
                    f"{INSUFFICIENT_DISCLOSED_SALARY_TEXT!r} in recommended_salary_band."
                )
            if self.hiring_outlook != "COMPETITIVE":
                raise ValueError(
                    "degraded_zero brief must default hiring_outlook to 'COMPETITIVE' (D-13)."
                )

        return self
