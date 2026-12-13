# Search Sufficiency & Broadening Rules Specification: Talent Market Scout Agent

| Document Metadata | Value |
| --- | --- |
| **Product Name** | Talent Market Scout Agent |
| **Organization** | Joveo (AI Enablement Intern Technical Assessment) |
| **Document Path** | `docs/SEARCH_SUFFICIENCY_RULES.md` |
| **Authoritative Sources** | `docs/PRD.md` (§9, §16.3, `FR-09`–`FR-13`), `docs/APP_FLOW.md` (§5–§6), `docs/ARCHITECTURE.md` (§2–§4), `docs/STATE_SCHEMA.md` (§2.5–§2.6, §4.2), `docs/DATA_CONTRACTS.md` (§2B, §2E.2), `docs/CONFIDENCE_THRESHOLDS.md`, `docs/HIRING_OUTLOOK_RULES.md`, `docs/REQUIREMENTS_TRACEABILITY.md` |
| **Target Branch** | `develop` |
| **Status** | Draft — Proposed Operational Rules (Pre-Implementation Baseline) |
| **Last Updated** | 2026-12-13 |

> **Status & Quota Disclaimer:** `docs/PRD.md` §16.3 leaves the exact numerical sufficiency threshold and search-broadening order as pending design decisions, while establishing a **hard maximum of 2 broadening retries** (`FR-12`) and an Adzuna development budget of **25 initial calls (~22 remaining)** (`PRD` §9.4). This document defines the proposed deterministic sufficiency threshold, broadening sequence, stop conditions, and degraded-mode transitions for implementation. No Python code has been implemented yet, and no live API calls have been made.

---

## 1. Purpose and Scope

Job-board queries frequently return either noisy duplicates (e.g., `6` extra duplicates out of `50` records in the cached Bangalore probe) or `0` results on niche role/location combinations (e.g., `Rust Developer, Indore` returning `count=0`). Without explicit sufficiency and broadening rules, the agent would either:
- Synthesize misleading market briefs from `2`–`3` postings without trying legitimate query relaxations, **or**
- Loop indefinitely over broad/unrelated searches, burning Adzuna's limited API quota (`~22` remaining calls) and contaminating role/location benchmarks with irrelevant postings.

This specification defines:
1. What qualifies as a **sufficient** sample of unique, relevant postings (`FR-11`).
2. How insufficient results trigger a **deterministic, constraint-preserving broadening sequence** capped at **2 retries** (`FR-12`).
3. Exact **stop conditions** and transitions into normal (`<=200` / `>200`), `degraded_sparse`, and `degraded_zero` analysis modes.

---

## 2. Definition of Sufficient Results

### 2.1 Four Distinct Posting Counts (Never Conflate)

| Metric | Source / State Field | Meaning & Role in Sufficiency |
| --- | --- | --- |
| **API total index count** | `AgentState.api_total_count` / `DemandStats.api_total_count` | Adzuna's `count` metadata (e.g., `634` in Bangalore, `2,437` in Austin). Reflects index scale, **never** retrieved or analysed volume (`PRD` §9.3 #6). **Ignored** by sufficiency checks. |
| **Raw retrieved records** | `AgentState.raw_postings` (flattened from `raw_retrieval_batches`) | Total records returned across Adzuna pages/attempts, including intra-page and cross-retry duplicates. Used for funnel accounting, **not** sufficiency. |
| **Unique postings after dedup** | `AgentState.deduped_postings` | Records remaining after ID and normalized `(title, company, location_display)` deduplication (`FR-09`). Still may contain off-target roles/locations. |
| **Relevant unique (analysed) postings** | `AgentState.filtered_postings` (`len(filtered_postings)`) | Unique postings passing relevance filtering (`FR-10`). **This is the sole count evaluated by sufficiency rules.** |

### 2.2 Proposed Sufficiency Threshold & Market Conditions

- **Proposed Minimum Sufficiency Threshold:**
  $$\text{SUFFICIENCY\_MIN\_POSTINGS} = 10 \text{ unique, relevance-filtered postings}$$
