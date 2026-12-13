"""Offline unit tests for shared helpers in talent_scout.utils.helpers (Task 66 Checkpoint B)."""

from __future__ import annotations

from datetime import datetime, timezone

from pydantic import BaseModel

from talent_scout.utils import get_record_field, normalize_phrase, utc_now_iso


class _SampleModel(BaseModel):
    title: str
    company: str | None = None


class _PlainObject:
    def __init__(self, title: str) -> None:
        self.title = title


def test_utc_now_iso_returns_parseable_utc_timestamp() -> None:
    raw = utc_now_iso()
    parsed = datetime.fromisoformat(raw)
    assert parsed.tzinfo == timezone.utc
    assert raw.endswith("+00:00")


def test_get_record_field_supports_basemodel_mapping_and_ordinary_object() -> None:
    model = _SampleModel(title="Data Analyst", company="Acme")
    assert get_record_field(model, "title") == "Data Analyst"
    assert get_record_field(model, "company") == "Acme"
    assert get_record_field(model, "missing_attr", "fallback") == "fallback"

    mapping = {"title": "ML Engineer", "salary_min": None}
    assert get_record_field(mapping, "title") == "ML Engineer"
    assert get_record_field(mapping, "salary_min", 100) is None
    assert get_record_field(mapping, "missing_key", "default") == "default"

    obj = _PlainObject("Staff Engineer")
    assert get_record_field(obj, "title") == "Staff Engineer"
    assert get_record_field(obj, "unknown", 42) == 42


def test_normalize_phrase_collapses_whitespace_and_lowercases() -> None:
    assert normalize_phrase("  No   Particular\t\nPreference  ") == "no particular preference"
    assert normalize_phrase("   ") == ""
