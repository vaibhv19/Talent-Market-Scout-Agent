"""Offline-testable Adzuna Jobs Search HTTP client, retry engine, and normalizer (Tasks 37–38).

Aligned with ``docs/DATA_CONTRACTS.md`` §2C, ``docs/NORMALIZATION_RULES.md`` §2.1–2.3,
and ``Decision D-01`` / ``Decision D-04`` / ``IMPLEMENTATION_ROADMAP.md`` Task 38:
- Reads credentials via ``Settings`` without hardcoding or leaking secrets.
- Enforces single-page retrieval (``page == 1``, ``results_per_page <= 50``) and
  pre-validates ``SearchPlan`` / ``country_code`` before making any HTTP call.
- Applies bounded exponential backoff ONLY to transient errors (network errors,
  timeouts, HTTP 429, and HTTP 5xx), repeating identical request parameters.
- Keeps automatic retries disabled by default in ``development`` unless explicitly
  configured, protecting limited Adzuna development quota (~22 calls remaining).
- Normalizes Adzuna payloads into ``PostingRecord`` without inventing missing values
  and maps ``salary_period`` across the six approved values (default ``"unknown"``).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime, timezone
import math
import time
from typing import Any, TypeVar
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator
import requests

from talent_scout.config.currencies import (
    COUNTRY_DEFAULT_CURRENCY,
    is_verified_iso_currency,
)
from talent_scout.config.settings import Settings, load_settings
from talent_scout.schemas.posting import (
    SALARY_PERIOD_VALUES,
    AdzunaSearchResult,
    PostingRecord,
    SalaryPeriod,
)
from talent_scout.schemas.request import WorkMode
from talent_scout.schemas.search import (
    D04_DEFAULT_TARGET_POSTING_COUNT,
    D04_MAX_PAGES_PER_ATTEMPT,
    D04_MAX_RESULTS_PER_PAGE,
    SUPPORTED_ADZUNA_COUNTRY_CODES,
    SearchPlan,
)
from talent_scout.utils.redaction import redact_secrets

ADZUNA_API_BASE_URL = "https://api.adzuna.com/v1/api/jobs"
DEFAULT_ADZUNA_TIMEOUT_SECONDS = 30.0
DEFAULT_ADZUNA_MAX_RETRIES = 3
MAX_ALLOWED_ADZUNA_RETRIES = 5
DEFAULT_ADZUNA_INITIAL_DELAY_SECONDS = 1.0
DEFAULT_ADZUNA_BACKOFF_MULTIPLIER = 2.0
DEFAULT_ADZUNA_MAX_DELAY_SECONDS = 8.0
_TRUNCATION_SUFFIXES: tuple[str, ...] = ("...", "…", "[...]")
_T = TypeVar("_T")

_SALARY_PERIOD_ALIASES: dict[str, SalaryPeriod] = {
    "hour": "hourly",
    "hours": "hourly",
    "hourly": "hourly",
    "hr": "hourly",
    "hrs": "hourly",
    "per hour": "hourly",
    "per_hour": "hourly",
    "/hr": "hourly",
    "/hour": "hourly",
    "an hour": "hourly",
    "day": "daily",
    "days": "daily",
    "daily": "daily",
    "pd": "daily",
    "per day": "daily",
    "per_day": "daily",
    "/day": "daily",
    "week": "weekly",
    "weeks": "weekly",
    "weekly": "weekly",
    "wk": "weekly",
    "wks": "weekly",
    "per week": "weekly",
    "per_week": "weekly",
    "/wk": "weekly",
    "/week": "weekly",
    "month": "monthly",
    "months": "monthly",
    "monthly": "monthly",
    "mo": "monthly",
    "mos": "monthly",
    "pcm": "monthly",
    "per month": "monthly",
    "per_month": "monthly",
    "/mo": "monthly",
    "/month": "monthly",
    "year": "annual",
    "years": "annual",
    "yearly": "annual",
    "annual": "annual",
    "annually": "annual",
    "yr": "annual",
    "yrs": "annual",
    "pa": "annual",
    "p.a.": "annual",
    "per year": "annual",
    "per_year": "annual",
    "per annum": "annual",
    "per_annum": "annual",
    "/yr": "annual",
    "/year": "annual",
    "unknown": "unknown",
}

_WORK_MODE_ALIASES: dict[str, WorkMode] = {
    "remote": "remote",
    "hybrid": "hybrid",
    "on-site": "on-site",
    "onsite": "on-site",
    "on site": "on-site",
    "on_site": "on-site",
}


# ---------------------------------------------------------------------------
# Typed Redacted Client Errors
# ---------------------------------------------------------------------------


class AdzunaClientError(RuntimeError):
    """Base error raised by ``AdzunaClient`` with guaranteed credential redaction."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        is_transient: bool = False,
        country_code: str | None = None,
        attempts_made: int = 1,
        secrets: tuple[str, ...] = (),
    ) -> None:
        safe_message = redact_secrets(message, secrets)
        super().__init__(safe_message)
        self.status_code = status_code
        self.is_transient = is_transient
        self.country_code = country_code
        self.attempts_made = attempts_made