- **Default Retrieval Target (`SearchPlan.target_posting_count`):** `50` records (`results_per_page=50`, costing `1` Adzuna HTTP call per attempt).

| Condition | Exact Rule on `len(filtered_postings)` & `retry_count` | Downstream Routing / `analysis_mode` |
| --- | --- | --- |
| **Sufficient** | `len(filtered_postings) >= 10` (at any `retry_count` in `0, 1, 2`) | `is_sufficient_postings = True` -> stop broadening; route to `"normal"` analysis (`<=200` standard or `>200` batched extraction). |
| **Insufficient (Retry Eligible)** | `len(filtered_postings) < 10` **and** `retry_count < 2` (and constraint-preserving broadening exists) | `is_sufficient_postings = False` -> route to `search_broadener` (`retry_count + 1`). |
| **Insufficient-but-Usable / Sparse (`degraded_sparse`)** | `1 <= len(filtered_postings) <= 9` **and** broadening has stopped (`retry_count == 2` or essential constraints forbid broadening) | `is_sufficient_postings = False`, `degraded_mode = True`, `analysis_mode = "degraded_sparse"` -> attempt skill extraction & partial stats on available postings with `overall_confidence = "LOW"`. |
| **Zero-Result (`degraded_zero`)** | `len(filtered_postings) == 0` **and** broadening has stopped (`retry_count == 2` or essential constraints forbid broadening) | `is_sufficient_postings = False`, `degraded_mode = True`, `analysis_mode = "degraded_zero"` -> skip skill extraction & posting stats; output no-data brief with `overall_confidence = "LOW"` and zero fabricated metrics. |

### 2.3 Rationale for `SUFFICIENCY_MIN_POSTINGS = 10`
1. **Direct alignment with `CONFIDENCE_THRESHOLDS.md`:** `CONFIDENCE_THRESHOLDS.md` §3–§4 enforces a hard ceiling where `< 10` postings always force `LOW` confidence, while `>= 10` is the exact entry floor for `MEDIUM` confidence. Setting `SUFFICIENCY_MIN_POSTINGS = 10` ensures the agent only broadens when a sample is too thin even for `MEDIUM` confidence.
2. **Compatibility with Adzuna quota & probe baselines:** At `results_per_page=50` (`1` call per query), standard city markets clear `10` immediately (`44` unique in Bangalore, `50` unique in Austin) without spending retry calls from the `~22`-call budget.
3. **Avoids false scarcity vs. over-broadening:** Markets with `1`–`9` unique relevant postings legitimately trigger up to 2 targeted relaxations before concluding the sample is sparse.

---

## 3. Search-Broadening Sequence (Max 2 Retries)

When `len(filtered_postings) < 10` and `retry_count < 2`, `search_broadener` applies **at most two deterministic relaxation steps** (`FR-12`). Every expansion is logged in `AgentState.broadening_history` and `RunNotes.search_expansions`.

### 3.1 Ordered Broadening Steps

| Retry Step | Target `retry_count` | Parameters Relaxed (Deterministic Order) | Rationale |
| --- | :---: | --- | --- |
| **Initial Search** | `0` | Exact clarified `effective_role`, `effective_location`, `country_code`, and any user-specified recency (`max_days_old`) or optional qualifier filters (`seniority`, `work_mode`, `additional_requirements`). | Baseline precision-first query (`1` API call). |
| **Retry 1 — Query, Optional-Modifier & Safe-Synonym Relaxation** | `1` | 1. Relax optional recency restrictions (`max_days_old` -> `None`).<br>2. Remove non-essential optional qualifiers (`seniority`, `work_mode`, extra keywords) from the query string while preserving `effective_role`.<br>3. Use only safe, closely related title synonyms that preserve the exact requested role/technology.<br>4. Preserve exact `effective_location`, `country_code`, and all essential constraints. | Recovers phrasing/filter misses within the exact requested location and role. If no valid, non-duplicate Retry 1 candidate exists, broadening stops early (`Retry 2` never substitutes for a skipped `Retry 1`). |
| **Retry 2 — Controlled Location & Same-Discipline Parent Role** | `2` | Executed **only** after `Retry 1` (`retry_count == 1`):<br>1. Expand `location_filter` one geographic tier outward within the **same `country_code`** only if location is **not** locked as an essential constraint.<br>2. Consider a same-discipline parent role only when it preserves the requested occupation family and does **not** violate essential technology/role constraints.<br>3. Never combine transformations that violate any user constraint. | Recovers regional or parent-discipline market signal only after local query/synonym relaxation has been attempted and remained insufficient. |

