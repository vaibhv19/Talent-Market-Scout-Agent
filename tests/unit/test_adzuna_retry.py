"""Offline unit tests for Task 38 Adzuna exponential-backoff retry behavior."""

from __future__ import annotations

from typing import Any

from pydantic import SecretStr, ValidationError
import pytest
import requests

from talent_scout.config.settings import Settings
from talent_scout.schemas import AdzunaSearchResult, SearchPlan
from talent_scout.tools import (
    ADZUNA_API_BASE_URL,
    DEFAULT_ADZUNA_RETRY_POLICY,
    MAX_ALLOWED_ADZUNA_RETRIES,
    NO_RETRY_POLICY,
    AdzunaAuthError,
    AdzunaClient,
    AdzunaHTTPError,
    AdzunaNetworkError,
    AdzunaRateLimitError,
    AdzunaRequestValidationError,
    AdzunaResponseFormatError,
    RetryPolicy,
    compute_backoff_delay,
    execute_with_retry,
    is_retryable_adzuna_error,
)

TEST_APP_ID = "retry_test_app_id_4455"
TEST_APP_KEY = "retry_test_secret_key_8899"


def _make_settings(
    *,
    app_env: str = "development",
    adzuna_enable_retries: bool = False,
    adzuna_max_retries: int | None = None,
) -> Settings:
    return Settings(
        adzuna_app_id=SecretStr(TEST_APP_ID),
        adzuna_app_key=SecretStr(TEST_APP_KEY),
        gemini_api_key=SecretStr("retry_test_gemini_key_1122"),
        app_env=app_env,
        adzuna_enable_retries=adzuna_enable_retries,
        adzuna_max_retries=adzuna_max_retries,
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


def _ok_payload() -> dict[str, Any]:
    return {
        "count": 1,
        "results": [
            {
                "id": "ok-101",
                "title": "Data Analyst",
                "company": {"display_name": "Example Corp"},
                "location": {"display_name": "Bangalore, Karnataka"},
            }
        ],
    }


# ---------------------------------------------------------------------------
# 1. RetryPolicy, Backoff Math, & Default Env Safeguards
# ---------------------------------------------------------------------------


def test_retry_policy_bounds_and_backoff_delay_sequence() -> None:
    assert DEFAULT_ADZUNA_RETRY_POLICY.max_retries == 3
    assert NO_RETRY_POLICY.max_retries == 0
    assert MAX_ALLOWED_ADZUNA_RETRIES == 5

    delays = [
        compute_backoff_delay(
            attempt,
            initial_delay_seconds=1.0,
            backoff_multiplier=2.0,
            max_delay_seconds=8.0,
        )
        for attempt in range(1, 6)
    ]
    assert delays == [1.0, 2.0, 4.0, 8.0, 8.0]

    with pytest.raises(ValueError):
        compute_backoff_delay(0)
    with pytest.raises(ValueError):
        compute_backoff_delay(True)  # type: ignore[arg-type]

    for bad_kwargs in (
        {"max_retries": -1},
        {"max_retries": MAX_ALLOWED_ADZUNA_RETRIES + 1},
        {"max_retries": True},
        {"initial_delay_seconds": 5.0, "max_delay_seconds": 2.0},
        {"initial_delay_seconds": float("nan")},
        {"backoff_multiplier": 0.5},
    ):
        with pytest.raises(ValidationError):
            RetryPolicy(**bad_kwargs)  # type: ignore[arg-type]


def test_environment_and_constructor_retry_precedence() -> None:
    dev_default = AdzunaClient(settings=_make_settings(app_env="development"))
    assert dev_default.retry_policy.max_retries == 0

    # Production no longer enables automatic retries unless explicitly configured.
    prod_default = AdzunaClient(settings=_make_settings(app_env="production"))
    assert prod_default.retry_policy == NO_RETRY_POLICY

    prod_explicit = AdzunaClient(
        settings=_make_settings(app_env="production", adzuna_enable_retries=True)
    )
    assert prod_explicit.retry_policy == DEFAULT_ADZUNA_RETRY_POLICY

    prod_bounded = AdzunaClient(
        settings=_make_settings(
            app_env="production",
            adzuna_enable_retries=True,
            adzuna_max_retries=1,
        )
    )
    assert prod_bounded.retry_policy.max_retries == 1

    explicit_dev = AdzunaClient(settings=_make_settings(app_env="development"), max_retries=2)
    assert explicit_dev.retry_policy.max_retries == 2

    disabled_prod = AdzunaClient(
        settings=_make_settings(app_env="production", adzuna_enable_retries=True),
        enable_retries=False,
    )
    assert disabled_prod.retry_policy.max_retries == 0

    with pytest.raises(AdzunaRequestValidationError):
        AdzunaClient(
            settings=_make_settings(),
            retry_policy=DEFAULT_ADZUNA_RETRY_POLICY,
            max_retries=2,
        )

    with pytest.raises(AdzunaRequestValidationError):
        AdzunaClient(settings=_make_settings(), enable_retries=False, max_retries=2)


# ---------------------------------------------------------------------------
# 2. Standalone execute_with_retry & Transient Classification Tests
# ---------------------------------------------------------------------------


def test_is_retryable_classification_and_standalone_execute_with_retry() -> None:
    assert is_retryable_adzuna_error(AdzunaRateLimitError("429", status_code=429, is_transient=True))
    assert is_retryable_adzuna_error(AdzunaHTTPError("503", status_code=503, is_transient=True))
    assert is_retryable_adzuna_error(AdzunaNetworkError("timeout", is_transient=True))
    assert not is_retryable_adzuna_error(AdzunaAuthError("401", status_code=401, is_transient=False))
    assert not is_retryable_adzuna_error(AdzunaHTTPError("400", status_code=400, is_transient=False))
    assert not is_retryable_adzuna_error(AdzunaRequestValidationError("bad", is_transient=False))
    assert not is_retryable_adzuna_error(AdzunaResponseFormatError("json", is_transient=False))

    attempts = 0
    recorded_delays: list[float] = []

    def flaky_op() -> str:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise AdzunaRateLimitError("rate limited", status_code=429, is_transient=True)
        return "ok"

    result = execute_with_retry(
        flaky_op,
        policy=RetryPolicy(max_retries=3, initial_delay_seconds=0.5, backoff_multiplier=2.0, max_delay_seconds=4.0),
        sleep_fn=recorded_delays.append,
    )
    assert result == "ok"
    assert attempts == 3
    assert recorded_delays == [0.5, 1.0]


# ---------------------------------------------------------------------------
# 3. Single & Multiple Transient Failures Followed by Success
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "first_failure",
    [
        lambda: requests.Timeout(f"timeout app_id={TEST_APP_ID}"),
        lambda: requests.ConnectionError(f"conn reset app_key={TEST_APP_KEY}"),
        lambda: _FakeResponse(status_code=429, reason="Too Many Requests", text="slow down"),
        lambda: _FakeResponse(status_code=500, reason="Internal Server Error"),
        lambda: _FakeResponse(status_code=503, reason="Service Unavailable"),
    ],
)
def test_single_transient_failure_then_success_repeats_identical_request(
    first_failure: Any,
) -> None:
    seen_calls: list[tuple[str, dict[str, Any], float]] = []
    delays: list[float] = []

    def fake_get(url: str, *, params: dict[str, Any], timeout: float) -> _FakeResponse:
        seen_calls.append((url, dict(params), timeout))
        if len(seen_calls) == 1:
            outcome = first_failure()
            if isinstance(outcome, Exception):
                raise outcome
            return outcome
        return _FakeResponse(status_code=200, json_data=_ok_payload())

    client = AdzunaClient(
        settings=_make_settings(),
        http_get=fake_get,
        enable_retries=True,
        sleep_fn=delays.append,
        timeout_seconds=12.0,
    )
    plan = _make_plan(max_days_old=14, results_per_page=30, target_posting_count=30)
    result = client.fetch_postings(plan, retrieval_key="r0_q0_p1")

    assert isinstance(result, AdzunaSearchResult)
    assert len(result.postings) == 1
    assert result.page == 1
    assert len(seen_calls) == 2
    assert delays == [1.0]
    assert seen_calls[0] == seen_calls[1]
    assert seen_calls[0][0] == f"{ADZUNA_API_BASE_URL}/in/search/1"
    assert seen_calls[0][1]["max_days_old"] == 14
    assert seen_calls[0][1]["results_per_page"] == 30
    assert seen_calls[0][2] == 12.0