class AdzunaRequestValidationError(AdzunaClientError):
    """Raised pre-call when ``SearchPlan``, ``country_code``, or ``D-04`` bounds fail."""


class AdzunaAuthError(AdzunaClientError):
    """Raised on Adzuna authentication/authorization failure (HTTP 401/403)."""


class AdzunaRateLimitError(AdzunaClientError):
    """Raised on Adzuna rate-limit response (HTTP 429; transient)."""


class AdzunaHTTPError(AdzunaClientError):
    """Raised on non-200 HTTP responses from Adzuna (4xx non-transient, 5xx transient)."""


class AdzunaNetworkError(AdzunaClientError):
    """Raised on transport timeout or connection errors from ``requests`` (transient)."""


class AdzunaResponseFormatError(AdzunaClientError):
    """Raised when Adzuna returns malformed JSON or an unexpected payload schema."""


# ---------------------------------------------------------------------------
# Normalization Helpers
# ---------------------------------------------------------------------------


def is_description_truncated(description: str) -> bool:
    """Return True if *description* ends with a known truncation marker."""
    if not isinstance(description, str):
        return False
    return description.rstrip().endswith(_TRUNCATION_SUFFIXES)


def parse_adzuna_datetime(raw: object) -> datetime | None:
    """Parse an ISO-8601 timestamp string into a UTC ``datetime`` or ``None``."""
    if not isinstance(raw, str) or not raw.strip():
        return None
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def normalize_salary_period(raw_period: object) -> SalaryPeriod:
    """Map source salary-period values onto the six D-01 ``SalaryPeriod`` literals.

    Missing, blank, or unrecognized values deterministically map to ``"unknown"`` so
    absent source metadata never silently turns into ``"annual"``.
    """
    if not isinstance(raw_period, str):
        return "unknown"
    key = " ".join(raw_period.strip().lower().split())
    if not key:
        return "unknown"
    if key in _SALARY_PERIOD_ALIASES:
        return _SALARY_PERIOD_ALIASES[key]
    if key in SALARY_PERIOD_VALUES:
        return key  # type: ignore[return-value]
    return "unknown"


def _extract_display_string(value: object) -> str | None:
    if isinstance(value, Mapping):
        raw = value.get("display_name")
        if isinstance(raw, str):
            stripped = raw.strip()
            return stripped or None
        return None
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    return None


def _extract_location_area(value: object) -> list[str]:
    if not isinstance(value, Mapping):
        return []
    raw_area = value.get("area")
    if not isinstance(raw_area, list):
        return []
    return [item.strip() for item in raw_area if isinstance(item, str) and item.strip()]


def _extract_category_label(value: object) -> str | None:
    if isinstance(value, Mapping):
        raw = value.get("label")
        if isinstance(raw, str):
            stripped = raw.strip()
            return stripped or None
        return None
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    return None


def _parse_optional_salary_bound(
    raw_value: object,
    *,
    field_name: str,
    posting_id: str,
    warnings: list[str],
) -> float | None:
    if raw_value is None or raw_value == "":
        return None
    if isinstance(raw_value, bool) or not isinstance(raw_value, (int, float)):
        warnings.append(
            f"Posting {posting_id}: ignored non-numeric {field_name}={raw_value!r}."
        )
        return None
    numeric = float(raw_value)
    if not math.isfinite(numeric) or numeric < 0.0:
        warnings.append(
            f"Posting {posting_id}: ignored invalid {field_name}={raw_value!r}."
        )
        return None
    return numeric