### 3.2 Essential Constraints That Must NEVER Be Silently Removed
Broadening must preserve user intent. The following constraints are **non-negotiable** unless explicitly authorized:
1. **Target Country (`country_code`):** Never switch Adzuna country endpoints (e.g., `in` -> `us` or `gb`).
2. **Core Occupation / Discipline:** Never broaden across unrelated job families (e.g., never turn `"Rust Developer"` into `"Project Manager"` or `"Data Analyst"` into `"Sales Associate"`).
3. **Explicit Hard User Constraints (`essential_constraints`):** If the user's request or clarification explicitly marks a requirement as mandatory/non-negotiable (e.g., `"strictly Indore only"`, `"must require Rust — no alternative languages"`, `"remote-only required"`):
   - Any broadening step that would drop or violate that essential constraint is **disallowed**.
   - Relevance filtering (`post_filter`) must continue enforcing essential constraints on newly fetched records so broadening never sneaks in off-constraint postings.
4. **No Duplicate Query Execution:** If a candidate broadened `(primary_query, location_filter, max_days_old)` matches a query already recorded in `AgentState.search_queries_executed`, skip it (or advance to the next eligible step; if none exists, stop immediately without spending an API call).

---

## 4. Stop Conditions

The retrieval/broadening loop evaluates stop conditions strictly in `post_filter` / `search_broadener`:

| Outcome / Condition | Graph Action | Resulting State |
| --- | --- | --- |
| **1. Sufficient results reached** (`len(filtered_postings) >= 10`) | **Stop searching.** Route to skill extraction (`<=200` standard or `>200` batched). | `is_sufficient_postings = True`, `analysis_mode = "normal"`, `degraded_mode = False`. |
| **2. Insufficient & retry eligible** (`len(filtered_postings) < 10`, `retry_count < 2`, valid non-duplicate constraint-preserving candidate exists for stage `retry_count + 1`, no fatal error) | **Continue searching.** Route to `search_broadener` -> approve new `SearchPlan` -> increment `retry_count` only upon dispatch -> `job_fetcher`. | `is_sufficient_postings = False`, `retry_count` incremented (`1` or `2`, always matching `step_number`). |
| **3. Maximum retries exhausted (`retry_count >= 2`)** | **Hard stop.** Never issue a 3rd broadening retry (`FR-12`). Route to degraded path. | `degraded_mode = True`; `analysis_mode = "degraded_sparse"` (if `1..9`) or `"degraded_zero"` (if `0`). |
| **4. No valid candidate for current stage (essential constraints or unavailable/duplicate stage)** | **Early stop.** If stage `retry_count + 1` has no valid, non-duplicate, constraint-preserving candidate (e.g., unavailable Retry 1 does not skip to Retry 2), stop without making forbidden or duplicate API calls. | `degraded_mode = True`; `analysis_mode = "degraded_sparse"` or `"degraded_zero"`; `retry_count` not incremented; reason logged in `insufficiency_reason` & `run_notes`. |
| **5. Fatal configuration / API / user-cancellation boundary** | **Immediate stop (`END`).** Occurs on missing credentials, unsupported country pre-check, unrecoverable API error, or `plan_approved=False` (`FR-25`). | `run_status = "failed"` (with redacted `errors`) or `"cancelled"` (`plan_approved=False`). |

---

## 5. Deduplication and Sufficiency Accounting