def test_multiple_transient_failures_then_success_on_final_retry() -> None:
    events: list[Any] = [
        requests.Timeout("read timed out"),
        _FakeResponse(status_code=502, reason="Bad Gateway"),
        _FakeResponse(status_code=429, reason="Too Many Requests"),
        _FakeResponse(status_code=200, json_data=_ok_payload()),
    ]
    seen_calls: list[tuple[str, dict[str, Any]]] = []
    delays: list[float] = []

    def fake_get(url: str, *, params: dict[str, Any], timeout: float) -> _FakeResponse:
        idx = len(seen_calls)
        seen_calls.append((url, dict(params)))
        item = events[idx]
        if isinstance(item, Exception):
            raise item
        return item

    client = AdzunaClient(
        settings=_make_settings(),
        http_get=fake_get,
        retry_policy=RetryPolicy(
            max_retries=3,
            initial_delay_seconds=1.0,
            backoff_multiplier=2.0,
            max_delay_seconds=8.0,
        ),
        sleep_fn=delays.append,
    )
    result = client.fetch_postings(_make_plan())

    assert len(result.postings) == 1
    assert len(seen_calls) == 4
    assert delays == [1.0, 2.0, 4.0]
    assert all(call == seen_calls[0] for call in seen_calls)


# ---------------------------------------------------------------------------
# 4. Retry Exhaustion & Secret Redaction
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("failure_factory", "expected_cls", "expected_status"),
    [
        (
            lambda: _FakeResponse(
                status_code=429,
                reason="Too Many Requests",
                text=f"rate limit app_id={TEST_APP_ID}&app_key={TEST_APP_KEY}",
            ),
            AdzunaRateLimitError,
            429,
        ),
        (
            lambda: _FakeResponse(
                status_code=503,
                reason="Service Unavailable",
                text=f"gateway error app_key={TEST_APP_KEY}",
            ),
            AdzunaHTTPError,
            503,
        ),
        (
            lambda: requests.ConnectionError(
                f"dial failed for https://api.adzuna.com/v1/api/jobs/in/search/1?app_id={TEST_APP_ID}&app_key={TEST_APP_KEY}"
            ),
            AdzunaNetworkError,
            None,
        ),
    ],
)
def test_retry_exhaustion_stops_at_max_retries_with_redacted_typed_error(
    failure_factory: Any,
    expected_cls: type[Exception],
    expected_status: int | None,
) -> None:
    calls = 0
    delays: list[float] = []

    def always_fail(*_args: Any, **_kwargs: Any) -> _FakeResponse:
        nonlocal calls
        calls += 1
        outcome = failure_factory()
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    client = AdzunaClient(
        settings=_make_settings(),
        http_get=always_fail,
        retry_policy=RetryPolicy(
            max_retries=3,
            initial_delay_seconds=0.5,
            backoff_multiplier=2.0,
            max_delay_seconds=2.0,
        ),
        sleep_fn=delays.append,
    )

    with pytest.raises(expected_cls) as exc_info:
        client.fetch_postings(_make_plan())

    assert calls == 4  # 1 initial + 3 retries
    assert delays == [0.5, 1.0, 2.0]  # capped at max_delay_seconds=2.0; no sleep after 4th failure
    err = exc_info.value
    assert getattr(err, "status_code") == expected_status
    assert getattr(err, "is_transient") is True
    assert getattr(err, "attempts_made") == 4
    assert err.__cause__ is None
    assert "4 attempts" in str(err)
    assert TEST_APP_ID not in str(err)
    assert TEST_APP_KEY not in str(err)
    assert "[REDACTED]" in str(err)


