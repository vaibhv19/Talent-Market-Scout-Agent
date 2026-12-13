"""Shared small utility helpers for Talent Market Scout nodes and services."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone

from pydantic import BaseModel


def utc_now_iso() -> str:
    """Return the current UTC timestamp formatted as an ISO-8601 string."""
    return datetime.now(timezone.utc).isoformat()


def get_record_field(record: object, name: str, default: object = None) -> object:
    """Read an attribute or mapping key consistently from a Pydantic model, dict, or object."""
    if isinstance(record, BaseModel):
        return getattr(record, name, default)
    if isinstance(record, Mapping):
        return record.get(name, default)
    return getattr(record, name, default)


def normalize_phrase(text: str) -> str:
    """Collapse internal whitespace and lowercase a phrase for deterministic matching."""
    return " ".join(text.strip().lower().split())