def _parse_optional_predicted_flag(
    raw_value: object,
    *,
    posting_id: str,
    warnings: list[str],
) -> bool | None:
    if raw_value is None or raw_value == "":
        return None
    if isinstance(raw_value, bool):
        return raw_value
    if isinstance(raw_value, int) and raw_value in (0, 1):
        return bool(raw_value)
    if isinstance(raw_value, str):
        lowered = raw_value.strip().lower()
        if lowered in {"1", "true"}:
            return True
        if lowered in {"0", "false"}:
            return False
        if lowered == "":
            return None
    warnings.append(
        f"Posting {posting_id}: unrecognized salary_is_predicted={raw_value!r}; kept as None."
    )
    return None


def _extract_raw_salary_period(raw: Mapping[str, object]) -> object:
    for key in ("salary_period", "pay_period", "salary_interval", "salary_type", "period"):
        value = raw.get(key)
        if value is not None and (not isinstance(value, str) or value.strip()):
            return value
    return None


def normalize_adzuna_posting(
    raw: Mapping[str, object],
    *,
    country_code: str,
    retrieval_key: str | None = None,
    warnings: list[str] | None = None,
) -> PostingRecord:
    """Convert one raw Adzuna job dict into a validated ``PostingRecord``.

    Raises ``ValueError`` when mandatory identity fields (``id`` or ``title``) are
    missing or blank so batch parsers can skip malformed rows with diagnostics.
    """
    if not isinstance(raw, Mapping):
        raise ValueError(f"Expected posting mapping, got {type(raw).__name__}.")

    local_warnings = warnings if warnings is not None else []

    raw_id = raw.get("id")
    if isinstance(raw_id, bool) or raw_id is None:
        raise ValueError("Adzuna posting missing required 'id' field.")
    if isinstance(raw_id, int):
        posting_id = str(raw_id)
    elif isinstance(raw_id, str) and raw_id.strip():
        posting_id = raw_id.strip()
    else:
        raise ValueError("Adzuna posting contains invalid or blank 'id' field.")

    raw_title = raw.get("title")
    if not isinstance(raw_title, str) or not raw_title.strip():
        raise ValueError(f"Posting {posting_id}: missing required 'title' field.")
    title = raw_title.strip()

    raw_description = raw.get("description")
    description = raw_description.strip() if isinstance(raw_description, str) else ""

    raw_contract_type = raw.get("contract_type")
    contract_type = (
        raw_contract_type.strip() or None if isinstance(raw_contract_type, str) else None
    )

    raw_contract_time = raw.get("contract_time")
    contract_time = (
        raw_contract_time.strip() or None if isinstance(raw_contract_time, str) else None
    )

    work_mode: WorkMode | None = None
    raw_work_mode = raw.get("work_mode")
    if isinstance(raw_work_mode, str) and raw_work_mode.strip():
        normalized_wm = " ".join(raw_work_mode.strip().lower().split())
        work_mode = _WORK_MODE_ALIASES.get(normalized_wm)
        if work_mode is None:
            local_warnings.append(
                f"Posting {posting_id}: unrecognized work_mode={raw_work_mode!r}; kept as None."
            )

    salary_min = _parse_optional_salary_bound(
        raw.get("salary_min"),
        field_name="salary_min",
        posting_id=posting_id,
        warnings=local_warnings,
    )
    salary_max = _parse_optional_salary_bound(
        raw.get("salary_max"),
        field_name="salary_max",
        posting_id=posting_id,
        warnings=local_warnings,
    )
    if salary_min is not None and salary_max is not None and salary_max < salary_min:
        local_warnings.append(
            f"Posting {posting_id}: inverted salary range ({salary_min}..{salary_max}); cleared both bounds."
        )
        salary_min = None
        salary_max = None

    salary_is_predicted = _parse_optional_predicted_flag(
        raw.get("salary_is_predicted"),
        posting_id=posting_id,
        warnings=local_warnings,
    )

    raw_currency = raw.get("salary_currency")
    if raw_currency is None or (isinstance(raw_currency, str) and not raw_currency.strip()):
        raw_currency = raw.get("currency")
    salary_currency: str | None = None
    if isinstance(raw_currency, str) and raw_currency.strip():
        candidate_currency = raw_currency.strip().upper()
        if is_verified_iso_currency(candidate_currency):
            salary_currency = candidate_currency
        else:
            local_warnings.append(
                f"Posting {posting_id}: invalid salary_currency={raw_currency!r}; kept as None."
            )
    elif raw_currency is not None and not isinstance(raw_currency, str):
        local_warnings.append(
            f"Posting {posting_id}: non-string salary_currency={raw_currency!r}; kept as None."
        )

    normalized_country = country_code.strip().lower()
    inferred_currency = COUNTRY_DEFAULT_CURRENCY.get(normalized_country)

    raw_period = _extract_raw_salary_period(raw)
    salary_period = normalize_salary_period(raw_period)
    if raw_period is not None and salary_period == "unknown":
        if not isinstance(raw_period, str) or raw_period.strip().lower() != "unknown":
            local_warnings.append(
                f"Posting {posting_id}: unrecognized salary_period={raw_period!r}; mapped to 'unknown'."
            )

    raw_url = raw.get("redirect_url")
    redirect_url: str | None = None
    if isinstance(raw_url, str) and raw_url.strip():
        candidate_url = raw_url.strip()
        parsed_url = urlparse(candidate_url)
        if parsed_url.scheme.lower() in {"http", "https"} and parsed_url.netloc:
            redirect_url = candidate_url
        else:
            local_warnings.append(
                f"Posting {posting_id}: invalid redirect_url={raw_url!r}; kept as None."
            )

    raw_created = raw.get("created")
    created_at = parse_adzuna_datetime(raw_created)
    if isinstance(raw_created, str) and raw_created.strip() and created_at is None:
        local_warnings.append(
            f"Posting {posting_id}: unparseable created timestamp={raw_created!r}; kept as None."
        )

    return PostingRecord(
        posting_id=posting_id,
        source="adzuna",
        retrieval_key=retrieval_key,
        title=title,
        company=_extract_display_string(raw.get("company")),
        location_display=_extract_display_string(raw.get("location")),
        location_area=_extract_location_area(raw.get("location")),
        description=description,
        description_truncated=is_description_truncated(description),
        contract_type=contract_type,
        contract_time=contract_time,
        work_mode=work_mode,
        category_label=_extract_category_label(raw.get("category")),
        salary_min=salary_min,
        salary_max=salary_max,
        salary_is_predicted=salary_is_predicted,
        salary_currency=salary_currency,
        inferred_currency=inferred_currency,
        salary_period=salary_period,
        redirect_url=redirect_url,
        created_at=created_at,
    )