# ---------------------------------------------------------------------------
# 5. Non-Transient Errors Must Never Be Retried
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status_code", "reason", "expected_cls"),
    [
        (400, "Bad Request", AdzunaHTTPError),
        (401, "Unauthorized", AdzunaAuthError),
        (403, "Forbidden", AdzunaAuthError),
        (404, "Not Found", AdzunaHTTPError),
    ],
)
def test_non_transient_http_4xx_errors_never_retry(
    status_code: int,
    reason: str,
    expected_cls: type[Exception],
) -> None:
    calls = 0
    delays: list[float] = []

    def fake_get(*_args: Any, **_kwargs: Any) -> _FakeResponse:
        nonlocal calls
        calls += 1
        return _FakeResponse(status_code=status_code, reason=reason, text=f"app_key={TEST_APP_KEY}")

    client = AdzunaClient(
        settings=_make_settings(),
        http_get=fake_get,
        max_retries=3,
        sleep_fn=delays.append,
    )
    with pytest.raises(expected_cls) as exc_info:
        client.fetch_postings(_make_plan())

    assert calls == 1
    assert delays == []
    assert getattr(exc_info.value, "is_transient") is False
    assert getattr(exc_info.value, "attempts_made") == 1
    assert TEST_APP_KEY not in str(exc_info.value)