Consistent with `docs/STATE_SCHEMA.md` (§2.5, §4.2):
1. **Cumulative Batch Preservation (`raw_retrieval_batches`):** Each `job_fetcher` call stores returned records in `raw_retrieval_batches[retrieval_key]` (keyed by `(retry_count, query_idx, page)`). Replay of the exact same retrieval key overwrites idempotently; separate retries (`retry_count=0`, `1`, `2`) accumulate additively.
2. **Deterministic Re-Deduplication Before Sufficiency:** On every retrieval cycle, `post_filter`:
   - Flattens `raw_retrieval_batches` into `raw_postings`.
   - Deduplicates by `posting_id` and normalized `(title, company, location_display)` into `deduped_postings`.
   - Updates `duplicates_removed_count = len(raw_postings) - len(deduped_postings)`.
   - Applies role, location, and essential-constraint relevance filtering (`FR-10`) to produce `filtered_postings` and `irrelevant_removed_count = len(deduped_postings) - len(filtered_postings)`.
3. **Cross-Retry Accumulation Effect:** Suppose Attempt `0` yields `6` unique relevant postings, and Retry `1` returns `8` raw postings—where `2` overlap with Attempt `0` (`duplicates_removed_count += 2`) and `1` is irrelevant (`irrelevant_removed_count += 1`). `filtered_postings` now holds `6 + (8 - 2 - 1) = 11` unique relevant postings (`>= 10`), so sufficiency passes at `retry_count = 1` without running Retry `2`.
4. **Why Dedup Must Precede Sufficiency:** Without pre-sufficiency deduplication, a query returning `12` raw listings containing `6` duplicates would falsely pass `>= 10` despite only having `6` real jobs.

---

## 6. Confidence and Downstream Analysis Interaction

Sufficiency and confidence are related **gates**, not identical concepts (`CONFIDENCE_THRESHOLDS.md`, `HIRING_OUTLOOK_RULES.md`):

- **Sufficient (`>= 10`) does NOT guarantee `HIGH` confidence:**
  - `10`–`29` unique relevant postings (`analysis_mode = "normal"`) still fail `CONFIDENCE_THRESHOLDS.md`'s `>= 30` requirement for `HIGH` and cap at **`MEDIUM`** (or **`LOW`** if coverage `< 40%`, consistency is `"weak"`, or skill descriptions are `>= 90%` truncated).
  - Even `44` or `50` postings (e.g., Bangalore `94%` truncated descriptions or Austin `92%` predicted salaries) trigger `CONFIDENCE_THRESHOLDS` truncation and predicted-heavy safeguards (`LOW` for those affected insights, capping `overall_confidence` at `MEDIUM` or `LOW`).
- **`degraded_sparse` (`1..9` postings):**
  - Enforces `overall_confidence = "LOW"`.
  - Skill extraction (`FR-14`) and partial deterministic analytics (`DemandStats`, `CompensationStats`) **still run** on the `1..9` postings (`ARCHITECTURE` §2–§3), with explicit sample-size caveats in `RunNotes.data_limitations`.
  - In `HIRING_OUTLOOK_RULES.md`, low posting volume alone never triggers `HARD TO FILL`.
- **`degraded_zero` (`0` postings):**
  - Enforces `overall_confidence = "LOW"`.
  - Skill extraction and posting-dependent compensation statistics are **skipped** (`demand_stats.analysed_postings_count = 0`, `compensation_stats` has `median_salary = None`).
  - `HIRING_OUTLOOK_RULES.md` assigns `COMPETITIVE` as a conservative fallback with an explicit zero-postings `LOW`-confidence justification.

---

## 7. Worked Examples

### Example 1 — Clear Search Reaching Sufficiency Immediately
- **Input:** `Role: Data Analyst`, `Location: Bangalore`, `Seniority: Mid-level`, `Currency: INR`.
- **Execution (`retry_count = 0`):** Initial `SearchPlan` queries `country="in"`, `what="data analyst"`, `where="Bangalore"`, `results_per_page=50`.
- **Observed Probe Baseline (`PRD` §9.2):** Adzuna returns `api_total_count = 634`, `50` raw records, with `6` duplicate records removed -> `44` unique postings. Assuming relevance filtering retains `>= 10` (e.g., `40`–`44`), `len(filtered_postings) >= 10`.
- **Outcome:** Stops broadening immediately at `retry_count = 0` (`1` API call used); enters `analysis_mode = "normal"` (`<= 200` standard skill extraction). Note: Confidence is still evaluated separately (`94%` truncated descriptions in the probe would downgrade skill confidence under `CONFIDENCE_THRESHOLDS` §4.4).

