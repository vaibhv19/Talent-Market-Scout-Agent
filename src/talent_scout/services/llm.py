"""Google Gemini model instantiation and Adzuna ``@tool`` binding helpers (Task 39).

Aligned with ``docs/ARCHITECTURE.md`` §6.2 and ``scripts/probe_gemini.py``:
- Instantiates ``ChatGoogleGenerativeAI`` strictly from ``Settings`` (no hardcoded keys).
- Sets ``max_retries=1`` by default to avoid hidden automatic LLM retries.
- Binds ``search_adzuna_jobs`` via LangChain ``.bind_tools(...)`` behind mockable boundaries.
"""

from __future__ import annotations

from collections.abc import Sequence
import math
from typing import TYPE_CHECKING, Any

from langchain_core.tools import BaseTool
from langchain_google_genai import ChatGoogleGenerativeAI

from talent_scout.config.settings import DEFAULT_GEMINI_MODEL, Settings, load_settings
from talent_scout.utils.redaction import redact_secrets

if TYPE_CHECKING:
    from talent_scout.tools.adzuna_client import AdzunaClient

DEFAULT_GEMINI_TIMEOUT_SECONDS = 60.0
DEFAULT_GEMINI_MAX_RETRIES = 1


class LLMConfigurationError(ValueError):
    """Raised when LLM setup or tool binding fails without exposing API credentials."""


def create_gemini_chat_model(
    settings: Settings | None = None,
    *,
    temperature: float = 0.0,
    timeout_seconds: float = DEFAULT_GEMINI_TIMEOUT_SECONDS,
    max_retries: int = DEFAULT_GEMINI_MAX_RETRIES,
    model_cls: type[Any] = ChatGoogleGenerativeAI,
) -> Any:
    """Create a configured Gemini chat model from ``Settings`` without hitting external APIs."""
    if isinstance(temperature, bool) or not isinstance(temperature, (int, float)):
        raise LLMConfigurationError("temperature must be a finite number.")
    if not math.isfinite(float(temperature)) or float(temperature) < 0.0:
        raise LLMConfigurationError("temperature must be >= 0.")

    if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float)):
        raise LLMConfigurationError("timeout_seconds must be a positive finite number.")
    if not math.isfinite(float(timeout_seconds)) or float(timeout_seconds) <= 0.0:
        raise LLMConfigurationError("timeout_seconds must be > 0.")

    if isinstance(max_retries, bool) or not isinstance(max_retries, int) or max_retries < 1:
        raise LLMConfigurationError("max_retries must be an integer >= 1.")

    resolved_settings = settings if settings is not None else load_settings()
    model_name = (resolved_settings.gemini_model or DEFAULT_GEMINI_MODEL).strip()
    if not model_name:
        raise LLMConfigurationError("GEMINI_MODEL cannot be empty.")

    secrets = resolved_settings.secret_values()
    try:
        return model_cls(
            model=model_name,
            google_api_key=resolved_settings.gemini_api_key.get_secret_value(),
            temperature=float(temperature),
            timeout=float(timeout_seconds),
            max_retries=max_retries,
        )
    except Exception as exc:
        safe_msg = redact_secrets(f"Failed to initialize Gemini chat model: {exc}", secrets)
        raise LLMConfigurationError(safe_msg) from None


def bind_adzuna_tool_to_model(
    model: Any,
    *,
    adzuna_tool: BaseTool | None = None,
    client: AdzunaClient | None = None,
    settings: Settings | None = None,
    extra_tools: Sequence[BaseTool] = (),
    tool_choice: str | None = None,
) -> Any:
    """Bind the Adzuna search ``@tool`` to *model* via LangChain ``.bind_tools(...)``."""
    bind_fn = getattr(model, "bind_tools", None)
    if not callable(bind_fn):
        raise LLMConfigurationError("Provided model does not implement .bind_tools(...).")

    if adzuna_tool is not None:
        primary_tool = adzuna_tool
    else:
        from talent_scout.tools.adzuna_tool import create_adzuna_search_tool

        primary_tool = create_adzuna_search_tool(client=client, settings=settings)
    tools: list[BaseTool] = [primary_tool, *extra_tools]
    if tool_choice is not None:
        return bind_fn(tools, tool_choice=tool_choice)
    return bind_fn(tools)


def create_bound_adzuna_model(
    settings: Settings | None = None,
    *,
    client: AdzunaClient | None = None,
    model: Any | None = None,
    adzuna_tool: BaseTool | None = None,
    model_cls: type[Any] = ChatGoogleGenerativeAI,
    tool_choice: str | None = None,
) -> tuple[Any, BaseTool]:
    """Create ``(bound_model, adzuna_tool)`` ready for ``job_fetcher`` execution."""
    active_settings = settings if settings is not None else load_settings()
    if client is not None:
        active_client = client
    else:
        from talent_scout.tools.adzuna_client import AdzunaClient

        active_client = AdzunaClient(settings=active_settings)
    if adzuna_tool is not None:
        active_tool = adzuna_tool
    else:
        from talent_scout.tools.adzuna_tool import create_adzuna_search_tool

        active_tool = create_adzuna_search_tool(
            client=active_client,
            settings=active_settings,
        )
    active_model = model if model is not None else create_gemini_chat_model(
        active_settings,
        model_cls=model_cls,
    )
    bound_model = bind_adzuna_tool_to_model(
        active_model,
        adzuna_tool=active_tool,
        tool_choice=tool_choice,
    )
    return bound_model, active_tool