def test_malformed_json_and_invalid_payload_never_retry() -> None:
    for response in (
        _FakeResponse(status_code=200, json_error=ValueError("invalid json")),
        _FakeResponse(status_code=200, json_data={"count": 10}),  # missing results
    ):
        calls = 0
        delays: list[float] = []

        def fake_get(*_args: Any, resp: _FakeResponse = response, **_kwargs: Any) -> _FakeResponse:
            nonlocal calls
            calls += 1
            return resp

        client = AdzunaClient(
            settings=_make_settings(),
            http_get=fake_get,
            max_retries=3,
            sleep_fn=delays.append,
        )
        with pytest.raises(AdzunaResponseFormatError) as exc_info:
            client.fetch_postings(_make_plan())

        assert calls == 1
        assert delays == []
        assert exc_info.value.is_transient is False
        assert exc_info.value.attempts_made == 1


def test_request_validation_errors_make_zero_attempts_and_zero_sleeps() -> None:
    calls = 0
    delays: list[float] = []

    def fail_if_called(*_args: Any, **_kwargs: Any) -> _FakeResponse:
        nonlocal calls
        calls += 1
        raise AssertionError("HTTP transport must not run on invalid request.")

    client = AdzunaClient(
        settings=_make_settings(),
        http_get=fail_if_called,
        max_retries=3,
        sleep_fn=delays.append,
    )

    with pytest.raises(AdzunaRequestValidationError):
        client.fetch_postings(_make_plan(), page=2)

    with pytest.raises(AdzunaRequestValidationError):
        client.fetch_postings(
            {
                "primary_query": "data analyst",
                "country_code": "jp",
                "location_filter": "Tokyo",
            }
        )

    assert calls == 0
    assert delays == []