### Example 2 — Initially Insufficient Search Reaching Sufficiency After Broadening
- **Input (Illustrative):** `Role: Staff Reliability Engineer`, `Location: Pune`, `max_days_old: 14`, `Seniority: Staff`.
- **Attempt 0 (`retry_count = 0`):** Exact query with `max_days_old=14` returns `7` raw postings -> `6` unique relevant postings (`6 < 10`). Insufficient (`retry_count = 0 < 2`).
- **Retry 1 (`retry_count = 1`):** `search_broadener` preserves `Pune` and core role, lifts `max_days_old` (`None`), drops `"Staff"` from the query string, and expands to title variants (`"Site Reliability Engineer"`, `"Staff SRE"`). Adzuna returns `9` raw postings (`2` duplicate with Attempt 0, `1` irrelevant) -> `6` net-new relevant postings.
- **Post-Retry 1 Sufficiency Check:** Cumulative `len(filtered_postings) = 6 + 6 = 12 >= 10`.
- **Outcome:** Sufficiency reached at `retry_count = 1`; Retry 2 is skipped (saving API quota). Enters `analysis_mode = "normal"`, noting the `12`-posting sample caps brief confidence at `MEDIUM` max and logs the Retry 1 expansion in `RunNotes`.

### Example 3 — Sparse Result After Both Retries (`degraded_sparse`)
- **Input (Illustrative):** `Role: Embedded Rust Firmware Engineer`, `Location: Kochi`.
- **Attempt 0 (`retry_count = 0`):** Returns `2` unique relevant postings (`< 10`).
- **Retry 1 (`retry_count = 1`):** Relaxes optional filters and adds `"Rust Systems Engineer"` title variant -> `2` net-new unique relevant postings (`cumulative = 4 < 10`).
- **Retry 2 (`retry_count = 2`):** Expands location within India (`country="in"`) from `"Kochi"` to `"Kerala"` -> `1` net-new unique relevant posting (`cumulative = 5 < 10`).
- **Outcome:** `retry_count == 2` reached -> hard stop. Enters `analysis_mode = "degraded_sparse"` (`5` postings), attempts skill extraction and partial stats on those `5` postings, enforces `overall_confidence = "LOW"`, and documents all expansions and sparse-sample caveats in `RunNotes`.

### Example 4 — Zero-Result Search After Both Retries (`degraded_zero`)
- **Input:** `Role: Rust Developer`, `Location: Indore` (`country="in"`).
- **Observed Probe Baseline (`PRD` §9.2):** Initial Adzuna probe (`retry_count = 0`) returned `api_total_count = 0`, `0` retrieved records.
- **Broadening Execution (Illustrative Workflow Behavior):** Because `0 < 10` and `retry_count < 2`, `search_broadener` executes Retry 1 (e.g., removing optional filters / adding `"Rust Software Engineer"`) and, if still `< 10`, Retry 2 (e.g., expanding `"Indore"` to `"Madhya Pradesh"` within `country="in"`). Suppose both retries also return `0` relevant postings *(hypothetical outcome; not claimed as an observed live call)*.
- **Outcome:** At `retry_count == 2` with `len(filtered_postings) == 0`, broadening stops and routes to `analysis_mode = "degraded_zero"`. Skill extraction and posting-dependent salary/demand stats are skipped, `overall_confidence = "LOW"`, `hiring_outlook = "COMPETITIVE"` (conservative zero-data fallback), and the brief transparently reports `0` postings with zero fabricated metrics.

