"""Offline unit tests for Task 39 Adzuna @tool wrapper and Gemini model binding."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from langchain_core.tools import BaseTool
from pydantic import SecretStr, ValidationError
import pytest

from talent_scout.config.settings import Settings
from talent_scout.services import (
    LLMConfigurationError,
    bind_adzuna_tool_to_model,
    create_bound_adzuna_model,
    create_gemini_chat_model,
)
from talent_scout.tools import (
    ADZUNA_SEARCH_TOOL_NAME,
    NO_RETRY_POLICY,
    AdzunaClient,
    AdzunaRateLimitError,
    AdzunaSearchToolInput,
    create_adzuna_search_tool,
    validate_adzuna_tool_args,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
BANGALORE_FIXTURE = REPO_ROOT / "tests" / "fixtures" / "adzuna" / "in_data_analyst_bangalore.json"
FAKE_GEMINI_KEY = "AIzaSyFakeGeminiBindingKey1234567890"


def _make_settings() -> Settings:
    return Settings(
        adzuna_app_id=SecretStr("tool_test_app_id"),
        adzuna_app_key=SecretStr("tool_test_app_key"),
        gemini_api_key=SecretStr(FAKE_GEMINI_KEY),
    )


class _FakeResponse:
    def __init__(self, *, status_code: int = 200, json_data: Any = None, text: str = "") -> None:
        self.status_code = status_code
        self.reason = "OK" if status_code == 200 else "Error"
        self._json_data = json_data
        self.text = text

    def json(self) -> Any:
        return self._json_data


class _FakeModelWithBind:
    def __init__(self, **kwargs: Any) -> None:
        self.init_kwargs = kwargs
        self.bound_tools: list[Any] = []
        self.bind_kwargs: dict[str, Any] = {}

    def bind_tools(self, tools: list[Any], **kwargs: Any) -> _FakeModelWithBind:
        clone = _FakeModelWithBind(**self.init_kwargs)
        clone.bound_tools = list(tools)
        clone.bind_kwargs = dict(kwargs)
        return clone


def test_adzuna_tool_input_schema_validation_and_d04_bounds() -> None:
    parsed = AdzunaSearchToolInput(
        country_code="IN",
        primary_query="  data analyst  ",
        location_filter="  Bangalore  ",
        results_per_page=50,
        max_days_old=30,
        retrieval_key=" r0_q0_p1 ",
    )
    assert parsed.country_code == "in"
    assert parsed.primary_query == "data analyst"
    assert parsed.location_filter == "Bangalore"
    assert parsed.page == 1
    assert parsed.retrieval_key == "r0_q0_p1"

    plan = parsed.to_search_plan()
    assert plan.primary_query == "data analyst"
    assert plan.results_per_page == 50
    assert plan.target_posting_count == 50
    assert plan.country_code == "in"

    for bad_args in (
        {"country_code": "jp", "primary_query": "data analyst", "location_filter": "Tokyo"},
        {"country_code": "in", "primary_query": "", "location_filter": "Bangalore"},
        {"country_code": "in", "primary_query": "data analyst", "location_filter": "Bangalore", "results_per_page": 51},
        {"country_code": "in", "primary_query": "data analyst", "location_filter": "Bangalore", "page": 2},
        {"country_code": "in", "primary_query": "data analyst", "location_filter": "Bangalore", "results_per_page": True},
        {"country_code": "in", "primary_query": "data analyst", "location_filter": "Bangalore", "extra_param": "x"},
    ):
        with pytest.raises(ValidationError):
            validate_adzuna_tool_args(bad_args)


def test_create_adzuna_search_tool_executes_client_offline_with_fixture() -> None:
    payload = json.loads(BANGALORE_FIXTURE.read_text(encoding="utf-8"))
    http_calls = 0

    def fake_get(url: str, *, params: dict[str, Any], timeout: float) -> _FakeResponse:
        nonlocal http_calls
        http_calls += 1
        assert url.endswith("/in/search/1")
        assert params["what"] == "data analyst"
        assert params["where"] == "Bangalore"
        assert params["results_per_page"] == 50
        return _FakeResponse(status_code=200, json_data=payload)

    client = AdzunaClient(settings=_make_settings(), http_get=fake_get)
    assert client.retry_policy == NO_RETRY_POLICY

    tool = create_adzuna_search_tool(client=client)
    assert isinstance(tool, BaseTool)
    assert tool.name == ADZUNA_SEARCH_TOOL_NAME
    assert tool.args_schema is AdzunaSearchToolInput

    raw_output = tool.invoke(
        {
            "country_code": "in",
            "primary_query": "data analyst",
            "location_filter": "Bangalore",
            "results_per_page": 50,
            "retrieval_key": "r0_q0_p1",
        }
    )

    assert http_calls == 1
    assert raw_output["country_code"] == "in"
    assert raw_output["page"] == 1
    assert raw_output["api_total_count"] == 634
    assert raw_output["retrieval_key"] == "r0_q0_p1"
    assert len(raw_output["postings"]) == 50


def test_adzuna_tool_preserves_typed_client_errors_and_no_retry_boundary() -> None:
    http_calls = 0

    def fake_429(*_args: Any, **_kwargs: Any) -> _FakeResponse:
        nonlocal http_calls
        http_calls += 1
        return _FakeResponse(status_code=429, text="Rate limited")

    client = AdzunaClient(settings=_make_settings(), http_get=fake_429)
    tool = create_adzuna_search_tool(client=client)

    with pytest.raises(AdzunaRateLimitError):
        tool.invoke(
            {
                "country_code": "in",
                "primary_query": "data analyst",
                "location_filter": "Bangalore",
            }
        )
    assert http_calls == 1


def test_create_gemini_model_and_bind_adzuna_tool_offline() -> None:
    model = create_gemini_chat_model(
        settings=_make_settings(),
        model_cls=_FakeModelWithBind,
    )
    assert model.init_kwargs["model"] == "gemini-3.5-flash-lite"
    assert model.init_kwargs["google_api_key"] == FAKE_GEMINI_KEY
    assert model.init_kwargs["temperature"] == 0.0
    assert model.init_kwargs["max_retries"] == 1

    bound_model, tool = create_bound_adzuna_model(
        settings=_make_settings(),
        client=AdzunaClient(settings=_make_settings()),
        model=model,
        tool_choice="any",
    )
    assert len(bound_model.bound_tools) == 1
    assert bound_model.bound_tools[0] is tool
    assert bound_model.bound_tools[0].name == ADZUNA_SEARCH_TOOL_NAME
    assert bound_model.bind_kwargs == {"tool_choice": "any"}


def test_llm_helper_rejects_invalid_model_and_redacts_api_key() -> None:
    def exploding_model_cls(**_kwargs: Any) -> Any:
        raise RuntimeError(f"Bad init with key={FAKE_GEMINI_KEY}")

    with pytest.raises(LLMConfigurationError) as exc_info:
        create_gemini_chat_model(settings=_make_settings(), model_cls=exploding_model_cls)
    assert FAKE_GEMINI_KEY not in str(exc_info.value)
    assert "[REDACTED]" in str(exc_info.value)

    with pytest.raises(LLMConfigurationError):
        bind_adzuna_tool_to_model(object(), adzuna_tool=create_adzuna_search_tool())


def test_adzuna_tool_validation_errors_redact_secrets_on_direct_and_langchain_paths() -> None:
    settings = _make_settings()
    client = AdzunaClient(settings=settings, http_get=lambda *_a, **_kw: _FakeResponse())
    tool = create_adzuna_search_tool(client=client, settings=settings)

    secret_probe = "tool_test_app_key"
    bad_country_args = {
        "country_code": secret_probe,
        "primary_query": f"data analyst app_key={secret_probe}",
        "location_filter": "Bangalore",
        "results_per_page": 99,
    }

    # Direct search_adzuna_jobs call redacts configured secrets and raw input while keeping locations.
    with pytest.raises(ValueError) as direct_exc:
        tool.func(**bad_country_args)
    direct_msg = str(direct_exc.value)
    assert direct_msg.startswith("Invalid Adzuna tool arguments:")
    assert "country_code:" in direct_msg
    assert "results_per_page:" in direct_msg
    assert "Unsupported Adzuna country_code" in direct_msg
    assert secret_probe not in direct_msg
    assert FAKE_GEMINI_KEY not in direct_msg

    # LangChain tool.invoke path also enforces safe validation formatting without raw input leaks.
    with pytest.raises(ValueError) as invoke_exc:
        tool.invoke(bad_country_args)
    invoke_msg = str(invoke_exc.value)
    assert invoke_msg.startswith("Invalid Adzuna tool arguments:")
    assert "country_code:" in invoke_msg
    assert "results_per_page:" in invoke_msg
    assert secret_probe not in invoke_msg
    assert FAKE_GEMINI_KEY not in invoke_msg

    # Validator helper keeps ValidationError contract and no longer echoes raw country strings.
    with pytest.raises(ValidationError) as validator_exc:
        validate_adzuna_tool_args(
            {
                "country_code": f"Bearer {FAKE_GEMINI_KEY}",
                "primary_query": "data analyst",
                "location_filter": "Bangalore",
            }
        )
    assert "Unsupported Adzuna country_code;" in str(validator_exc.value)
    assert f"Unsupported Adzuna country_code 'bearer" not in str(validator_exc.value).lower()
    assert FAKE_GEMINI_KEY not in str(validator_exc.value)
    assert FAKE_GEMINI_KEY not in repr(validator_exc.value.errors())


def test_adzuna_tool_hides_unrecognized_extra_key_names_without_configured_secrets() -> None:
    # client=None, settings=None ensures no configured secret list aids masking.
    tool = create_adzuna_search_tool(client=None, settings=None)
    secret_extra_key = "unconfigured_secret_key_xyz_987"
    secret_extra_val = "raw_credential_payload_abc_654"
    payload = {
        "country_code": "in",
        "primary_query": "data analyst",
        "location_filter": "Bangalore",
        secret_extra_key: secret_extra_val,
    }

    with pytest.raises(ValueError) as invoke_exc:
        tool.invoke(payload)
    invoke_msg = str(invoke_exc.value)
    assert "arguments: Extra inputs are not permitted" in invoke_msg
    assert secret_extra_key not in invoke_msg
    assert secret_extra_val not in invoke_msg

    # validate_adzuna_tool_args preserves ValidationError while scrubbing multi-field secrets & extra keys.
    with pytest.raises(ValidationError) as multi_exc:
        validate_adzuna_tool_args(
            {
                "country_code": "nonexistent_secret_cc",
                "primary_query": "",
                "results_per_page": "bad_secret_int_value",
                secret_extra_key: secret_extra_val,
            }
        )
    multi_str = str(multi_exc.value)
    multi_errs = repr(multi_exc.value.errors())
    assert "country_code" in multi_str
    assert "primary_query" in multi_str
    assert "results_per_page" in multi_str
    assert "arguments" in multi_str
    for leaked in (
        "nonexistent_secret_cc",
        "bad_secret_int_value",
        secret_extra_key,
        secret_extra_val,
    ):
        assert leaked not in multi_str
        assert leaked not in multi_errs
