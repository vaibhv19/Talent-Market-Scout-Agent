"""Probe the Adzuna Jobs Search API and analyse raw cached responses.

Defaults to dry-run mode (no HTTP requests). Pass ``--live`` to execute
uncached requests against the Adzuna API.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = REPO_ROOT / ".cache" / "adzuna"
USAGE_FILE = CACHE_DIR / "usage.json"
API_ENDPOINT_TEMPLATE = "https://api.adzuna.com/v1/api/jobs/{country}/search/1"
RESULTS_PER_PAGE = 50
MAX_TOTAL_KEY_CALLS = 25
REQUEST_TIMEOUT_SECONDS = 30

PROBES: list[dict[str, str]] = [
    {"country": "in", "what": "data analyst", "where": "Bangalore"},
    {"country": "us", "what": "software engineer", "where": "Austin"},
    {"country": "in", "what": "rust developer", "where": "Indore"},
]

EXPECTED_FIELDS = (
    "id",
    "title",
    "description",
    "created",
    "company",
    "location",
    "category",
    "salary_min",
    "salary_max",
    "salary_is_predicted",
    "contract_type",
    "contract_time",
    "redirect_url",
    "adref",
    "latitude",
    "longitude",
)


def _slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")


def cache_path_for(probe: dict[str, str]) -> Path:
    filename = f"{_slugify(probe['country'])}_{_slugify(probe['what'])}_{_slugify(probe['where'])}.json"
    return CACHE_DIR / filename


def safe_endpoint(country: str) -> str:
    return API_ENDPOINT_TEMPLATE.format(country=country)


def load_usage() -> dict[str, Any]:
    if not USAGE_FILE.exists():
        return {"total_requests": 0, "history": []}
    with USAGE_FILE.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        return {"total_requests": 0, "history": []}
    data.setdefault("total_requests", 0)
    data.setdefault("history", [])
    return data


def save_usage(usage: dict[str, Any]) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    with USAGE_FILE.open("w", encoding="utf-8") as fh:
        json.dump(usage, fh, indent=2)


def record_real_request(
    probe: dict[str, str],
    status_code: int | None,
    outcome: str,
) -> dict[str, Any]:
    usage = load_usage()
    usage["total_requests"] = int(usage.get("total_requests", 0)) + 1
    usage["history"].append(
        {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "country": probe["country"],
            "what": probe["what"],
            "where": probe["where"],
            "results_per_page": RESULTS_PER_PAGE,
            "status_code": status_code,
            "outcome": outcome,
        }
    )
    save_usage(usage)
    return usage


def _redact_secrets(text: str, secrets: tuple[str, ...]) -> str:
    redacted = text
    for secret in secrets:
        if secret:
            redacted = redacted.replace(secret, "[REDACTED]")
    redacted = re.sub(r"(app_(?:id|key)=)[^&\s'\"]+", r"\1[REDACTED]", redacted)
    return redacted


def fetch_and_cache_probe(
    probe: dict[str, str],
    app_id: str,
    app_key: str,
) -> Path:
    """Execute a single unretried GET request and persist raw JSON bytes immediately."""
    usage = load_usage()
    if int(usage.get("total_requests", 0)) >= MAX_TOTAL_KEY_CALLS:
        raise RuntimeError(
            f"Safety stop: recorded usage ({usage['total_requests']}) reached limit ({MAX_TOTAL_KEY_CALLS})."
        )

    endpoint = safe_endpoint(probe["country"])
    params = {
        "app_id": app_id,
        "app_key": app_key,
        "what": probe["what"],
        "where": probe["where"],
        "results_per_page": RESULTS_PER_PAGE,
    }

    try:
        response = requests.get(endpoint, params=params, timeout=REQUEST_TIMEOUT_SECONDS)
    except requests.RequestException as exc:
        record_real_request(probe, status_code=None, outcome=f"network_error:{type(exc).__name__}")
        raise RuntimeError(
            f"Request failed ({type(exc).__name__}) for {endpoint} "
            f"[what={probe['what']!r}, where={probe['where']!r}]."
        ) from None

    if response.status_code != 200:
        record_real_request(probe, status_code=response.status_code, outcome="http_error")
        snippet = _redact_secrets(response.text[:300], (app_id, app_key))
        raise RuntimeError(
            f"HTTP {response.status_code} ({response.reason}) for {endpoint} "
            f"[what={probe['what']!r}, where={probe['where']!r}]. Body: {snippet}"
        )

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    target = cache_path_for(probe)
    # Persist raw payload bytes immediately before any parsing or analysis.
    target.write_bytes(response.content)
    record_real_request(probe, status_code=response.status_code, outcome="ok")
    return target


def _extract_display_name(value: Any) -> str:
    if isinstance(value, dict):
        return str(value.get("display_name") or "")
    if value is None:
        return ""
    return str(value)


def _normalise_text(value: Any) -> str:
    return " ".join(str(value or "").lower().split())


def _looks_truncated(description: str) -> bool:
    stripped = description.rstrip()
    return stripped.endswith("...") or stripped.endswith("…") or stripped.endswith("[...]")


def _parse_iso_datetime(raw: Any) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _fmt_share(count: int, total: int) -> str:
    if total == 0:
        return "0/0 (0.0%)"
    pct = (count / total) * 100.0
    return f"{count}/{total} ({pct:.1f}%)"


def analyse_payload(probe: dict[str, str], cache_file: Path, payload: dict[str, Any]) -> None:
    results = payload.get("results")
    if not isinstance(results, list):
        results = []

    total_count = payload.get("count")
    n = len(results)

    print("=" * 72)
    print(
        f"Probe: country={probe['country']} | what={probe['what']!r} | "
        f"where={probe['where']!r}"
    )
    print(f"Cache file: {cache_file.relative_to(REPO_ROOT)}")
    print(f"Total count (API 'count'): {total_count}")
    print(f"Results returned: {n}")

    if n == 0:
        print("No result records to analyse.")
        return

    has_salary_min = sum(1 for r in results if r.get("salary_min") is not None)
    has_salary_max = sum(1 for r in results if r.get("salary_max") is not None)
    has_salary_both = sum(
        1 for r in results if r.get("salary_min") is not None and r.get("salary_max") is not None
    )
    predicted_count = sum(1 for r in results if str(r.get("salary_is_predicted")) == "1")

    print(
        "Salary fields: "
        f"salary_min={_fmt_share(has_salary_min, n)}, "
        f"salary_max={_fmt_share(has_salary_max, n)}, "
        f"both={_fmt_share(has_salary_both, n)}"
    )
    print(f"salary_is_predicted = 1: {_fmt_share(predicted_count, n)}")

    descriptions = [r.get("description") if isinstance(r.get("description"), str) else "" for r in results]
    lengths = [len(d) for d in descriptions]
    truncated = sum(1 for d in descriptions if _looks_truncated(d))
    print(
        "Description length (chars): "
        f"min={min(lengths)}, median={statistics.median(lengths):.1f}, max={max(lengths)}"
    )
    print(f"Descriptions looking truncated (ends with '...', '…', or '[...]'): {_fmt_share(truncated, n)}")

    key_counts: Counter[tuple[str, str, str]] = Counter()
    for r in results:
        key = (
            _normalise_text(r.get("title")),
            _normalise_text(_extract_display_name(r.get("company"))),
            _normalise_text(_extract_display_name(r.get("location"))),
        )
        key_counts[key] += 1
    duplicate_records = sum(cnt - 1 for cnt in key_counts.values() if cnt > 1)
    duplicate_groups = sum(1 for cnt in key_counts.values() if cnt > 1)
    print(
        f"Duplicates by normalised (title, company, location): "
        f"{duplicate_records} extra record(s) across {duplicate_groups} duplicate group(s) "
        f"({len(key_counts)} unique)"
    )

    dates = [dt for dt in (_parse_iso_datetime(r.get("created")) for r in results) if dt is not None]
    if dates:
        print(f"Posting dates ('created'): oldest={min(dates).isoformat()}, newest={max(dates).isoformat()}")
    else:
        print("Posting dates ('created'): none parseable")

    all_keys = set(EXPECTED_FIELDS)
    for r in results:
        if isinstance(r, dict):
            all_keys.update(r.keys())

    missing_stats: list[tuple[str, int]] = []
    for field in sorted(all_keys):
        missing = sum(
            1
            for r in results
            if field not in r or r.get(field) is None or r.get(field) == ""
        )
        if missing > 0:
            missing_stats.append((field, missing))

    missing_stats.sort(key=lambda item: (-item[1], item[0]))
    if missing_stats:
        print("Missing/empty fields:")
        for field, missing in missing_stats:
            print(f"  - {field}: {_fmt_share(missing, n)}")
    else:
        print("Missing/empty fields: none")

    print("Sample records (up to 2):")
    for idx, record in enumerate(results[:2], start=1):
        print(f"--- Sample {idx} ---")
        print(json.dumps(record, indent=2, ensure_ascii=False))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Probe Adzuna Jobs API (dry-run by default; pass --live to call API)."
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Execute uncached API requests. Without this flag, runs in dry-run mode.",
    )
    args = parser.parse_args(argv)

    if args.live:
        load_dotenv(REPO_ROOT / ".env")
        app_id = os.getenv("ADZUNA_APP_ID", "").strip()
        app_key = os.getenv("ADZUNA_APP_KEY", "").strip()
        if not app_id or not app_key:
            missing = [
                name
                for name, val in (("ADZUNA_APP_ID", app_id), ("ADZUNA_APP_KEY", app_key))
                if not val
            ]
            print(f"ERROR: Missing required environment variable(s) in .env: {', '.join(missing)}", file=sys.stderr)
            return 1
    else:
        app_id = ""
        app_key = ""

    mode_label = "LIVE" if args.live else "DRY-RUN"
    print(f"Adzuna API Probe [{mode_label}]")
    print(f"Cache directory: {CACHE_DIR.relative_to(REPO_ROOT)}")

    for idx, probe in enumerate(PROBES, start=1):
        cache_file = cache_path_for(probe)
        endpoint = safe_endpoint(probe["country"])

        if cache_file.exists():
            print(
                f"[{idx}/{len(PROBES)}] CACHE HIT: {cache_file.relative_to(REPO_ROOT)} "
                f"(no API call needed)"
            )
            with cache_file.open("r", encoding="utf-8") as fh:
                payload = json.load(fh)
            analyse_payload(probe, cache_file, payload)
            continue

        if not args.live:
            print(
                f"[{idx}/{len(PROBES)}] WOULD CALL: GET {endpoint} "
                f"| params={{what={probe['what']!r}, where={probe['where']!r}, "
                f"results_per_page={RESULTS_PER_PAGE}, app_id=<env>, app_key=<env>}} "
                f"-> {cache_file.relative_to(REPO_ROOT)}"
            )
            continue

        print(
            f"[{idx}/{len(PROBES)}] CALLING LIVE: GET {endpoint} "
            f"(what={probe['what']!r}, where={probe['where']!r}, results_per_page={RESULTS_PER_PAGE})"
        )
        try:
            saved_path = fetch_and_cache_probe(probe, app_id=app_id, app_key=app_key)
        except RuntimeError as exc:
            print(f"STOPPING ON ERROR: {exc}", file=sys.stderr)
            usage = load_usage()
            print(f"Total real requests recorded in {USAGE_FILE.relative_to(REPO_ROOT)}: {usage['total_requests']}")
            return 1

        with saved_path.open("r", encoding="utf-8") as fh:
            payload = json.load(fh)
        analyse_payload(probe, saved_path, payload)

    usage = load_usage()
    print("=" * 72)
    print(f"Total real requests recorded in {USAGE_FILE.relative_to(REPO_ROOT)}: {usage['total_requests']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