@pytest.mark.parametrize(
    "transient_exc",
    [
        lambda: requests.ConnectTimeout(f"connect timed out app_id={TEST_APP_ID}"),
        lambda: requests.ReadTimeout(f"read timed out app_key={TEST_APP_KEY}"),
        lambda: _FakeResponse(status_code=504, reason="Gateway Timeout"),
    ],
)
def test_task62_connect_read_timeouts_and_504_respect_dev_no_retry_and_enabled_cap(
    transient_exc: Any,
) -> None:
    # Development default enforces NO_RETRY_POLICY unless explicitly enabled.
    dev_calls = 0

    def fail_dev(*_a: Any, **_kw: Any) -> _FakeResponse:
        nonlocal dev_calls
        dev_calls += 1
        outcome = transient_exc()
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    dev_client = AdzunaClient(settings=_make_settings(app_env="development"), http_get=fail_dev)
    assert dev_client.retry_policy == NO_RETRY_POLICY
    with pytest.raises((AdzunaNetworkError, AdzunaHTTPError)) as dev_err:
        dev_client.fetch_postings(_make_plan())
    assert dev_calls == 1
    assert TEST_APP_ID not in str(dev_err.value)
    assert TEST_APP_KEY not in str(dev_err.value)

    # With retries enabled, retry attempts stay bounded at max_retries.
    retry_calls = 0
    delays: list[float] = []

    def fail_then_recover(*_a: Any, **_kw: Any) -> _FakeResponse:
        nonlocal retry_calls
        retry_calls += 1
        if retry_calls <= 2:
            outcome = transient_exc()
            if isinstance(outcome, Exception):
                raise outcome
            return outcome
        return _FakeResponse(status_code=200, json_data=_ok_payload())

    retry_client = AdzunaClient(
        settings=_make_settings(app_env="development"),
        http_get=fail_then_recover,
        retry_policy=RetryPolicy(max_retries=2, initial_delay_seconds=0.25, backoff_multiplier=2.0, max_delay_seconds=1.0),
        sleep_fn=delays.append,
    )
    ok_res = retry_client.fetch_postings(_make_plan())
    assert len(ok_res.postings) == 1
    assert retry_calls == 3
    assert delays == [0.25, 0.5]


def test_task62_malformed_schema_missing_fields_and_empty_successful_response() -> None:
    calls = 0

    def empty_ok(*_a: Any, **_kw: Any) -> _FakeResponse:
        nonlocal calls
        calls += 1
        return _FakeResponse(status_code=200, json_data={"count": 0, "results": []})

    client_empty = AdzunaClient(settings=_make_settings(), http_get=empty_ok, max_retries=2)
    res_empty = client_empty.fetch_postings(_make_plan())
    assert res_empty.postings == []
    assert res_empty.api_total_count == 0
    assert calls == 1

    # Missing required fields inside result rows skip malformed items without crashing.
    partial_malformed = {
        "count": 3,
        "results": [
            {"title": "Missing ID"},
            {"id": "no-title-1"},
            {"id": "valid-1", "title": "Data Analyst", "company": {"display_name": "Acme"}},
        ],
    }
    client_partial = AdzunaClient(
        settings=_make_settings(),
        http_get=lambda *_a, **_kw: _FakeResponse(status_code=200, json_data=partial_malformed),
    )
    res_partial = client_partial.fetch_postings(_make_plan())
    assert res_partial.skipped_records_count == 2
    assert len(res_partial.postings) == 1
    assert res_partial.postings[0].posting_id == "valid-1"
    assert len(res_partial.parse_warnings) == 2

    # Top-level non-list 'results' fails fast as non-retryable AdzunaResponseFormatError.
    bad_schema_calls = 0

    def bad_schema(*_a: Any, **_kw: Any) -> _FakeResponse:
        nonlocal bad_schema_calls
        bad_schema_calls += 1
        return _FakeResponse(status_code=200, json_data={"count": 5, "results": {"unexpected": "dict"}})

    client_bad = AdzunaClient(settings=_make_settings(), http_get=bad_schema, max_retries=3)
    with pytest.raises(AdzunaResponseFormatError):
        client_bad.fetch_postings(_make_plan())
    assert bad_schema_calls == 1