### Example 5 — Unavailable Stage / Essential User Constraint Blocks Broadening (Early Stop)
- **Input (Illustrative):** `Role: Rust Developer`, `Location: Indore`, `Additional requirements: "Essential: Indore on-site only (do not expand outside Indore) and strictly Rust roles only (no alternative languages)"`, with no restrictive `max_days_old` or optional modifiers to relax and no unexecuted safe synonyms.
- **Attempt 0 (`retry_count = 0`):** Returns `0` (or `2`) postings in Indore.
- **Broadening Evaluation (`next_attempt = 1`):**
  - Stage 1 (`Retry 1`) finds no valid optional-filter relaxation or unexecuted safe synonym (`synonyms_available=()`).
  - Because `Retry 2` cannot execute as a substitute for a skipped `Retry 1` (and essential constraints `lock_location=True`, `lock_exact_tech_or_role=True` would forbid Retry 2 anyway), `select_next_broadening_step` returns `None`.
- **Outcome:** Graph halts broadening immediately at `retry_count = 0` without incrementing `retry_count`, violating user constraints, or wasting Adzuna quota, entering `degraded_zero` (if `0`) or `degraded_sparse` (if `2`) with `RunNotes` explaining why broadening stopped early.

---

## 8. Deterministic Pseudocode

```python
from dataclasses import dataclass
from typing import Literal

SUFFICIENCY_MIN_POSTINGS: int = 10  # Proposed baseline (PRD §16.3)
MAX_BROADENING_RETRIES: int = 2     # Mandatory hard cap (FR-12)

AnalysisMode = Literal["normal", "degraded_sparse", "degraded_zero"]
NextAction = Literal["analyse", "broaden", "degraded_sparse", "degraded_zero"]


@dataclass(frozen=True)
class EssentialConstraints:
    """Explicit non-negotiable user constraints that broadening must never violate."""

    lock_location: bool = False
    lock_exact_tech_or_role: bool = False
    lock_work_mode: bool = False


@dataclass(frozen=True)
class BroadeningCandidate:
    """Deterministic query transformation for a broadening retry."""

    step_number: int  # 1 or 2
    strategy_name: str
    primary_query: str
    title_variants: tuple[str, ...]
    location_filter: str
    max_days_old: int | None
    drop_optional_qualifiers: bool


def evaluate_sufficiency(filtered_count: int) -> bool:
    """Check whether unique, relevance-filtered postings meet sufficiency threshold."""
    return filtered_count >= SUFFICIENCY_MIN_POSTINGS


def select_next_broadening_step(
    current_retry_count: int,
    *,
    current_query: str,
    current_location: str,
    current_max_days_old: int | None,
    base_role_query: str | None,
    safe_synonyms: tuple[str, ...],
    expanded_location: str | None,
    parent_discipline_query: str | None,
    executed_query_signatures: set[tuple[str, str, int | None]],
    constraints: EssentialConstraints,
) -> BroadeningCandidate | None:
    """Return the candidate for exact stage (current_retry_count + 1), or None to stop."""
    if current_retry_count < 0 or current_retry_count >= MAX_BROADENING_RETRIES:
        return None

    next_attempt = current_retry_count + 1

    # Stage 1 ONLY (retry_count == 0 -> step_number == 1):
    # Relax optional recency/qualifiers or try safe synonymous phrasing; preserve exact location.
    if next_attempt == 1:
        relaxed_query = base_role_query or current_query
        if current_max_days_old is not None or relaxed_query.lower() != current_query.lower():
            candidate_sig = (relaxed_query.lower(), current_location.lower(), None)
            if candidate_sig not in executed_query_signatures:
                return BroadeningCandidate(
                    step_number=1,
                    strategy_name="relax_recency_and_optional_filters",
                    primary_query=relaxed_query,
                    title_variants=safe_synonyms,
                    location_filter=current_location,
                    max_days_old=None,
                    drop_optional_qualifiers=True,
                )

        if not constraints.lock_exact_tech_or_role:
            for synonym in safe_synonyms:
                syn_sig = (synonym.lower(), current_location.lower(), None)
                if syn_sig not in executed_query_signatures:
                    return BroadeningCandidate(
                        step_number=1,
                        strategy_name="safe_title_synonym_expansion",
                        primary_query=synonym,
                        title_variants=safe_synonyms,
                        location_filter=current_location,
                        max_days_old=None,
                        drop_optional_qualifiers=True,
                    )

        # Retry 2 must NEVER run as a substitute when Retry 1 has no valid candidate
        return None

    # Stage 2 ONLY (retry_count == 1 -> step_number == 2):
    # Controlled location and/or same-discipline parent-role expansion (same country_code).
    if next_attempt == 2:
        new_location = (
            expanded_location
            if (expanded_location and not constraints.lock_location)
            else current_location
        )
        new_query = (
            parent_discipline_query
            if (parent_discipline_query and not constraints.lock_exact_tech_or_role)
            else current_query
        )
        changed = (
            new_location.lower() != current_location.lower()
            or new_query.lower() != current_query.lower()
        )
        candidate_sig = (new_query.lower(), new_location.lower(), None)
        if changed and candidate_sig not in executed_query_signatures:
            return BroadeningCandidate(
                step_number=2,
                strategy_name="controlled_location_and_parent_role_expansion",
                primary_query=new_query,
                title_variants=safe_synonyms if not constraints.lock_exact_tech_or_role else (),
                location_filter=new_location,
                max_days_old=None,
                drop_optional_qualifiers=True,
            )

    return None


def decide_next_retrieval_step(
    filtered_count: int,
    retry_count: int,
    next_candidate: BroadeningCandidate | None,
) -> tuple[NextAction, AnalysisMode | None, int]:
    """Deterministic routing decision returning (action, analysis_mode, updated_retry_count)."""
    if evaluate_sufficiency(filtered_count):
        return ("analyse", "normal", retry_count)

    expected_step = retry_count + 1
    if (
        retry_count < MAX_BROADENING_RETRIES
        and next_candidate is not None
        and next_candidate.step_number == expected_step
    ):
        # Retry counter increments ONLY when a valid stage plan is approved for execution
        return ("broaden", None, expected_step)

    if filtered_count > 0:
        return ("degraded_sparse", "degraded_sparse", retry_count)

    return ("degraded_zero", "degraded_zero", retry_count)
```

