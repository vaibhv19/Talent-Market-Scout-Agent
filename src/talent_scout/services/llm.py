"""Google Gemini model instantiation and Adzuna ``@tool`` binding helpers (Task 39).

Aligned with ``docs/ARCHITECTURE.md`` §6.2 and ``scripts/probe_gemini.py``:
- Instantiates ``ChatGoogleGenerativeAI`` strictly from ``Settings`` (no hardcoded keys).
- Sets ``max_retries=1`` by default to avoid hidden automatic LLM retries.
- Binds ``search_adzuna_jobs`` via LangChain ``.bind_tools(...)`` behind mockable boundaries.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
import json
import math
import re
from typing import TYPE_CHECKING, Any, Generic, TypeVar

from langchain_core.messages import HumanMessage
from langchain_core.tools import BaseTool
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel, ValidationError

from talent_scout.config.settings import DEFAULT_GEMINI_MODEL, Settings, load_settings
from talent_scout.utils.redaction import REDACTED_PLACEHOLDER, redact_secrets

if TYPE_CHECKING:
    from talent_scout.tools.adzuna_client import AdzunaClient

DEFAULT_GEMINI_TIMEOUT_SECONDS = 60.0
DEFAULT_GEMINI_MAX_RETRIES = 1
DEFAULT_STRUCTURED_REPAIR_ATTEMPTS = 1
MAX_STRUCTURED_REPAIR_ATTEMPTS = 2

_MAX_REPAIR_ERROR_CHARS = 320
_BARE_GOOGLE_KEY_RE = re.compile(r"\bAIza[0-9A-Za-z\-_]{16,}\b")
_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)\s*```", flags=re.IGNORECASE)

ModelT = TypeVar("ModelT", bound=BaseModel)


class LLMConfigurationError(ValueError):
    """Raised when LLM setup or tool binding fails without exposing API credentials."""


class StructuredOutputMalformedError(ValueError):
    """Raised when structured LLM output stays invalid after bounded local/LLM repair."""

    def __init__(
        self,
        message: str,
        *,
        attempts_made: int = 1,
        repair_warnings: Sequence[str] = (),
    ) -> None:
        super().__init__(message)
        self.attempts_made = attempts_made
        self.repair_warnings = list(repair_warnings)


@dataclass(frozen=True)
class StructuredRepairOutcome(Generic[ModelT]):
    """Validated structured-output payload paired with bounded repair provenance."""

    parsed: ModelT
    attempts_made: int
    repaired: bool
    repair_warnings: list[str]


def validate_repair_attempts(max_repair_attempts: int) -> int:
    """Validate bounded repair attempts without allowing booleans or unbounded loops."""
    if isinstance(max_repair_attempts, bool) or not isinstance(max_repair_attempts, int):
        raise LLMConfigurationError("max_repair_attempts must be an integer.")
    if max_repair_attempts < 0 or max_repair_attempts > MAX_STRUCTURED_REPAIR_ATTEMPTS:
        raise LLMConfigurationError(
            f"max_repair_attempts must be between 0 and {MAX_STRUCTURED_REPAIR_ATTEMPTS}, "
            f"got {max_repair_attempts}."
        )
    return max_repair_attempts


def _sanitize_llm_text(text: str, secrets: Iterable[str | None] = ()) -> str:
    """Scrub configured secrets and bare Google API key tokens from error/prompt text."""
    cleaned = redact_secrets(text, secrets)
    return _BARE_GOOGLE_KEY_RE.sub(REDACTED_PLACEHOLDER, cleaned)


def _extract_raw_text(raw_payload: object) -> str | None:
    """Extract raw textual content from a string or LangChain message object."""
    if raw_payload is None:
        return None
    if isinstance(raw_payload, str):
        return raw_payload
    content = getattr(raw_payload, "content", None)
    if isinstance(content, str):
        return content
    if isinstance(content, Sequence) and not isinstance(content, (bytes, bytearray)):
        parts: list[str] = []
        for chunk in content:
            if isinstance(chunk, str):
                parts.append(chunk)
            elif isinstance(chunk, Mapping) and isinstance(chunk.get("text"), str):
                parts.append(chunk["text"])
        return "\n".join(parts) if parts else None
    return None


def _iter_json_mappings_from_text(text: str) -> list[Mapping[str, Any]]:
    """Extract top-level JSON objects from *text* without descending into decoded payloads."""
    mappings: list[Mapping[str, Any]] = []
    decoder = json.JSONDecoder()
    idx = 0
    length = len(text)
    while idx < length:
        brace_pos = text.find("{", idx)
        if brace_pos == -1:
            break
        try:
            decoded, end_pos = decoder.raw_decode(text, brace_pos)
        except json.JSONDecodeError:
            idx = brace_pos + 1
            continue
        if isinstance(decoded, Mapping):
            mappings.append(decoded)
        idx = end_pos
    return mappings


def _attempt_local_json_salvage(
    raw_payload: object,
    *,
    schema: type[ModelT],
) -> ModelT | None:
    """Attempt zero-cost deterministic JSON extraction from raw text or fences.

    Accepts a payload strictly when parsing yields **exactly one** distinct
    schema-valid object; returns ``None`` if none validate or multiple distinct
    schema-valid objects create ambiguity.
    """
    raw_text = _extract_raw_text(raw_payload)
    if raw_text is None:
        return None

    stripped = raw_text.strip()
    if not stripped:
        return None

    candidate_mappings: list[Mapping[str, Any]] = []
    for match in _JSON_FENCE_RE.finditer(stripped):
        inner = match.group(1).strip()
        if inner:
            candidate_mappings.extend(_iter_json_mappings_from_text(inner))
    candidate_mappings.extend(_iter_json_mappings_from_text(stripped))

    unique_valid: dict[str, ModelT] = {}
    for mapping in candidate_mappings:
        try:
            validated = schema.model_validate(mapping)
        except (ValidationError, ValueError, TypeError):
            continue
        canonical_key = json.dumps(validated.model_dump(mode="json"), sort_keys=True)
        unique_valid.setdefault(canonical_key, validated)
        if len(unique_valid) > 1:
            return None

    if len(unique_valid) == 1:
        return next(iter(unique_valid.values()))
    return None


def _validate_or_salvage_result(
    raw_result: object,
    *,
    schema: type[ModelT],
    context_label: str,
    secrets: Iterable[str | None] = (),
) -> tuple[ModelT, bool]:
    """Validate structured response or recover locally from raw JSON without extra LLM calls.

    Returns ``(validated_model, locally_repaired)`` or raises ``StructuredOutputMalformedError``.
    """
    if isinstance(raw_result, Mapping) and (
        "parsing_error" in raw_result or "parsed" in raw_result
    ):
        parsing_error = raw_result.get("parsing_error")
        candidate = raw_result.get("parsed")
        raw_payload = raw_result.get("raw")

        if parsing_error is None and candidate is not None:
            try:
                validated = (
                    candidate
                    if isinstance(candidate, schema)
                    else schema.model_validate(candidate)
                )
                return validated, False
            except (ValidationError, ValueError, TypeError) as exc:
                salvaged = _attempt_local_json_salvage(raw_payload, schema=schema)
                if salvaged is not None:
                    return salvaged, True
                safe_err = _sanitize_llm_text(str(exc), secrets)
                raise StructuredOutputMalformedError(
                    f"{context_label} failed {schema.__name__} validation: {safe_err}"
                ) from exc

        salvaged = _attempt_local_json_salvage(raw_payload, schema=schema)
        if salvaged is not None:
            return salvaged, True

        if parsing_error is not None:
            safe_err = _sanitize_llm_text(str(parsing_error), secrets)
            raise StructuredOutputMalformedError(
                f"Structured {context_label} parsing_error: {safe_err}"
            )
        raise StructuredOutputMalformedError(
            f"Structured {context_label} output missing 'parsed' payload."
        )

    if isinstance(raw_result, schema):
        return raw_result, False

    if isinstance(raw_result, Mapping):
        try:
            return schema.model_validate(raw_result), False
        except (ValidationError, ValueError, TypeError) as exc:
            safe_err = _sanitize_llm_text(str(exc), secrets)
            raise StructuredOutputMalformedError(
                f"{context_label} failed {schema.__name__} validation: {safe_err}"
            ) from exc

    salvaged = _attempt_local_json_salvage(raw_result, schema=schema)
    if salvaged is not None:
        return salvaged, True

    raise StructuredOutputMalformedError(
        f"Structured {context_label} returned invalid payload type "
        f"{type(raw_result).__name__}; expected {schema.__name__}."
    )


def _build_repair_instruction(
    *,
    schema: type[ModelT],
    context_label: str,
    error_summary: str,
    secrets: Iterable[str | None] = (),
) -> HumanMessage:
    """Build concise schema-repair guidance containing only a redacted error summary."""
    scrubbed = _sanitize_llm_text(error_summary, secrets).strip()
    if len(scrubbed) > _MAX_REPAIR_ERROR_CHARS:
        scrubbed = scrubbed[: _MAX_REPAIR_ERROR_CHARS - 3] + "..."
    expected_keys = ", ".join(schema.model_fields.keys())
    return HumanMessage(
        content=(
            f"Your previous {context_label} response was malformed or failed {schema.__name__} "
            f"schema validation ({scrubbed}).\n"
            f"Return ONLY valid JSON matching the {schema.__name__} schema "
            f"(required top-level keys: {expected_keys}) based strictly on the original input above.\n"
            "Do NOT invent or guess posting_ids, skills, salaries, facts, or narrative claims."
        )
    )


def invoke_structured_with_repair(
    structured_llm: object,
    messages: Sequence[Any],
    *,
    schema: type[ModelT],
    max_repair_attempts: int = DEFAULT_STRUCTURED_REPAIR_ATTEMPTS,
    context_label: str = "structured output",
    secrets: Iterable[str | None] = (),
) -> StructuredRepairOutcome[ModelT]:
    """Invoke a structured LLM with local JSON salvage and strictly bounded schema repair.

    Distinguishes output-format failures (``parsing_error``, missing ``parsed``,
    ``ValidationError``, or malformed non-schema payloads) from transport/provider/runtime
    exceptions. Invocation errors propagate immediately without retry; only malformed
    structured outputs trigger deterministic local salvage and up to ``max_repair_attempts``
    (default 1, hard cap 2) schema-correction invocations.
    """
    repair_limit = validate_repair_attempts(max_repair_attempts)
    if not isinstance(schema, type) or not issubclass(schema, BaseModel):
        raise TypeError("schema must be a Pydantic BaseModel subclass.")
    base_messages = list(messages)
    if not base_messages:
        raise ValueError("messages must contain at least one prompt message.")

    with_structured = getattr(structured_llm, "with_structured_output", None)
    if callable(with_structured):
        runnable = with_structured(schema, include_raw=True)
        invoke_fn = runnable.invoke
    elif hasattr(structured_llm, "invoke") and callable(getattr(structured_llm, "invoke")):
        invoke_fn = structured_llm.invoke
    elif callable(structured_llm):
        invoke_fn = structured_llm
    else:
        raise TypeError(
            "structured_llm must support .with_structured_output(), .invoke(), or be callable."
        )

    total_budget = 1 + repair_limit
    current_messages = list(base_messages)
    last_error: StructuredOutputMalformedError | None = None

    for attempt_idx in range(1, total_budget + 1):
        # Invoke outside validation error catching so 429/timeout/runtime failures abort immediately.
        raw_result = invoke_fn(current_messages)

        try:
            validated, locally_repaired = _validate_or_salvage_result(
                raw_result,
                schema=schema,
                context_label=context_label,
                secrets=secrets,
            )
        except StructuredOutputMalformedError as exc:
            last_error = exc
            if attempt_idx >= total_budget:
                break
            repair_msg = _build_repair_instruction(
                schema=schema,
                context_label=context_label,
                error_summary=str(exc),
                secrets=secrets,
            )
            current_messages = [*base_messages, repair_msg]
            continue

        warnings: list[str] = []
        repaired = locally_repaired or attempt_idx > 1
        if locally_repaired and attempt_idx == 1:
            warnings.append(
                f"{context_label}: Recovered malformed structured output locally from raw JSON without an extra LLM call."
            )
        elif attempt_idx > 1:
            warnings.append(
                f"{context_label}: Initial structured output was malformed; recovered via bounded repair (attempt {attempt_idx}/{total_budget})."
            )
        return StructuredRepairOutcome(
            parsed=validated,
            attempts_made=attempt_idx,
            repaired=repaired,
            repair_warnings=warnings,
        )

    final_detail = _sanitize_llm_text(str(last_error) if last_error else "unknown error", secrets)
    raise StructuredOutputMalformedError(
        f"{context_label} failed structured validation after {total_budget} attempt(s): {final_detail}",
        attempts_made=total_budget,
    )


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
