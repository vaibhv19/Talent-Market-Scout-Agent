"""Prompt builder for structured per-posting Gemini skill extraction (Task 45, FR-14)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import json
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel

from talent_scout.schemas.state import PostingRecordState

SKILL_EXTRACTION_SYSTEM_PROMPT = (
    "You are a precise technical and domain skill extraction assistant. "
    "For each job posting provided, extract explicit skills, tools, languages, "
    "frameworks, platforms, and domain/soft skills strictly mentioned in that posting's "
    "title or description.\n"
    "Rules:\n"
    "1. Return exactly one item per provided posting_id.\n"
    "2. Never invent or infer unstated skills.\n"
    "3. Deduplicate raw skill strings within the same posting.\n"
    "4. Set extraction_status='empty_description' when the description is blank/missing, "
    "'partial' when the snippet appears truncated, or 'ok' when extraction succeeds."
)


def _posting_prompt_payload(posting: PostingRecordState) -> dict[str, object]:
    if isinstance(posting, BaseModel):
        return {
            "posting_id": str(getattr(posting, "posting_id", "")),
            "title": str(getattr(posting, "title", "")),
            "description": str(getattr(posting, "description", "")),
            "description_truncated": bool(getattr(posting, "description_truncated", False)),
        }
    if isinstance(posting, Mapping):
        return {
            "posting_id": str(posting.get("posting_id", "")),
            "title": str(posting.get("title", "")),
            "description": str(posting.get("description", "")),
            "description_truncated": bool(posting.get("description_truncated", False)),
        }
    raise TypeError(f"Unsupported posting type {type(posting).__name__}.")


def build_skill_extraction_messages(
    postings: Sequence[PostingRecordState],
    *,
    role_context: str = "",
    batch_id: str = "batch_0",
) -> list[Any]:
    """Build deterministic ``[SystemMessage, HumanMessage]`` prompts for one batch."""
    serialized = [_posting_prompt_payload(p) for p in postings]
    header = (
        f"Extract skills for {len(serialized)} posting(s) in {batch_id}"
        + (f" (target role context: {role_context.strip()})" if role_context.strip() else "")
        + ".\nReturn a BatchSkillExtraction JSON matching every posting_id:\n"
    )
    human_content = header + json.dumps(serialized, ensure_ascii=False, indent=2)
    return [
        SystemMessage(content=SKILL_EXTRACTION_SYSTEM_PROMPT),
        HumanMessage(content=human_content),
    ]
