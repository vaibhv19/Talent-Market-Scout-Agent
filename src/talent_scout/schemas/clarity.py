"""Pydantic v2 clarity assessment contract for Talent Market Scout (Task 31).

Aligned with ``docs/DATA_CONTRACTS.md`` §2A (``ClarityAssessment``) and
``docs/PRD.md`` §4.2 (1–3 targeted questions when ambiguous, 0 when clear).
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ClarityAssessment(BaseModel):
    """Structured clarity verdict produced by ``clarity_evaluator``."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    is_clear: bool
    rationale: str = Field(..., min_length=1)
    questions: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_questions_consistency(self) -> ClarityAssessment:
        cleaned_questions: list[str] = []
        for question in self.questions:
            stripped = question.strip()
            if not stripped:
                raise ValueError("clarification questions cannot contain blank strings.")
            cleaned_questions.append(stripped)
        self.questions = cleaned_questions

        if self.is_clear and self.questions:
            raise ValueError("Clear requests must not include clarification questions.")
        if not self.is_clear and not (1 <= len(self.questions) <= 3):
            raise ValueError(
                "Ambiguous requests must provide between 1 and 3 clarification questions."
            )
        return self
