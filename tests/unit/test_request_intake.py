"""Offline unit tests for Task 30 HiringRequest contract and request_intake node."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime

from pydantic import ValidationError
import pytest

from talent_scout.graph import build_thread_config, compile_graph
from talent_scout.nodes import request_intake_node
from talent_scout.schemas import HiringRequest, create_initial_state


# ---------------------------------------------------------------------------
# 1. HiringRequest Pydantic Contract Tests
# ---------------------------------------------------------------------------


def test_hiring_request_valid_minimal_and_optional_defaults() -> None:
    req = HiringRequest(role="Data Analyst", location="Bangalore")

    assert req.role == "Data Analyst"
    assert req.location == "Bangalore"
    assert req.seniority is None
    assert req.work_mode is None
    assert req.currency is None
    assert req.additional_requirements is None
    assert req.effective_role is None
    assert req.effective_location is None


def test_hiring_request_valid_with_optional_fields_and_normalization() -> None:
    req = HiringRequest(
        role="  Data Analyst  ",
        location="  Bangalore  ",
        seniority="  Mid-level ",
        work_mode="  REMOTE ",  # type: ignore[arg-type]
        currency=" inr ",
        additional_requirements="  Focus on SQL and BI dashboards.  ",
    )

    assert req.role == "Data Analyst"
    assert req.location == "Bangalore"
    assert req.seniority == "Mid-level"
    assert req.work_mode == "remote"
    assert req.currency == "INR"
    assert req.additional_requirements == "Focus on SQL and BI dashboards."


@pytest.mark.parametrize(
    ("raw_mode", "expected_mode"),
    [
        ("remote", "remote"),
        ("HYBRID", "hybrid"),
        ("On-Site", "on-site"),
        ("onsite", "on-site"),
        ("on site", "on-site"),
        ("on_site", "on-site"),
        ("   ", None),
        (None, None),
    ],
)
def test_hiring_request_work_mode_normalization(
    raw_mode: str | None, expected_mode: str | None
) -> None:
    req = HiringRequest(role="Engineer", location="Texas", work_mode=raw_mode)  # type: ignore[arg-type]
    assert req.work_mode == expected_mode


def test_hiring_request_blank_optional_strings_coerce_to_none() -> None:
    req = HiringRequest(
        role="Data Analyst",
        location="Bangalore",
        seniority="   ",
        work_mode="  ",  # type: ignore[arg-type]
        currency="\t",
        additional_requirements="   ",
        effective_role="",
        effective_location="  ",
    )
    assert req.seniority is None
    assert req.work_mode is None
    assert req.currency is None
    assert req.additional_requirements is None
    assert req.effective_role is None
    assert req.effective_location is None


def test_hiring_request_rejects_missing_or_blank_required_fields() -> None:
    with pytest.raises(ValidationError):
        HiringRequest(location="Bangalore")  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        HiringRequest(role="Data Analyst")  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        HiringRequest(role="", location="Bangalore")
    with pytest.raises(ValidationError):
        HiringRequest(role="   ", location="Bangalore")
    with pytest.raises(ValidationError):
        HiringRequest(role="Data Analyst", location="   ")


@pytest.mark.parametrize(
    "bad_kwargs",
    [
        {"work_mode": "freelance"},
        {"work_mode": 123},
        {"currency": "XYZ"},
        {"currency": "US"},
        {"currency": "USDD"},
        {"currency": "XTS"},
        {"currency": "XXX"},
        {"currency": "123"},
        {"seniority": 42},
        {"additional_requirements": "x" * 2001},
        {"unknown_extra_field": "rejected"},
    ],
)
def test_hiring_request_rejects_invalid_optional_values_and_extras(
    bad_kwargs: dict[str, object],
) -> None:
    payload: dict[str, object] = {"role": "Data Analyst", "location": "Bangalore"}
    payload.update(bad_kwargs)
    with pytest.raises(ValidationError):
        HiringRequest.model_validate(payload)


# ---------------------------------------------------------------------------
# 2. request_intake_node Behaviour, State Mapping & Graph Exit Tests
# ---------------------------------------------------------------------------


def test_request_intake_node_maps_normalized_fields_without_mutating_input() -> None:
    initial = create_initial_state(
        {
            "role": "  Data Analyst  ",
            "location": "  Bangalore ",
            "seniority": " Mid-level ",
            "work_mode": "ONSITE",
            "currency": " inr ",
            "additional_requirements": " SQL + Power BI ",
        }
    )
    snapshot_before = deepcopy(initial)

    update = request_intake_node(initial)

    assert initial == snapshot_before
    assert update["role"] == "Data Analyst"
    assert update["location"] == "Bangalore"
    assert update["seniority"] == "Mid-level"
    assert update["work_mode"] == "on-site"
    assert update["currency"] == "INR"
    assert update["additional_requirements"] == "SQL + Power BI"
    assert update["raw_request"] == {
        "role": "  Data Analyst  ",
        "location": "  Bangalore ",
        "seniority": " Mid-level ",
        "work_mode": "ONSITE",
        "currency": " inr ",
        "additional_requirements": " SQL + Power BI ",
    }
    assert update["effective_role"] == ""
    assert update["effective_location"] == ""
    assert update["current_stage"] == "intake"
    assert update["run_status"] == "running"
    assert "is_fatal_error" not in update
    assert isinstance(update["started_at"], str)
    datetime.fromisoformat(update["started_at"])


def test_request_intake_node_accepts_raw_request_payload_fallback() -> None:
    initial = create_initial_state(
        {
            "raw_request": {
                "role": "  Software Engineer ",
                "location": " Austin, TX ",
                "work_mode": "hybrid",
                "currency": "usd",
                "ui_channel": "streamlit",
            }
        }
    )
    snapshot_before = deepcopy(initial)

    update = request_intake_node(initial)

    assert initial == snapshot_before
    assert update["role"] == "Software Engineer"
    assert update["location"] == "Austin, TX"
    assert update["work_mode"] == "hybrid"
    assert update["currency"] == "USD"
    assert update["raw_request"]["ui_channel"] == "streamlit"  # type: ignore[index]
    assert update["raw_request"] is not initial["raw_request"]


@pytest.mark.parametrize(
    "bad_overrides",
    [
        {},
        {"role": "   ", "location": "Bangalore"},
        {"role": "Data Analyst", "location": ""},
        {"role": "Data Analyst", "location": "Bangalore", "currency": "XYZ"},
        {"role": "Data Analyst", "location": "Bangalore", "work_mode": "invalid-mode"},
    ],
)
def test_request_intake_node_handles_invalid_inputs_cleanly_and_terminates_graph(
    bad_overrides: dict[str, object],
) -> None:
    initial = create_initial_state(bad_overrides)
    snapshot_before = deepcopy(initial)

    update = request_intake_node(initial)
    assert initial == snapshot_before
    assert update["current_stage"] == "intake"
    assert update["run_status"] == "failed"
    assert update["is_fatal_error"] is True
    assert len(update["errors"]) == 1
    assert "Invalid hiring request:" in update["errors"][0]
    assert isinstance(update["completed_at"], str)

    # Verify compiled graph routes intake failure straight to END without entering downstream nodes.
    compiled = compile_graph()
    cfg = build_thread_config("intake-invalid-1")
    executed = [
        name for chunk in compiled.stream(initial, config=cfg) for name in chunk.keys()
    ]
    assert executed == ["request_intake"]
    final_state = compiled.invoke(
        create_initial_state(bad_overrides),
        config=build_thread_config("intake-invalid-2"),
    )
    assert final_state["run_status"] == "failed"
    assert final_state["is_fatal_error"] is True
    assert final_state["api_requests_made"] == 0


def test_request_intake_node_redacts_secrets_and_rejects_non_mapping_raw_request() -> None:
    bad_raw = create_initial_state({"raw_request": ["not", "a", "dict"]})  # type: ignore[dict-item]
    res_bad_raw = request_intake_node(bad_raw)
    assert res_bad_raw["run_status"] == "failed"
    assert res_bad_raw["is_fatal_error"] is True

    secret_curr = create_initial_state(
        {
            "role": "Data Analyst",
            "location": "Bangalore",
            "currency": "api_key=super-secret-token",
        }
    )
    res_secret = request_intake_node(secret_curr)
    assert res_secret["run_status"] == "failed"
    assert "super-secret-token" not in res_secret["errors"][0]