def parse_adzuna_search_response(
    payload: object,
    *,
    plan: SearchPlan,
    page: int = D04_MAX_PAGES_PER_ATTEMPT,
    retrieval_key: str | None = None,
    secrets: tuple[str, ...] = (),
) -> AdzunaSearchResult:
    """Parse and validate a decoded Adzuna JSON response payload."""
    if not isinstance(payload, Mapping):
        raise AdzunaResponseFormatError(
            f"Expected JSON object from Adzuna, got {type(payload).__name__}.",
            country_code=plan.country_code,
            secrets=secrets,
        )

    if "results" not in payload or not isinstance(payload.get("results"), list):
        raise AdzunaResponseFormatError(
            "Adzuna response payload is missing a valid 'results' list.",
            country_code=plan.country_code,
            secrets=secrets,
        )

    raw_count = payload.get("count")
    api_total_count: int | None = None
    if raw_count is not None:
        if isinstance(raw_count, bool) or not isinstance(raw_count, int) or raw_count < 0:
            raise AdzunaResponseFormatError(
                f"Adzuna response 'count' must be a non-negative integer, got {raw_count!r}.",
                country_code=plan.country_code,
                secrets=secrets,
            )
        api_total_count = raw_count

    raw_results = payload["results"]
    postings: list[PostingRecord] = []
    warnings: list[str] = []
    skipped = 0

    for idx, item in enumerate(raw_results):
        item_warnings: list[str] = []
        try:
            record = normalize_adzuna_posting(
                item,
                country_code=plan.country_code,
                retrieval_key=retrieval_key,
                warnings=item_warnings,
            )
            postings.append(record)
            warnings.extend(redact_secrets(w, secrets) for w in item_warnings)
        except (ValueError, ValidationError) as exc:
            skipped += 1
            warnings.append(
                redact_secrets(f"Skipped malformed result[{idx}]: {exc}", secrets)
            )

    return AdzunaSearchResult(
        retrieval_key=retrieval_key,
        country_code=plan.country_code,
        query=plan.primary_query,
        location_filter=plan.location_filter,
        page=page,
        results_per_page=plan.results_per_page,
        api_total_count=api_total_count,
        postings=postings,
        skipped_records_count=skipped,
        parse_warnings=warnings,
    )