---

## 9. Offline Test Scenarios (`pytest`)

1. **Threshold boundary (`9` vs. `10`):** `filtered_postings = 9` with `retry_count = 0` -> `is_sufficient_postings=False` (`"broaden"`); `filtered_postings = 10` -> `is_sufficient_postings=True` (`"analyse"`, `analysis_mode="normal"`).
2. **API `count` cannot satisfy sufficiency:** `api_total_count = 634` while `filtered_postings = 5` -> sufficiency returns `False` (`"broaden"`).
3. **Duplicate-heavy results:** Attempt 0 returns `15` raw records containing `7` duplicates (`deduped = 8`, `filtered = 8 < 10`) -> triggers Retry 1 rather than falsely passing `>= 10`.
4. **Cross-retry cumulative sufficiency & early exit at Retry 1:** Attempt 0 gives `6` unique relevant postings; Retry 1 adds `8` raw (`2` duplicates with Attempt 0, `1` off-target -> `5` net-new) -> cumulative `11 >= 10` -> stops at `retry_count = 1` without executing Retry 2.
5. **Retry limit & counter-accounting enforcement (`MAX_BROADENING_RETRIES = 2`):** Force `< 10` relevant postings across Attempt 0, Retry 1, and Retry 2 -> asserts `step_number` always equals `retry_count + 1`, `retry_count` increments only when a valid plan is approved, and `retry_count` never exceeds `2`.
6. **Strict stage separation & order (Retry 1 before Retry 2):**
   - With `retry_count = 0`, Retry 1 relaxes recency/optional filters or uses safe synonyms while preserving exact `location_filter`.
   - With `retry_count = 1`, Retry 2 applies controlled `expanded_location` and/or `parent_discipline_query` within the same `country_code`.
   - **Unavailable Retry 1 does not skip to Retry 2:** With `retry_count = 0`, `current_max_days_old = None`, `base_role_query = current_query`, and `safe_synonyms = ()`, `select_next_broadening_step` returns `None` even when `expanded_location` is provided—halting early without incrementing `retry_count` or executing Retry 2 as a substitute.
