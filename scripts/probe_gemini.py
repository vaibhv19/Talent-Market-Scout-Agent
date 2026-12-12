"""Probe the Google Gemini API via LangChain for structured output and tool calling.

Defaults to dry-run mode (no API calls). Pass ``--live`` to execute uncached
probes against the configured Gemini model.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel, ValidationError

REPO_ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = REPO_ROOT / ".cache" / "gemini"
STRUCTURED_CACHE_FILE = CACHE_DIR / "structured_output.json"
TOOL_CALLING_CACHE_FILE = CACHE_DIR / "tool_calling.json"
USAGE_FILE = CACHE_DIR / "usage.json"
REQUEST_TIMEOUT_SECONDS = 60

STRUCTURED_PROMPT = (
    "Return a JSON object matching the schema with these exact values:\n"
    '{\n'
    '  "role": "Data Analyst",\n'
    '  "experience_years": 3,\n'
    '  "skills": ["Python", "SQL", "Power BI"],\n'
    '  "seniority": "Mid-level"\n'
    '}'
)

TOOL_CALLING_PROMPT = (
    "Find information about the Data Analyst role using the available tool."
)


class CandidateProfile(BaseModel):
    role: str
    experience_years: int
    skills: list[str]
    seniority: str


class RoleToolArgs(BaseModel):
    role: str


@tool
def get_role_information(role: str) -> str:
    """Return basic information about a requested job role."""
    return f"Role information requested for: {role}"


def _redact_secrets(text: str, secrets: tuple[str, ...]) -> str:
    redacted = text
    for secret in secrets:
        if secret:
            redacted = redacted.replace(secret, "[REDACTED]")
    redacted = re.sub(r"(key=)[^&\s'\"]+", r"\1[REDACTED]", redacted, flags=re.IGNORECASE)
    return redacted


def _load_usage() -> dict[str, Any]:
    if not USAGE_FILE.exists():
        return {"total_requests": 0, "history": []}
    with USAGE_FILE.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        return {"total_requests": 0, "history": []}
    data.setdefault("total_requests", 0)
    data.setdefault("history", [])
    return data


def _save_usage(usage: dict[str, Any]) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    with USAGE_FILE.open("w", encoding="utf-8") as fh:
        json.dump(usage, fh, indent=2)


def _record_api_call(probe_name: str, model: str, outcome: str) -> dict[str, Any]:
    usage = _load_usage()
    usage["total_requests"] = int(usage.get("total_requests", 0)) + 1
    usage["history"].append(
        {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "probe": probe_name,
            "model": model,
            "outcome": outcome,
        }
    )
    _save_usage(usage)
    return usage


def _save_cache_json(path: Path, payload: dict[str, Any]) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)


def _load_cache_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _build_llm(model: str, api_key: str) -> ChatGoogleGenerativeAI:
    # max_retries=1 means 1 total attempt (0 automatic retries) in google-genai HttpRetryOptions.
    return ChatGoogleGenerativeAI(
        model=model,
        google_api_key=api_key,
        temperature=0,
        max_retries=1,
        timeout=REQUEST_TIMEOUT_SECONDS,
    )


def _extract_text_content(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and "text" in item:
                parts.append(str(item["text"]))
        return "\n".join(parts).strip()
    return str(content or "").strip()


def run_structured_output_probe(
    model: str,
    api_key: str,
) -> dict[str, Any]:
    """Run or load from cache the Pydantic structured output probe."""
    if STRUCTURED_CACHE_FILE.exists():
        cached = _load_cache_json(STRUCTURED_CACHE_FILE)
        raw_msg = cached.get("raw_message", {})
        parsed_dict = cached.get("parsed")
        validation_ok = False
        error_msg = None
        try:
            validated = CandidateProfile.model_validate(parsed_dict)
            validation_ok = True
        except ValidationError as exc:
            validated = None
            error_msg = f"ValidationError: {exc}"
        return {
            "cached": True,
            "status": validation_ok,
            "validation": validation_ok,
            "execution_time": cached.get("execution_time_seconds", 0.0),
            "parsed": validated.model_dump() if validated else None,
            "raw_content": raw_msg.get("content"),
            "error": error_msg,
        }

    llm = _build_llm(model=model, api_key=api_key)
    structured_llm = llm.with_structured_output(CandidateProfile, include_raw=True)

    started = time.perf_counter()
    try:
        result = structured_llm.invoke(STRUCTURED_PROMPT)
    except Exception as exc:
        elapsed = time.perf_counter() - started
        _record_api_call("structured_output", model=model, outcome=f"error:{type(exc).__name__}")
        safe_err = _redact_secrets(f"{type(exc).__name__}: {exc}", (api_key,))
        return {
            "cached": False,
            "status": False,
            "validation": False,
            "execution_time": elapsed,
            "parsed": None,
            "raw_content": None,
            "error": safe_err,
        }

    elapsed = time.perf_counter() - started
    _record_api_call("structured_output", model=model, outcome="ok")

    raw_message = result.get("raw")
    parsed_obj = result.get("parsed")
    parsing_error = result.get("parsing_error")

    if parsing_error is not None or parsed_obj is None:
        safe_err = _redact_secrets(str(parsing_error or "Parsed output was None"), (api_key,))
        return {
            "cached": False,
            "status": False,
            "validation": False,
            "execution_time": elapsed,
            "parsed": None,
            "raw_content": getattr(raw_message, "content", None),
            "error": safe_err,
        }

    try:
        validated = CandidateProfile.model_validate(
            parsed_obj.model_dump() if isinstance(parsed_obj, BaseModel) else parsed_obj
        )
    except ValidationError as exc:
        return {
            "cached": False,
            "status": False,
            "validation": False,
            "execution_time": elapsed,
            "parsed": None,
            "raw_content": getattr(raw_message, "content", None),
            "error": f"ValidationError: {exc}",
        }

    cache_payload = {
        "model": model,
        "prompt": STRUCTURED_PROMPT,
        "execution_time_seconds": round(elapsed, 4),
        "raw_message": raw_message.model_dump(mode="json") if isinstance(raw_message, BaseModel) else str(raw_message),
        "parsed": validated.model_dump(mode="json"),
    }
    _save_cache_json(STRUCTURED_CACHE_FILE, cache_payload)

    return {
        "cached": False,
        "status": True,
        "validation": True,
        "execution_time": elapsed,
        "parsed": validated.model_dump(),
        "raw_content": getattr(raw_message, "content", None),
        "error": None,
    }


def run_tool_calling_probe(
    model: str,
    api_key: str,
) -> dict[str, Any]:
    """Run or load from cache the LangChain tool calling probe."""
    if TOOL_CALLING_CACHE_FILE.exists():
        cached = _load_cache_json(TOOL_CALLING_CACHE_FILE)
        first_msg = cached.get("first_ai_message", {})
        tool_calls = first_msg.get("tool_calls") or []
        final_msg = cached.get("final_ai_message", {})
        final_text = _extract_text_content(final_msg.get("content"))
        tool_output = cached.get("tool_output", "")
        has_tool_call = bool(tool_calls)
        tool_exec_ok = bool(tool_output)
        result_proc_ok = bool(final_text)
        overall_ok = has_tool_call and tool_exec_ok and result_proc_ok
        return {
            "cached": True,
            "status": overall_ok,
            "model_generated_tool_call": has_tool_call,
            "tool_execution": tool_exec_ok,
            "tool_result_processing": result_proc_ok,
            "execution_time": cached.get("execution_time_seconds", 0.0),
            "tool_calls": tool_calls,
            "tool_output": tool_output,
            "final_text": final_text,
            "error": None if overall_ok else "Cached tool calling payload incomplete.",
        }

    llm = _build_llm(model=model, api_key=api_key)
    llm_with_tools = llm.bind_tools([get_role_information])
    messages: list[Any] = [HumanMessage(content=TOOL_CALLING_PROMPT)]

    started = time.perf_counter()
    try:
        first_ai_msg = llm_with_tools.invoke(messages)
    except Exception as exc:
        elapsed = time.perf_counter() - started
        _record_api_call("tool_calling_step1", model=model, outcome=f"error:{type(exc).__name__}")
        safe_err = _redact_secrets(f"{type(exc).__name__}: {exc}", (api_key,))
        return {
            "cached": False,
            "status": False,
            "model_generated_tool_call": False,
            "tool_execution": False,
            "tool_result_processing": False,
            "execution_time": elapsed,
            "error": safe_err,
        }

    _record_api_call("tool_calling_step1", model=model, outcome="ok")

    if not isinstance(first_ai_msg, AIMessage) or not first_ai_msg.tool_calls:
        elapsed = time.perf_counter() - started
        return {
            "cached": False,
            "status": False,
            "model_generated_tool_call": False,
            "tool_execution": False,
            "tool_result_processing": False,
            "execution_time": elapsed,
            "error": "Model did not generate any tool calls.",
        }

    tool_call = first_ai_msg.tool_calls[0]
    if tool_call.get("name") != get_role_information.name:
        elapsed = time.perf_counter() - started
        return {
            "cached": False,
            "status": False,
            "model_generated_tool_call": True,
            "tool_execution": False,
            "tool_result_processing": False,
            "execution_time": elapsed,
            "error": f"Unexpected tool name requested: {tool_call.get('name')!r}",
        }

    try:
        parsed_args = RoleToolArgs.model_validate(tool_call.get("args") or {})
        if not parsed_args.role.strip():
            raise ValueError("Tool argument 'role' is empty.")
    except (ValidationError, ValueError) as exc:
        elapsed = time.perf_counter() - started
        return {
            "cached": False,
            "status": False,
            "model_generated_tool_call": True,
            "tool_execution": False,
            "tool_result_processing": False,
            "execution_time": elapsed,
            "error": f"Invalid tool call arguments: {exc}",
        }

    try:
        tool_result = get_role_information.invoke(tool_call)
    except Exception as exc:
        elapsed = time.perf_counter() - started
        return {
            "cached": False,
            "status": False,
            "model_generated_tool_call": True,
            "tool_execution": False,
            "tool_result_processing": False,
            "execution_time": elapsed,
            "error": f"Tool execution failed ({type(exc).__name__}): {exc}",
        }

    if isinstance(tool_result, ToolMessage):
        tool_msg = tool_result
        tool_output_text = _extract_text_content(tool_result.content)
    else:
        tool_output_text = str(tool_result)
        tool_msg = ToolMessage(
            content=tool_output_text,
            name=get_role_information.name,
            tool_call_id=tool_call.get("id") or "tool_call_1",
        )

    messages.extend([first_ai_msg, tool_msg])
    try:
        final_ai_msg = llm_with_tools.invoke(messages)
    except Exception as exc:
        elapsed = time.perf_counter() - started
        _record_api_call("tool_calling_step2", model=model, outcome=f"error:{type(exc).__name__}")
        safe_err = _redact_secrets(f"{type(exc).__name__}: {exc}", (api_key,))
        return {
            "cached": False,
            "status": False,
            "model_generated_tool_call": True,
            "tool_execution": True,
            "tool_result_processing": False,
            "execution_time": elapsed,
            "error": safe_err,
        }

    elapsed = time.perf_counter() - started
    _record_api_call("tool_calling_step2", model=model, outcome="ok")

    final_text = _extract_text_content(getattr(final_ai_msg, "content", ""))
    result_proc_ok = bool(final_text)

    if not result_proc_ok:
        return {
            "cached": False,
            "status": False,
            "model_generated_tool_call": True,
            "tool_execution": True,
            "tool_result_processing": False,
            "execution_time": elapsed,
            "error": "Model returned empty content after receiving tool result.",
        }

    cache_payload = {
        "model": model,
        "prompt": TOOL_CALLING_PROMPT,
        "execution_time_seconds": round(elapsed, 4),
        "first_ai_message": first_ai_msg.model_dump(mode="json"),
        "tool_message": tool_msg.model_dump(mode="json"),
        "tool_output": tool_output_text,
        "final_ai_message": final_ai_msg.model_dump(mode="json"),
    }
    _save_cache_json(TOOL_CALLING_CACHE_FILE, cache_payload)

    return {
        "cached": False,
        "status": True,
        "model_generated_tool_call": True,
        "tool_execution": True,
        "tool_result_processing": True,
        "execution_time": elapsed,
        "tool_calls": first_ai_msg.tool_calls,
        "tool_output": tool_output_text,
        "final_text": final_text,
        "error": None,
    }


def run_dry_run(model: str) -> int:
    structured_cached = STRUCTURED_CACHE_FILE.exists()
    tool_cached = TOOL_CALLING_CACHE_FILE.exists()
    usage = _load_usage()

    planned_calls = 0
    if not structured_cached:
        planned_calls += 1
    if not tool_cached:
        planned_calls += 2

    print("Gemini API Probe [DRY-RUN]")
    print("==========================")
    print(f"Model: {model}")
    print(f"Cache directory: {CACHE_DIR.relative_to(REPO_ROOT)}")
    print(
        "[1] Structured Output: "
        + (
            f"CACHE HIT ({STRUCTURED_CACHE_FILE.relative_to(REPO_ROOT)}) -> 0 API calls"
            if structured_cached
            else f"WOULD CALL Gemini with CandidateProfile schema -> 1 API call -> {STRUCTURED_CACHE_FILE.relative_to(REPO_ROOT)}"
        )
    )
    print(
        "[2] Tool Calling: "
        + (
            f"CACHE HIT ({TOOL_CALLING_CACHE_FILE.relative_to(REPO_ROOT)}) -> 0 API calls"
            if tool_cached
            else f"WOULD CALL Gemini with bound tool get_role_information (tool request + tool result turn) -> 2 API calls -> {TOOL_CALLING_CACHE_FILE.relative_to(REPO_ROOT)}"
        )
    )
    print(f"Planned Live API Calls: {planned_calls}")
    print(f"Total Real API Calls Recorded: {usage['total_requests']}")
    print("No Gemini API requests were executed (pass --live to run).")
    return 0


def print_report(
    model: str,
    structured_res: dict[str, Any],
    tool_res: dict[str, Any] | None,
) -> bool:
    usage = _load_usage()
    s_pass = bool(structured_res.get("status"))
    t_pass = bool(tool_res and tool_res.get("status"))
    overall_pass = s_pass and t_pass

    print("Gemini API Probe")
    print("================")
    print()
    print(f"Model: {model}")
    print()
    print("[1] Structured Output")
    print(f"Status: {'PASS' if s_pass else 'FAIL'}")
    print(f"Pydantic Validation: {'PASS' if structured_res.get('validation') else 'FAIL'}")
    print(f"Execution Time: {structured_res.get('execution_time', 0.0):.3f}s")
    if structured_res.get("cached"):
        print("Source: cache")
    if structured_res.get("parsed") is not None:
        print(f"Parsed Output: {json.dumps(structured_res['parsed'], ensure_ascii=False)}")
    if structured_res.get("error"):
        print(f"Error: {structured_res['error']}")

    print()
    print("[2] Tool Calling")
    if tool_res is None:
        print("Status: SKIPPED (stopped after earlier error)")
        print("Model-generated Tool Call: NO")
        print("Tool Execution: FAIL")
        print("Tool Result Processing: FAIL")
    else:
        print(f"Status: {'PASS' if t_pass else 'FAIL'}")
        print(
            f"Model-generated Tool Call: "
            f"{'YES' if tool_res.get('model_generated_tool_call') else 'NO'}"
        )
        print(f"Tool Execution: {'PASS' if tool_res.get('tool_execution') else 'FAIL'}")
        print(
            f"Tool Result Processing: "
            f"{'PASS' if tool_res.get('tool_result_processing') else 'FAIL'}"
        )
        print(f"Execution Time: {tool_res.get('execution_time', 0.0):.3f}s")
        if tool_res.get("cached"):
            print("Source: cache")
        if tool_res.get("tool_calls"):
            print(f"Tool Call(s): {json.dumps(tool_res['tool_calls'], ensure_ascii=False)}")
        if tool_res.get("tool_output"):
            print(f"Tool Output: {tool_res['tool_output']}")
        if tool_res.get("final_text"):
            print(f"Model Final Response: {tool_res['final_text']}")
        if tool_res.get("error"):
            print(f"Error: {tool_res['error']}")

    print()
    print(f"Total Real API Calls: {usage['total_requests']}")
    print()
    print(f"Overall Status: {'PASS' if overall_pass else 'FAIL'}")
    return overall_pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Probe Gemini API for structured output and tool calling (dry-run by default)."
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Execute uncached Gemini API calls. Without this flag, runs in dry-run mode.",
    )
    args = parser.parse_args(argv)

    load_dotenv(REPO_ROOT / ".env")
    model = os.getenv("GEMINI_MODEL", "").strip()
    if not model:
        print("ERROR: Missing required environment variable in .env: GEMINI_MODEL", file=sys.stderr)
        return 1

    if not args.live:
        return run_dry_run(model=model)

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        print("ERROR: Missing required environment variable in .env: GEMINI_API_KEY", file=sys.stderr)
        return 1

    structured_res = run_structured_output_probe(model=model, api_key=api_key)
    if not structured_res.get("status"):
        print_report(model=model, structured_res=structured_res, tool_res=None)
        return 1

    tool_res = run_tool_calling_probe(model=model, api_key=api_key)
    overall_ok = print_report(model=model, structured_res=structured_res, tool_res=tool_res)
    return 0 if overall_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
