"""Offline unit tests for Task 26 configuration, secret redaction, and ISO-4217 allowlist."""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest

from talent_scout.config import (
    DEFAULT_GEMINI_MODEL,
    ISO_4217_ALLOWLIST_VERSION,
    ISO_4217_CIRCULATING_CODES,
    ISO_4217_FUND_CODES,
    ISO_4217_LIST_ONE_CODES,
    ISO_4217_PRECIOUS_METAL_CODES,
    ISO_4217_SOURCE_SHA256,
    ISO_4217_SPECIAL_CODES,
    ISO_4217_SUPRANATIONAL_AND_UNIT_CODES,
    VERIFIED_ISO_CURRENCY_CODES,
    ConfigError,
    classify_iso_currency,
    is_verified_iso_currency,
    load_settings,
)
from talent_scout.utils import (
    REDACTED_PLACEHOLDER,
    SecretRedactingFilter,
    redact_exception,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
LIST_ONE_XML = REPO_ROOT / "data" / "reference" / "list-one.xml"


def _set_valid_dummy_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADZUNA_APP_ID", "dummy-adzuna-id-12345")
    monkeypatch.setenv("ADZUNA_APP_KEY", "dummy-adzuna-secret-67890")
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-gemini-secret-abcde")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("LOG_LEVEL", raising=False)


def test_load_settings_success_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_valid_dummy_env(monkeypatch)
    settings = load_settings(env_file=None)

    assert settings.adzuna_app_id.get_secret_value() == "dummy-adzuna-id-12345"
    assert settings.adzuna_app_key.get_secret_value() == "dummy-adzuna-secret-67890"
    assert settings.gemini_api_key.get_secret_value() == "dummy-gemini-secret-abcde"
    assert settings.gemini_model == DEFAULT_GEMINI_MODEL
    assert settings.app_env == "development"
    assert settings.log_level == "INFO"
    assert settings.iso_4217_allowlist_version == ISO_4217_ALLOWLIST_VERSION


def test_load_settings_custom_gemini_model_and_dotenv_file(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    for key in ("ADZUNA_APP_ID", "ADZUNA_APP_KEY", "GEMINI_API_KEY", "GEMINI_MODEL", "APP_ENV", "LOG_LEVEL"):
        monkeypatch.delenv(key, raising=False)

    dummy_env = tmp_path / ".env"
    dummy_env.write_text(
        "\n".join(
            [
                "ADZUNA_APP_ID=file-id-111",
                "ADZUNA_APP_KEY=file-key-222",
                "GEMINI_API_KEY=file-gemini-333",
                "GEMINI_MODEL=gemini-custom-test-model",
                "APP_ENV=staging",
                "LOG_LEVEL=debug",
            ]
        ),
        encoding="utf-8",
    )

    settings = load_settings(env_file=dummy_env)
    assert settings.gemini_model == "gemini-custom-test-model"
    assert settings.app_env == "staging"
    assert settings.log_level == "DEBUG"
    assert settings.adzuna_app_id.get_secret_value() == "file-id-111"


@pytest.mark.parametrize("missing_var", ["ADZUNA_APP_ID", "ADZUNA_APP_KEY", "GEMINI_API_KEY"])
def test_load_settings_missing_required_variable(
    monkeypatch: pytest.MonkeyPatch,
    missing_var: str,
) -> None:
    _set_valid_dummy_env(monkeypatch)
    monkeypatch.delenv(missing_var, raising=False)

    with pytest.raises(ConfigError) as exc_info:
        load_settings(env_file=None)

    message = str(exc_info.value)
    assert missing_var in message
    assert "dummy-adzuna-id-12345" not in message
    assert "dummy-adzuna-secret-67890" not in message
    assert "dummy-gemini-secret-abcde" not in message


@pytest.mark.parametrize("blank_var", ["ADZUNA_APP_ID", "ADZUNA_APP_KEY", "GEMINI_API_KEY"])
def test_load_settings_blank_required_variable_fails(
    monkeypatch: pytest.MonkeyPatch,
    blank_var: str,
) -> None:
    _set_valid_dummy_env(monkeypatch)
    monkeypatch.setenv(blank_var, "   ")

    with pytest.raises(ConfigError) as exc_info:
        load_settings(env_file=None)

    assert blank_var in str(exc_info.value)


def test_load_settings_invalid_log_level_redacts_secrets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_valid_dummy_env(monkeypatch)
    monkeypatch.setenv("LOG_LEVEL", "NOT_A_LEVEL")

    with pytest.raises(ConfigError) as exc_info:
        load_settings(env_file=None)

    msg = str(exc_info.value)
    assert "LOG_LEVEL" in msg
    assert "dummy-gemini-secret-abcde" not in msg


def test_settings_never_exposes_secrets_in_repr_or_dump(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_valid_dummy_env(monkeypatch)
    settings = load_settings(env_file=None)

    for text in (repr(settings), str(settings), str(settings.model_dump_redacted())):
        assert "dummy-adzuna-id-12345" not in text
        assert "dummy-adzuna-secret-67890" not in text
        assert "dummy-gemini-secret-abcde" not in text


def test_redact_secrets_and_exception_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_valid_dummy_env(monkeypatch)
    settings = load_settings(env_file=None)

    raw_url = (
        "GET https://api.adzuna.com/v1/api/jobs/in/search/1"
        "?app_id=dummy-adzuna-id-12345&app_key=dummy-adzuna-secret-67890&key=extra-inline-key "
        "Authorization: Bearer bearer-secret-token GEMINI_API_KEY=dummy-gemini-secret-abcde"
    )
    redacted = settings.redact(raw_url)
    for secret in (*settings.secret_values(), "extra-inline-key", "bearer-secret-token"):
        assert secret not in redacted
    assert redacted.count(REDACTED_PLACEHOLDER) >= 4

    exc_msg = redact_exception(RuntimeError("Failed with key dummy-gemini-secret-abcde"), settings.secret_values())
    assert "dummy-gemini-secret-abcde" not in exc_msg
    assert REDACTED_PLACEHOLDER in exc_msg

    # Verify logging filter masks both message and args
    filt = SecretRedactingFilter(settings.secret_values())
    record = logging.LogRecord(
        name="test",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg="Call failed for %s",
        args=("dummy-adzuna-secret-67890",),
        exc_info=None,
    )
    assert filt.filter(record) is True
    assert "dummy-adzuna-secret-67890" not in record.getMessage()


def test_iso_4217_allowlist_offline_completeness_against_official_xml() -> None:
    assert LIST_ONE_XML.is_file(), "Official SIX Group List One XML snapshot must exist locally"
    raw_bytes = LIST_ONE_XML.read_bytes()
    assert hashlib.sha256(raw_bytes).hexdigest() == ISO_4217_SOURCE_SHA256

    root = ET.fromstring(raw_bytes)
    xml_codes = {
        el.findtext("Ccy").strip()
        for el in root.findall(".//CcyNtry")
        if el.findtext("Ccy")
    }
    xml_fund_codes = {
        el.findtext("Ccy").strip()
        for el in root.findall(".//CcyNtry")
        if el.findtext("Ccy")
        and el.find("CcyNm") is not None
        and el.find("CcyNm").attrib.get("IsFund") == "true"
    }

    assert ISO_4217_ALLOWLIST_VERSION.startswith("six-list-one-")
    assert ISO_4217_LIST_ONE_CODES == xml_codes
    assert len(ISO_4217_LIST_ONE_CODES) == 178
    assert len(VERIFIED_ISO_CURRENCY_CODES) == 176
    assert ISO_4217_FUND_CODES == xml_fund_codes
    assert VERIFIED_ISO_CURRENCY_CODES | frozenset(ISO_4217_SPECIAL_CODES) == ISO_4217_LIST_ONE_CODES
    assert VERIFIED_ISO_CURRENCY_CODES.isdisjoint(frozenset(ISO_4217_SPECIAL_CODES))


@pytest.mark.parametrize(
    ("code", "expected_valid", "expected_category"),
    [
        ("USD", True, "circulating"),
        ("usd", True, "circulating"),
        (" INR ", True, "circulating"),
        ("EUR", True, "circulating"),
        ("ZWG", True, "circulating"),
        ("XCG", True, "circulating"),
        ("XAU", True, "precious_metal"),
        ("XDR", True, "supranational_unit"),
        ("BOV", True, "fund"),
        ("XTS", False, "special_testing"),
        ("XXX", False, "special_no_currency"),
        ("XYZ", False, "invalid"),
        ("US", False, "invalid"),
        ("USDD", False, "invalid"),
        ("123", False, "invalid"),
        ("", False, "invalid"),
        (None, False, "invalid"),
    ],
)
def test_currency_validation_and_special_code_classification(
    code: str | None,
    expected_valid: bool,
    expected_category: str,
) -> None:
    assert is_verified_iso_currency(code) is expected_valid
    assert classify_iso_currency(code) == expected_category


def test_special_codes_available_only_when_explicitly_included() -> None:
    assert is_verified_iso_currency("XTS", include_special=False) is False
    assert is_verified_iso_currency("XXX", include_special=False) is False
    assert is_verified_iso_currency("XTS", include_special=True) is True
    assert is_verified_iso_currency("XXX", include_special=True) is True
    assert "XTS" not in ISO_4217_CIRCULATING_CODES
    assert "XXX" not in ISO_4217_CIRCULATING_CODES
    assert "XAU" in ISO_4217_PRECIOUS_METAL_CODES
    assert "XDR" in ISO_4217_SUPRANATIONAL_AND_UNIT_CODES


def test_task64_config_blank_fallbacks_nonexistent_dotenv_and_non_string_currency(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from pydantic import SecretStr, ValidationError

    from talent_scout.config import Settings

    _set_valid_dummy_env(monkeypatch)
    monkeypatch.setenv("GEMINI_MODEL", "   ")
    monkeypatch.setenv("APP_ENV", "\t")
    monkeypatch.setenv("LOG_LEVEL", "")

    settings = load_settings(env_file=tmp_path / "missing.env", load_dotenv_file=False)
    assert settings.gemini_model == DEFAULT_GEMINI_MODEL
    assert settings.app_env == "development"
    assert settings.log_level == "INFO"

    with pytest.raises(ValidationError):
        Settings(
            adzuna_app_id=SecretStr("id-1"),
            adzuna_app_key=SecretStr("key-1"),
            gemini_api_key=SecretStr("gem-1"),
            gemini_model="   ",
        )

    assert is_verified_iso_currency(123) is False  # type: ignore[arg-type]
    assert classify_iso_currency(123) == "invalid"  # type: ignore[arg-type]


def test_country_default_currency_config_allowlist_and_reexports() -> None:
    from talent_scout import config as config_pkg
    from talent_scout.config.currencies import COUNTRY_DEFAULT_CURRENCY as currencies_map
    from talent_scout.schemas.search import SUPPORTED_ADZUNA_COUNTRY_CODES
    from talent_scout.services import COUNTRY_DEFAULT_CURRENCY as services_pkg_map
    from talent_scout.services.location_resolver import (
        COUNTRY_DEFAULT_CURRENCY as resolver_map,
    )

    assert config_pkg.COUNTRY_DEFAULT_CURRENCY is currencies_map
    assert resolver_map is currencies_map
    assert services_pkg_map is currencies_map
    assert set(currencies_map.keys()) == set(SUPPORTED_ADZUNA_COUNTRY_CODES)
    assert all(code in ISO_4217_CIRCULATING_CODES for code in currencies_map.values())


def test_task71_explicit_retry_settings_public_guards_and_logging(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import io

    from talent_scout.config import configure_logging, load_public_guard_settings

    _set_valid_dummy_env(monkeypatch)
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("ADZUNA_ENABLE_RETRIES", raising=False)
    monkeypatch.delenv("ADZUNA_MAX_RETRIES", raising=False)
    monkeypatch.delenv("APP_ACCESS_CODE", raising=False)
    monkeypatch.delenv("ALLOW_UNAUTHENTICATED_PUBLIC_RUNS", raising=False)
    monkeypatch.delenv("LIVE_API_ENABLED", raising=False)
    monkeypatch.delenv("MAX_LIVE_RUNS_PER_SESSION", raising=False)
    monkeypatch.delenv("MAX_LIVE_RUNS_TOTAL", raising=False)

    prod_settings = load_settings(env_file=None)
    assert prod_settings.app_env == "production"
    assert prod_settings.adzuna_enable_retries is False
    assert prod_settings.adzuna_max_retries is None
    assert prod_settings.app_access_code is None

    guard_default = load_public_guard_settings(env_file=None)
    assert guard_default.is_production() is True
    assert guard_default.is_production_unprotected() is True
    assert guard_default.max_live_runs_per_session == 2
    assert guard_default.max_live_runs_total == 5

    # Verify render.yaml, .python-version, and .streamlit/config.toml stay safe-by-default.
    import tomllib
    import yaml

    repo_root = Path(__file__).resolve().parents[2]
    assert (repo_root / ".python-version").read_text(encoding="utf-8").strip() == "3.14"

    render_cfg = yaml.safe_load((repo_root / "render.yaml").read_text(encoding="utf-8"))
    service = render_cfg["services"][0]
    assert service["plan"] == "free"
    assert service["region"] == "singapore"
    assert service["branch"] == "main"
    assert service["healthCheckPath"] == "/_stcore/health"
    render_env = {entry["key"]: entry for entry in service["envVars"]}
    assert render_env["APP_ENV"]["value"] == "production"
    assert render_env["ADZUNA_ENABLE_RETRIES"]["value"] == "false"
    assert render_env["LIVE_API_ENABLED"]["value"] == "false"
    assert render_env["MAX_LIVE_RUNS_PER_SESSION"]["value"] == "2"
    assert render_env["MAX_LIVE_RUNS_TOTAL"]["value"] == "1"
    for secret_key in ("ADZUNA_APP_ID", "ADZUNA_APP_KEY", "GEMINI_API_KEY", "APP_ACCESS_CODE"):
        assert render_env[secret_key].get("sync") is False

    render_environ = {
        k: v["value"] for k, v in render_env.items() if "value" in v
    }
    render_guard = load_public_guard_settings(environ=render_environ, load_dotenv_file=False)
    assert render_guard.live_api_enabled is False
    assert render_guard.is_production_unprotected() is True
    assert render_guard.max_live_runs_total == 1

    streamlit_cfg = tomllib.loads((repo_root / ".streamlit" / "config.toml").read_text(encoding="utf-8"))
    assert streamlit_cfg["server"]["headless"] is True
    assert streamlit_cfg["server"]["address"] == "0.0.0.0"
    assert streamlit_cfg["browser"]["gatherUsageStats"] is False

    monkeypatch.setenv("ADZUNA_ENABLE_RETRIES", "true")
    monkeypatch.setenv("ADZUNA_MAX_RETRIES", "1")
    monkeypatch.setenv("APP_ACCESS_CODE", "demo-pass-9876")
    monkeypatch.setenv("LIVE_API_ENABLED", "false")
    monkeypatch.setenv("MAX_LIVE_RUNS_PER_SESSION", "3")
    monkeypatch.setenv("MAX_LIVE_RUNS_TOTAL", "4")

    configured = load_settings(env_file=None)
    assert configured.adzuna_enable_retries is True
    assert configured.adzuna_max_retries == 1
    assert configured.app_access_code is not None
    assert "demo-pass-9876" in configured.secret_values()
    assert "demo-pass-9876" not in str(configured.model_dump_redacted())

    guard_configured = load_public_guard_settings(env_file=None)
    assert guard_configured.live_api_enabled is False
    assert guard_configured.is_production_unprotected() is False
    assert guard_configured.verify_access_code("demo-pass-9876") is True
    assert guard_configured.verify_access_code("wrong-pass") is False
    assert guard_configured.max_live_runs_per_session == 3
    assert guard_configured.max_live_runs_total == 4

    # Invalid boolean/int settings fail cleanly with ConfigError and zero leaked secrets.
    monkeypatch.setenv("ADZUNA_ENABLE_RETRIES", "sometimes")
    with pytest.raises(ConfigError):
        load_settings(env_file=None)
    monkeypatch.setenv("ADZUNA_ENABLE_RETRIES", "false")
    monkeypatch.setenv("ADZUNA_MAX_RETRIES", "99")
    with pytest.raises(ConfigError):
        load_settings(env_file=None)
    monkeypatch.delenv("ADZUNA_MAX_RETRIES", raising=False)

    # configure_logging attaches SecretRedactingFilter and scrubs configured secrets.
    buf = io.StringIO()
    root_logger = logging.getLogger()
    old_handlers = list(root_logger.handlers)
    old_filters = list(root_logger.filters)
    try:
        root_logger.handlers.clear()
        root_logger.filters.clear()
        configure_logging(configured, stream=buf)
        logging.getLogger("talent_scout.test_logging").warning(
            "Testing leak guard with %s and %s and bare AIzaDummyKeyValue12345678",
            "dummy-gemini-secret-abcde",
            "demo-pass-9876",
        )
        log_output = buf.getvalue()
        assert "dummy-gemini-secret-abcde" not in log_output
        assert "demo-pass-9876" not in log_output
        assert "AIzaDummyKeyValue12345678" not in log_output
        assert REDACTED_PLACEHOLDER in log_output
    finally:
        root_logger.handlers = old_handlers
        root_logger.filters = old_filters