# ---------------------------------------------------------------------------
# Bounded Exponential-Backoff Retry Policy & Helpers (Task 38)
# ---------------------------------------------------------------------------


class RetryPolicy(BaseModel):
    """Bounded exponential-backoff policy for transient Adzuna HTTP/network errors."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    max_retries: int = Field(
        default=DEFAULT_ADZUNA_MAX_RETRIES,
        ge=0,
        le=MAX_ALLOWED_ADZUNA_RETRIES,
    )
    initial_delay_seconds: float = Field(
        default=DEFAULT_ADZUNA_INITIAL_DELAY_SECONDS,
        ge=0.0,
        le=60.0,
    )
    backoff_multiplier: float = Field(
        default=DEFAULT_ADZUNA_BACKOFF_MULTIPLIER,
        ge=1.0,
        le=10.0,
    )
    max_delay_seconds: float = Field(
        default=DEFAULT_ADZUNA_MAX_DELAY_SECONDS,
        ge=0.0,
        le=120.0,
    )

    @field_validator("max_retries", mode="before")
    @classmethod
    def _reject_bool_max_retries(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("max_retries cannot be a boolean.")
        return value

    @field_validator(
        "initial_delay_seconds",
        "backoff_multiplier",
        "max_delay_seconds",
        mode="before",
    )
    @classmethod
    def _reject_bool_or_non_finite_floats(cls, value: object, info: object) -> object:
        field_name = getattr(info, "field_name", "delay")
        if isinstance(value, bool):
            raise ValueError(f"{field_name} cannot be a boolean.")
        if isinstance(value, (int, float)) and not math.isfinite(float(value)):
            raise ValueError(f"{field_name} must be finite.")
        return value

    @model_validator(mode="after")
    def _validate_delay_order(self) -> RetryPolicy:
        if self.max_delay_seconds < self.initial_delay_seconds:
            raise ValueError(
                f"max_delay_seconds ({self.max_delay_seconds}) must be >= "
                f"initial_delay_seconds ({self.initial_delay_seconds})."
            )
        return self


NO_RETRY_POLICY = RetryPolicy(
    max_retries=0,
    initial_delay_seconds=DEFAULT_ADZUNA_INITIAL_DELAY_SECONDS,
    backoff_multiplier=DEFAULT_ADZUNA_BACKOFF_MULTIPLIER,
    max_delay_seconds=DEFAULT_ADZUNA_MAX_DELAY_SECONDS,
)

DEFAULT_ADZUNA_RETRY_POLICY = RetryPolicy(
    max_retries=DEFAULT_ADZUNA_MAX_RETRIES,
    initial_delay_seconds=DEFAULT_ADZUNA_INITIAL_DELAY_SECONDS,
    backoff_multiplier=DEFAULT_ADZUNA_BACKOFF_MULTIPLIER,
    max_delay_seconds=DEFAULT_ADZUNA_MAX_DELAY_SECONDS,
)


def compute_backoff_delay(
    retry_attempt: int,
    *,
    initial_delay_seconds: float = DEFAULT_ADZUNA_INITIAL_DELAY_SECONDS,
    backoff_multiplier: float = DEFAULT_ADZUNA_BACKOFF_MULTIPLIER,
    max_delay_seconds: float = DEFAULT_ADZUNA_MAX_DELAY_SECONDS,
) -> float:
    """Return deterministic exponential backoff delay in seconds for 1-based *retry_attempt*."""
    if isinstance(retry_attempt, bool) or not isinstance(retry_attempt, int) or retry_attempt < 1:
        raise ValueError("retry_attempt must be an integer >= 1.")
    raw_delay = float(initial_delay_seconds) * (float(backoff_multiplier) ** (retry_attempt - 1))
    return min(raw_delay, float(max_delay_seconds))


def is_retryable_adzuna_error(exc: BaseException) -> bool:
    """Return True strictly for transient ``AdzunaClientError`` instances."""
    return isinstance(exc, AdzunaClientError) and bool(exc.is_transient)


def execute_with_retry(
    operation: Callable[[], _T],
    *,
    policy: RetryPolicy,
    sleep_fn: Callable[[float], None] = time.sleep,
    secrets: tuple[str, ...] = (),
) -> _T:
    """Execute *operation* with bounded exponential backoff on transient ``AdzunaClientError``s."""
    total_attempts_allowed = 1 + policy.max_retries
    for attempt_idx in range(1, total_attempts_allowed + 1):
        try:
            return operation()
        except AdzunaClientError as exc:
            exc.attempts_made = attempt_idx
            if not is_retryable_adzuna_error(exc):
                raise
            if attempt_idx > policy.max_retries:
                if policy.max_retries == 0:
                    raise
                exhaustion_msg = (
                    f"{exc} (exhausted {policy.max_retries} retries across {attempt_idx} attempts)"
                )
                raise type(exc)(
                    exhaustion_msg,
                    status_code=exc.status_code,
                    is_transient=True,
                    country_code=exc.country_code,
                    attempts_made=attempt_idx,
                    secrets=secrets,
                ) from None

            delay = compute_backoff_delay(
                attempt_idx,
                initial_delay_seconds=policy.initial_delay_seconds,
                backoff_multiplier=policy.backoff_multiplier,
                max_delay_seconds=policy.max_delay_seconds,
            )
            sleep_fn(delay)

    raise AssertionError("Unreachable retry loop state.")


# ---------------------------------------------------------------------------
# Adzuna HTTP Client (Tasks 37–38 — Bounded Retry, D-04 Single-Page)
# ---------------------------------------------------------------------------


class AdzunaClient:
    """Synchronous, D-04-bounded Adzuna Jobs Search client with retry and secret redaction."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        timeout_seconds: float = DEFAULT_ADZUNA_TIMEOUT_SECONDS,
        base_url: str = ADZUNA_API_BASE_URL,
        http_get: Callable[..., Any] | None = None,
        session: requests.Session | None = None,
        retry_policy: RetryPolicy | None = None,
        max_retries: int | None = None,
        enable_retries: bool | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float)):
            raise AdzunaRequestValidationError("timeout_seconds must be a positive finite number.")
        timeout_val = float(timeout_seconds)
        if not math.isfinite(timeout_val) or timeout_val <= 0.0:
            raise AdzunaRequestValidationError("timeout_seconds must be greater than 0.")

        if not isinstance(base_url, str) or not base_url.strip():
            raise AdzunaRequestValidationError("base_url must be a non-empty HTTPS URL.")
        cleaned_base = base_url.strip().rstrip("/")
        parsed_base = urlparse(cleaned_base)
        if parsed_base.scheme.lower() != "https" or not parsed_base.netloc:
            raise AdzunaRequestValidationError("base_url must use https:// with a valid host.")

        if not callable(sleep_fn):
            raise AdzunaRequestValidationError("sleep_fn must be callable.")

        resolved_settings = settings if settings is not None else load_settings()
        resolved_policy = self._resolve_retry_policy(
            settings=resolved_settings,
            retry_policy=retry_policy,
            max_retries=max_retries,
            enable_retries=enable_retries,
        )

        self._settings = resolved_settings
        self._timeout_seconds = timeout_val
        self._base_url = cleaned_base
        self._http_get = http_get
        self._session = session
        self._retry_policy = resolved_policy
        self._sleep_fn = sleep_fn

    @staticmethod
    def _resolve_retry_policy(
        *,
        settings: Settings,
        retry_policy: RetryPolicy | None,
        max_retries: int | None,
        enable_retries: bool | None,
    ) -> RetryPolicy:
        if retry_policy is not None and max_retries is not None:
            raise AdzunaRequestValidationError(
                "Specify either retry_policy or max_retries, not both."
            )
        if enable_retries is False and (
            (retry_policy is not None and retry_policy.max_retries > 0)
            or (max_retries is not None and max_retries > 0)
        ):
            raise AdzunaRequestValidationError(
                "enable_retries=False conflicts with positive max_retries/retry_policy."
            )
        if enable_retries is False:
            return NO_RETRY_POLICY
        if retry_policy is not None:
            if not isinstance(retry_policy, RetryPolicy):
                try:
                    return RetryPolicy.model_validate(retry_policy)
                except ValidationError as exc:
                    raise AdzunaRequestValidationError(f"Invalid retry_policy: {exc}") from None
            return retry_policy
        if max_retries is not None:
            try:
                return RetryPolicy(max_retries=max_retries)
            except ValidationError as exc:
                raise AdzunaRequestValidationError(f"Invalid max_retries: {exc}") from None
        if enable_retries is True:
            return DEFAULT_ADZUNA_RETRY_POLICY
        if settings.adzuna_enable_retries:
            if settings.adzuna_max_retries is not None:
                return RetryPolicy(max_retries=settings.adzuna_max_retries)
            return DEFAULT_ADZUNA_RETRY_POLICY
        # Automatic retries remain disabled across all environments (including production)
        # unless explicitly enabled via ADZUNA_ENABLE_RETRIES=true or constructor args.
        return NO_RETRY_POLICY

    @property
    def timeout_seconds(self) -> float:
        """Return the configured per-request HTTP timeout in seconds."""
        return self._timeout_seconds

    @property
    def base_url(self) -> str:
        """Return the configured Adzuna Jobs API base URL."""
        return self._base_url

    @property
    def retry_policy(self) -> RetryPolicy:
        """Return the active retry policy governing transient Adzuna failures."""
        return self._retry_policy

    def _secrets(self) -> tuple[str, ...]:
        return self._settings.secret_values()

    def _validate_plan_and_page(
        self,
        plan: SearchPlan | Mapping[str, object],
        *,
        page: int,
    ) -> SearchPlan:
        if isinstance(page, bool) or not isinstance(page, int) or page != D04_MAX_PAGES_PER_ATTEMPT:
            raise AdzunaRequestValidationError(
                f"Decision D-04 restricts retrieval to page={D04_MAX_PAGES_PER_ATTEMPT}; got {page!r}.",
                secrets=self._secrets(),
            )

        try:
            validated = plan if isinstance(plan, SearchPlan) else SearchPlan.model_validate(plan)
        except ValidationError as exc:
            raise AdzunaRequestValidationError(
                f"Invalid SearchPlan for Adzuna retrieval: {exc}",
                secrets=self._secrets(),
            ) from None

        if validated.country_code not in SUPPORTED_ADZUNA_COUNTRY_CODES:
            raise AdzunaRequestValidationError(
                f"Unsupported Adzuna country_code {validated.country_code!r}.",
                country_code=validated.country_code,
                secrets=self._secrets(),
            )

        if not (1 <= validated.results_per_page <= D04_MAX_RESULTS_PER_PAGE):
            raise AdzunaRequestValidationError(
                f"Decision D-04 limits results_per_page to 1..{D04_MAX_RESULTS_PER_PAGE}.",
                country_code=validated.country_code,
                secrets=self._secrets(),
            )

        if not (1 <= validated.target_posting_count <= D04_DEFAULT_TARGET_POSTING_COUNT):
            raise AdzunaRequestValidationError(
                f"Decision D-04 limits target_posting_count to 1..{D04_DEFAULT_TARGET_POSTING_COUNT}.",
                country_code=validated.country_code,
                secrets=self._secrets(),
            )

        return validated

    def build_endpoint(
        self,
        country_code: str,
        *,
        page: int = D04_MAX_PAGES_PER_ATTEMPT,
    ) -> str:
        """Build and validate the single-page Adzuna search URL for *country_code*."""
        if not isinstance(country_code, str) or not country_code.strip():
            raise AdzunaRequestValidationError("country_code is required.")
        normalized_country = country_code.strip().lower()
        if normalized_country not in SUPPORTED_ADZUNA_COUNTRY_CODES:
            raise AdzunaRequestValidationError(
                f"Unsupported Adzuna country_code {normalized_country!r}.",
                country_code=normalized_country,
            )
        if isinstance(page, bool) or not isinstance(page, int) or page != D04_MAX_PAGES_PER_ATTEMPT:
            raise AdzunaRequestValidationError(
                f"Decision D-04 restricts retrieval to page={D04_MAX_PAGES_PER_ATTEMPT}; got {page!r}.",
                country_code=normalized_country,
            )
        return f"{self._base_url}/{normalized_country}/search/{page}"

    def build_request_params(self, plan: SearchPlan) -> dict[str, str | int]:
        """Build authenticated Adzuna query parameters from a validated ``SearchPlan``."""
        validated = self._validate_plan_and_page(plan, page=D04_MAX_PAGES_PER_ATTEMPT)
        params: dict[str, str | int] = {
            "app_id": self._settings.adzuna_app_id.get_secret_value(),
            "app_key": self._settings.adzuna_app_key.get_secret_value(),
            "what": validated.primary_query,
            "where": validated.location_filter,
            "results_per_page": min(validated.results_per_page, D04_MAX_RESULTS_PER_PAGE),
        }
        if validated.max_days_old is not None:
            params["max_days_old"] = validated.max_days_old
        return params

    def _dispatch_get(self, endpoint: str, *, params: Mapping[str, str | int]) -> Any:
        getter = (
            self._http_get
            if self._http_get is not None
            else (self._session.get if self._session is not None else requests.get)
        )
        return getter(endpoint, params=params, timeout=self._timeout_seconds)

    def _fetch_once(
        self,
        *,
        validated_plan: SearchPlan,
        endpoint: str,
        params: Mapping[str, str | int],
        page: int,
        retrieval_key: str | None,
        secrets: tuple[str, ...],
    ) -> AdzunaSearchResult:
        try:
            response = self._dispatch_get(endpoint, params=params)
        except requests.Timeout as exc:
            raise AdzunaNetworkError(
                f"Adzuna request timed out after {self._timeout_seconds:.1f}s for {endpoint}: {exc}",
                is_transient=True,
                country_code=validated_plan.country_code,
                secrets=secrets,
            ) from None
        except requests.RequestException as exc:
            raise AdzunaNetworkError(
                f"Adzuna transport error ({type(exc).__name__}) for {endpoint}: {exc}",
                is_transient=True,
                country_code=validated_plan.country_code,
                secrets=secrets,
            ) from None

        status_code = getattr(response, "status_code", None)
        if isinstance(status_code, bool) or not isinstance(status_code, int):
            raise AdzunaResponseFormatError(
                f"Adzuna HTTP response missing integer status_code from {endpoint}.",
                country_code=validated_plan.country_code,
                secrets=secrets,
            )

        if status_code != 200:
            raw_body = getattr(response, "text", "")
            snippet = (
                redact_secrets(raw_body[:300], secrets)
                if isinstance(raw_body, str) and raw_body
                else ""
            )
            reason = getattr(response, "reason", "") or "HTTP Error"
            detail = f"Adzuna HTTP {status_code} ({reason}) for {endpoint}."
            if snippet:
                detail = f"{detail} Body: {snippet}"

            if status_code in (401, 403):
                raise AdzunaAuthError(
                    detail,
                    status_code=status_code,
                    is_transient=False,
                    country_code=validated_plan.country_code,
                    secrets=secrets,
                )
            if status_code == 429:
                raise AdzunaRateLimitError(
                    detail,
                    status_code=status_code,
                    is_transient=True,
                    country_code=validated_plan.country_code,
                    secrets=secrets,
                )
            raise AdzunaHTTPError(
                detail,
                status_code=status_code,
                is_transient=status_code >= 500,
                country_code=validated_plan.country_code,
                secrets=secrets,
            )

        try:
            payload = response.json()
        except (ValueError, TypeError, AttributeError) as exc:
            raise AdzunaResponseFormatError(
                f"Adzuna returned malformed JSON from {endpoint}: {exc}",
                status_code=status_code,
                is_transient=False,
                country_code=validated_plan.country_code,
                secrets=secrets,
            ) from None

        return parse_adzuna_search_response(
            payload,
            plan=validated_plan,
            page=page,
            retrieval_key=retrieval_key,
            secrets=secrets,
        )

    def fetch_postings(
        self,
        plan: SearchPlan | Mapping[str, object],
        *,
        page: int = D04_MAX_PAGES_PER_ATTEMPT,
        retrieval_key: str | None = None,
    ) -> AdzunaSearchResult:
        """Execute a D-04-bounded Adzuna GET request with configured transient retries."""
        secrets = self._secrets()
        validated_plan = self._validate_plan_and_page(plan, page=page)
        endpoint = self.build_endpoint(validated_plan.country_code, page=page)
        params = self.build_request_params(validated_plan)

        return execute_with_retry(
            lambda: self._fetch_once(
                validated_plan=validated_plan,
                endpoint=endpoint,
                params=params,
                page=page,
                retrieval_key=retrieval_key,
                secrets=secrets,
            ),
            policy=self._retry_policy,
            sleep_fn=self._sleep_fn,
            secrets=secrets,
        )
