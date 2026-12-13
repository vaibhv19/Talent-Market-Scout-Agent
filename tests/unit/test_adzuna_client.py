"""Offline unit tests for Task 37 AdzunaClient and PostingRecord normalization."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any

from pydantic import SecretStr, ValidationError
import pytest
import requests

from talent_scout.config.settings import Settings
from talent_scout.schemas import AdzunaSearchResult, PostingRecord, SearchPlan
from talent_scout.tools import (
    ADZUNA_API_BASE_URL,
    AdzunaAuthError,
    AdzunaHTTPError,
    AdzunaNetworkError,
    AdzunaRateLimitError,
    AdzunaRequestValidationError,
    AdzunaResponseFormatError,
    AdzunaClient,
    normalize_adzuna_posting,
    normalize_salary_period,
    parse_adzuna_search_response,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
CACHE_ADZUNA_DIR = REPO_ROOT / "tests" / "fixtures" / "adzuna"

TEST_APP_ID = "test_adzuna_app_id_9988"
TEST_APP_KEY = "test_adzuna_secret_key_776655"


def _make_settings() -> Settings:
    return Settings(
        adzuna_app_id=SecretStr(TEST_APP_ID),
        adzuna_app_key=SecretStr(TEST_APP_KEY),
        gemini_api_key=SecretStr("test_gemini_secret_key_112233"),
    )


def _make_plan(**overrides: Any) -> SearchPlan:
    base: dict[str, Any] = {
        "primary_query": "data analyst",
        "title_variants": ["Data Analyst"],
        "country_code": "in",
        "location_filter": "Bangalore",
        "target_posting_count": 50,
        "results_per_page": 50,
    }
    base.update(overrides)
    return SearchPlan(**base)


class _FakeResponse:
    def __init__(
        self,
        *,
        status_code: int = 200,
        reason: str = "OK",
        json_data: Any = None,
        json_error: Exception | None = None,
        text: str = "",
    ) -> None:
        self.status_code = status_code
        self.reason = reason
        self._json_data = json_data
        self._json_error = json_error
        self.text = text

    def json(self) -> Any:
        if self._json_error is not None:
            raise self._json_error
        return self._json_data


# ---------------------------------------------------------------------------
# 1. Request Construction, Country Handling, & D-04 Single-Page Enforcement
# ---------------------------------------------------------------------------


def test_request_parameter_construction_and_single_call_monkeypatched_requests_get(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, dict[str, Any], float]] = []

    def fake_requests_get(
        url: str,
        *,
        params: dict[str, Any],
        timeout: float,
    ) -> _FakeResponse:
        calls.append((url, dict(params), timeout))
        return _FakeResponse(
            status_code=200,
            json_data={
                "count": 634,
                "results": [
                    {
                        "id": "5955041425",
                        "title": "Data Analyst",
                        "company": {"display_name": "Rentomojo"},
                        "location": {
                            "display_name": "Bangalore, Karnataka",
                            "area": ["India", "Karnataka", "Bangalore"],
                        },
                        "description": "SQL and Python analytics...",
                        "salary_min": 800000,
                        "salary_max": 1000000,
                        "salary_is_predicted": "0",
                        "created": "2026-11-06T08:53:55Z",
                        "redirect_url": "https://www.adzuna.in/details/5955041425",
                    }
                ],
            },
        )

    monkeypatch.setattr(requests, "get", fake_requests_get)

    client = AdzunaClient(settings=_make_settings(), timeout_seconds=15.0)
    plan = _make_plan(max_days_old=30, results_per_page=25, target_posting_count=25)
    result = client.fetch_postings(plan, retrieval_key="r0_q0_p1")

    assert len(calls) == 1
    url, params, timeout = calls[0]
    assert url == f"{ADZUNA_API_BASE_URL}/in/search/1"
    assert params == {
        "app_id": TEST_APP_ID,
        "app_key": TEST_APP_KEY,
        "what": "data analyst",
        "where": "Bangalore",
        "results_per_page": 25,
        "max_days_old": 30,
    }
    assert timeout == 15.0

    assert isinstance(result, AdzunaSearchResult)
    assert result.page == 1
    assert result.country_code == "in"
    assert result.retrieval_key == "r0_q0_p1"
    assert result.api_total_count == 634
    assert len(result.postings) == 1
    posting = result.postings[0]
    assert posting.posting_id == "5955041425"
    assert posting.inferred_currency == "INR"
    assert posting.salary_currency is None
    assert posting.salary_is_predicted is False
    assert posting.salary_period == "unknown"
    assert posting.description_truncated is True
    assert posting.created_at == datetime(2026, 11, 6, 8, 53, 55, tzinfo=timezone.utc)


def test_request_params_omit_max_days_old_when_unset_and_validate_country() -> None:
    client = AdzunaClient(settings=_make_settings())
    plan = _make_plan(country_code="gb", location_filter="London", max_days_old=None)

    endpoint = client.build_endpoint(plan.country_code)
    params = client.build_request_params(plan)

    assert endpoint == f"{ADZUNA_API_BASE_URL}/gb/search/1"
    assert "max_days_old" not in params
    assert params["results_per_page"] == 50

    with pytest.raises(AdzunaRequestValidationError):
        client.build_endpoint("jp")


@pytest.mark.parametrize("bad_page", [0, 2, -1, True])
def test_d04_rejects_non_first_page_without_making_http_call(bad_page: Any) -> None:
    calls = 0

    def fail_if_called(*_args: Any, **_kwargs: Any) -> _FakeResponse:
        nonlocal calls
        calls += 1
        raise AssertionError("HTTP transport must not be called when D-04 validation fails.")

    client = AdzunaClient(settings=_make_settings(), http_get=fail_if_called)
    with pytest.raises(AdzunaRequestValidationError):
        client.fetch_postings(_make_plan(), page=bad_page)
    assert calls == 0


def test_d04_rejects_over_quota_plan_and_never_auto_paginates() -> None:
    calls = 0

    def fake_get(*_args: Any, **_kwargs: Any) -> _FakeResponse:
        nonlocal calls
        calls += 1
        return _FakeResponse(
            status_code=200,
            json_data={
                "count": 1200,
                "results": [{"id": str(i), "title": f"Role {i}"} for i in range(50)],
            },
        )

    client = AdzunaClient(settings=_make_settings(), http_get=fake_get)

    with pytest.raises(AdzunaRequestValidationError):
        client.fetch_postings(
            {
                "primary_query": "data analyst",
                "country_code": "in",
                "location_filter": "Bangalore",
                "results_per_page": 51,
                "target_posting_count": 50,
            }
        )
    assert calls == 0

    # Even when api_total_count=1200 > 50, AdzunaClient executes exactly one page call.
    result = client.fetch_postings(_make_plan())
    assert calls == 1
    assert result.api_total_count == 1200
    assert len(result.postings) == 50


# ---------------------------------------------------------------------------
# 2. Cached Fixture Replay Tests (Offline Real-Payload Verification)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fixture_name", "country_code", "query", "location", "expected_len", "expected_currency"),
    [
        ("in_data_analyst_bangalore.json", "in", "data analyst", "Bangalore", 50, "INR"),
        ("us_software_engineer_austin.json", "us", "software engineer", "Austin", 50, "USD"),
        ("in_rust_developer_indore.json", "in", "rust developer", "Indore", 0, "INR"),
    ],
)
def test_cached_adzuna_fixtures_parse_cleanly_offline(
    fixture_name: str,
    country_code: str,
    query: str,
    location: str,
    expected_len: int,
    expected_currency: str,
) -> None:
    fixture_path = CACHE_ADZUNA_DIR / fixture_name
    payload = json.loads(fixture_path.read_text(encoding="utf-8"))

    calls = 0

    def fake_get(*_args: Any, **_kwargs: Any) -> _FakeResponse:
        nonlocal calls
        calls += 1
        return _FakeResponse(status_code=200, json_data=payload)

    client = AdzunaClient(settings=_make_settings(), http_get=fake_get)
    plan = _make_plan(
        primary_query=query,
        title_variants=[query.title()],
        country_code=country_code,
        location_filter=location,
    )
    result = client.fetch_postings(plan, retrieval_key=f"fixture_{fixture_name}")

    assert calls == 1
    assert result.skipped_records_count == 0
    assert len(result.postings) == expected_len
    if expected_len > 0:
        assert all(p.inferred_currency == expected_currency for p in result.postings)
        assert all(p.salary_currency is None for p in result.postings)
        assert all(p.salary_period == "unknown" for p in result.postings)


# ---------------------------------------------------------------------------
# 3. Salary Period Mapping & Posting Normalization Edge Cases
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw_period", "expected"),
    [
        ("hourly", "hourly"),
        ("per hour", "hourly"),
        ("/hr", "hourly"),
        ("daily", "daily"),
        ("pd", "daily"),
        ("weekly", "weekly"),
        ("/wk", "weekly"),
        ("monthly", "monthly"),
        ("pcm", "monthly"),
        ("annual", "annual"),
        ("yearly", "annual"),
        ("per annum", "annual"),
        ("p.a.", "annual"),
        ("unknown", "unknown"),
        ("biweekly", "unknown"),
        ("commission", "unknown"),
        ("", "unknown"),
        (None, "unknown"),
        (123, "unknown"),
    ],
)
def test_normalize_salary_period_covers_all_six_values_and_unrecognized(
    raw_period: Any,
    expected: str,
) -> None:
    assert normalize_salary_period(raw_period) == expected


def test_normalize_posting_preserves_missing_fields_and_does_not_invent_metadata() -> None:
    warnings: list[str] = []
    record = normalize_adzuna_posting(
        {
            "id": 9001,
            "title": "  ML Engineer  ",
            "__CLASS__": "Adzuna::API::Response::Job",
            "adref": "ignored-extra-key",
        },
        country_code="us",
        retrieval_key="r0_q0_p1",
        warnings=warnings,
    )

    assert isinstance(record, PostingRecord)
    assert record.posting_id == "9001"
    assert record.title == "ML Engineer"
    assert record.company is None
    assert record.location_display is None
    assert record.location_area == []
    assert record.description == ""
    assert record.description_truncated is False
    assert record.salary_min is None
    assert record.salary_max is None
    assert record.salary_is_predicted is None
    assert record.salary_currency is None
    assert record.inferred_currency == "USD"
    assert record.salary_period == "unknown"
    assert record.redirect_url is None
    assert record.created_at is None
    assert warnings == []


def test_normalize_posting_handles_dirty_salary_unrecognized_period_and_explicit_currency() -> None:
    warnings: list[str] = []
    record = normalize_adzuna_posting(
        {
            "id": "dirty-1",
            "title": "Backend Engineer",
            "salary_min": 120000,
            "salary_max": 90000,  # inverted range -> cleared
            "salary_currency": "EUR",
            "salary_period": "biweekly",  # unrecognized -> "unknown" + warning
            "salary_is_predicted": "maybe",
            "redirect_url": "ftp://invalid.example.com/job",
            "created": "not-a-timestamp",
        },
        country_code="us",
        warnings=warnings,
    )

    assert record.salary_min is None
    assert record.salary_max is None
    assert record.salary_currency == "EUR"
    assert record.inferred_currency == "USD"
    assert record.salary_period == "unknown"
    assert record.salary_is_predicted is None
    assert record.redirect_url is None
    assert record.created_at is None
    assert len(warnings) == 5


def test_normalize_posting_rejects_nan_negative_and_bool_salaries() -> None:
    warnings: list[str] = []
    record = normalize_adzuna_posting(
        {
            "id": "nan-1",
            "title": "Analyst",
            "salary_min": float("nan"),
            "salary_max": -100,
            "salary_is_predicted": True,
            "salary_period": "monthly",
        },
        country_code="gb",
        warnings=warnings,
    )

    assert record.salary_min is None
    assert record.salary_max is None
    assert record.salary_is_predicted is True
    assert record.salary_period == "monthly"
    assert len(warnings) == 2


def test_posting_record_validation_enforces_salary_and_iso_currency_contracts() -> None:
    with pytest.raises(ValidationError):
        PostingRecord(
            posting_id="1",
            title="Analyst",
            salary_min=200.0,
            salary_max=100.0,
        )

    with pytest.raises(ValidationError):
        PostingRecord(
            posting_id="2",
            title="Analyst",
            salary_currency="XYZ",
        )


def test_parse_adzuna_search_response_skips_malformed_rows_without_crashing_batch() -> None:
    result = parse_adzuna_search_response(
        {
            "count": 2,
            "results": [
                {"title": "Missing ID"},
                {"id": "ok-1", "title": "Valid Role"},
            ],
        },
        plan=_make_plan(),
    )

    assert result.skipped_records_count == 1
    assert len(result.postings) == 1
    assert result.postings[0].posting_id == "ok-1"
    assert len(result.parse_warnings) == 1


# ---------------------------------------------------------------------------
# 4. Malformed JSON, Unexpected Payloads, HTTP Errors, Network Errors, & Redaction
# ---------------------------------------------------------------------------


def test_malformed_json_and_unexpected_response_structures_raise_format_error() -> None:
    bad_json_client = AdzunaClient(
        settings=_make_settings(),
        http_get=lambda *_a, **_kw: _FakeResponse(
            status_code=200,
            json_error=ValueError("Expecting value"),
        ),
    )
    with pytest.raises(AdzunaResponseFormatError):
        bad_json_client.fetch_postings(_make_plan())

    for bad_payload in (
        ["not", "a", "dict"],
        {"count": 5},
        {"count": 5, "results": "not-a-list"},
        {"count": -1, "results": []},
        {"count": True, "results": []},
    ):
        bad_shape_client = AdzunaClient(
            settings=_make_settings(),
            http_get=lambda *_a, payload=bad_payload, **_kw: _FakeResponse(
                status_code=200,
                json_data=payload,
            ),
        )
        with pytest.raises(AdzunaResponseFormatError):
            bad_shape_client.fetch_postings(_make_plan())


@pytest.mark.parametrize(
    ("status_code", "reason", "expected_cls", "expected_transient"),
    [
        (401, "Unauthorized", AdzunaAuthError, False),
        (403, "Forbidden", AdzunaAuthError, False),
        (429, "Too Many Requests", AdzunaRateLimitError, True),
        (400, "Bad Request", AdzunaHTTPError, False),
        (404, "Not Found", AdzunaHTTPError, False),
        (500, "Internal Server Error", AdzunaHTTPError, True),
        (503, "Service Unavailable", AdzunaHTTPError, True),
    ],
)
def test_http_4xx_and_5xx_raise_typed_redacted_errors_without_retry(
    status_code: int,
    reason: str,
    expected_cls: type[Exception],
    expected_transient: bool,
) -> None:
    calls = 0

    def fake_get(*_a: Any, **_kw: Any) -> _FakeResponse:
        nonlocal calls
        calls += 1
        return _FakeResponse(
            status_code=status_code,
            reason=reason,
            text=f"Error echoing app_id={TEST_APP_ID}&app_key={TEST_APP_KEY}",
        )

    client = AdzunaClient(settings=_make_settings(), http_get=fake_get)
    with pytest.raises(expected_cls) as exc_info:
        client.fetch_postings(_make_plan())

    assert calls == 1  # No automatic retry in Task 37
    err = exc_info.value
    assert getattr(err, "status_code") == status_code
    assert getattr(err, "is_transient") is expected_transient
    assert TEST_APP_ID not in str(err)
    assert TEST_APP_KEY not in str(err)
    assert "[REDACTED]" in str(err)


@pytest.mark.parametrize(
    "transport_exc_factory",
    [
        lambda: requests.Timeout(
            f"timed out requesting https://api.adzuna.com/v1/api/jobs/in/search/1?app_id={TEST_APP_ID}&app_key={TEST_APP_KEY}"
        ),
        lambda: requests.ConnectionError(
            f"connection reset for app_id={TEST_APP_ID} app_key={TEST_APP_KEY}"
        ),
    ],
)
def test_timeout_and_connection_errors_redact_secrets_and_do_not_retry(
    transport_exc_factory: Any,
) -> None:
    calls = 0

    def failing_get(*_a: Any, **_kw: Any) -> _FakeResponse:
        nonlocal calls
        calls += 1
        raise transport_exc_factory()

    client = AdzunaClient(settings=_make_settings(), http_get=failing_get)
    with pytest.raises(AdzunaNetworkError) as exc_info:
        client.fetch_postings(_make_plan())

    assert calls == 1  # No automatic retry in Task 37
    err = exc_info.value
    assert err.is_transient is True
    assert err.__cause__ is None
    assert TEST_APP_ID not in str(err)
    assert TEST_APP_KEY not in str(err)
    assert "[REDACTED]" in str(err)