7. **Zero-result stop condition (`degraded_zero`):** Replay `.cache/adzuna/in_rust_developer_indore.json` (`0` records) through 2 mocked `0`-result retries -> routes to `degraded_zero` (`overall_confidence="LOW"`, no skill extraction, no fabricated metrics).
8. **Sparse-result stop condition (`degraded_sparse`):** Mock `4` relevant postings remaining after `retry_count == 2` -> routes to `degraded_sparse` (`overall_confidence="LOW"`, partial extraction/stats run).
9. **Essential user constraint blocks forbidden expansions (Example 5):**
   - `lock_location=True` during Stage 2 prevents changing `location_filter` while permitting unlocked `parent_discipline_query`; `lock_exact_tech_or_role=True` prevents changing `primary_query` while permitting unlocked `expanded_location`.
   - When both `lock_location=True` and `lock_exact_tech_or_role=True` (or all unlocked options are already in `executed_query_signatures`), `select_next_broadening_step` returns `None` without incrementing `retry_count` or calling Adzuna.
10. **Duplicate query guard:** Candidate broadening step matching `executed_query_signatures` is skipped so quota is never wasted re-fetching the exact same search.

---

## 10. Open Decisions & Confirmed Baseline Summary

### 10.1 Confirmed Decisions (From Existing Specifications & Approved Policy)
- Hard maximum of **2 broadening retries** (`FR-12`).
- Deduplication (`FR-09`) and relevance filtering (`FR-10`) must execute **before** sufficiency evaluation (`FR-11`).
- Adzuna `api_total_count` is never treated as analysed posting volume (`PRD` §9.3 #6).
- `raw_retrieval_batches` accumulates idempotently by `retrieval_key` so cross-retry overlaps are counted accurately in `duplicates_removed_count` (`STATE_SCHEMA` §4.2).
- `degraded_sparse` (`>0`) vs. `degraded_zero` (`0`) both enforce `LOW` confidence (`CONFIDENCE_THRESHOLDS` §4.8) and follow `HIRING_OUTLOOK_RULES.md` §7.
- **Single-page fetch policy per attempt (`Decision D-04 — RESOLVED: User approved, Option A`):** `SearchPlan.target_posting_count=50` and `SearchPlan.results_per_page=50` with a strict maximum of **`1` page per retrieval attempt** and **no automatic pagination**; additional retrieval occurs only through explicitly bounded search broadening (max 2 retries) to protect Adzuna quota (`~22` remaining calls).
- **Broadening hierarchy, synonym strategy & constraint parsing (`Decision D-09 — RESOLVED: User approved, Option A`):** Canonical purely deterministic implementation with **no Gemini fallback** and **no speculative location or role expansion**:
  - `LOCATION_EXPANSION_HIERARCHY`: curated city/metro-to-region expansions strictly within the same `country_code`.
  - `SAFE_ROLE_SYNONYMS`: curated safe role synonyms for `Retry 1`.
  - `PARENT_DISCIPLINE_MAP`: curated same-discipline parent-role mappings for `Retry 2`.
  - `EssentialConstraints`: deterministic constraint extraction and preservation across filtering and broadening.
  - **Rationale & trade-offs:** Eliminates extra LLM latency/quota during broadening retries and preserves 100% deterministic offline testability; unlisted niche titles or smaller locations halt early cleanly rather than risking speculative broadening.

### 10.2 Pending Calibration / Open Work
1. **Sufficiency floor calibration (`SUFFICIENCY_MIN_POSTINGS = 10` vs. higher):** Proposed `10` aligns with `CONFIDENCE_THRESHOLDS.md`'s `MEDIUM` floor and the ~22-call Adzuna budget; remains subject to optional post-run calibration after initial live validation if higher sample minimums (e.g., `15`–`20`) are desired and quota permits.
2. **Curated map coverage expansion (operational maintenance under `D-09 Option A`):** Additional verified city/synonym entries may be added to the static lookup tables over time based on observed sample markets without altering the deterministic architecture.
