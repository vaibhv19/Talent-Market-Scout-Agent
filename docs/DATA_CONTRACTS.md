# Pydantic v2 Data Contracts Specification: Talent Market Scout Agent

| Document Metadata | Value |
| --- | --- |
| **Product Name** | Talent Market Scout Agent |
| **Organization** | Joveo (AI Enablement Intern Technical Assessment) |
| **Document Path** | `docs/DATA_CONTRACTS.md` |
| **Authoritative Sources** | `docs/PRD.md`, `docs/REQUIREMENTS_TRACEABILITY.md`, `docs/TECH_STACK.md`, `docs/APP_FLOW.md`, `docs/ARCHITECTURE.md`, `docs/STATE_SCHEMA.md` |
| **Target Branch** | `develop` |
| **Planned Target Package** | `src/talent_scout/schemas/` *(future implementation)* |
| **Status** | Draft — Proposed Design (Pre-Implementation Baseline) |
| **Last Updated** | 2026-12-13 |

> **Scope & Status Disclaimer:** This document specifies the **proposed Pydantic v2 (`pydantic==2.14.4`) data contracts** for the Talent Market Scout Agent. As of this writing, `src/talent_scout/schemas/` contains only an empty `__init__.py`; no Python models are implemented yet. All contracts are aligned with `docs/STATE_SCHEMA.md` and `docs/PRD.md`. Unresolved quantitative thresholds and calibration rules remain explicitly marked **Decision pending**.

---

## 1. Contract Architecture & Design Principles

1. **Pydantic v2 Validation at All Boundaries (`NFR-10`, `TECH_STACK` §2.1):** Every structured input, LLM structured output (`.with_structured_output(..., include_raw=True)`), external job-posting normalization, deterministic analytics summary, and final brief uses explicit Pydantic v2 `BaseModel` definitions (`model_validate`, `model_dump`, `model_dump_json`).
2. **No Duplication of Graph Execution State:** Workflow control fields (`retry_count`, `api_requests_made`, `pages_fetched`, `run_status`, `current_stage`, `is_fatal_error`, `degraded_mode`) remain owned by `AgentState` (`docs/STATE_SCHEMA.md`), not duplicated inside domain payload contracts unless explicitly required inside Section `H` (`RunNotes`) of the final deliverable brief.
3. **Deterministic Analytics Separated from LLM Synthesis (`NFR-02`):** `DemandStats`, `CompensationStats`, `NormalizedSkillFrequency`, and `ConfidenceFactors` are computed strictly by Python services and passed into `TalentMarketBrief` without LLM arithmetic.
4. **Missing Data Integrity (`PRD` §9.3):** Unavailable Adzuna fields (missing salaries, employer names, contract types, truncated descriptions) are preserved as `None` or explicitly flagged; missing compensation is never interpolated or fabricated.
5. **Zero Secrets in Contracts (`NFR-04`):** API keys (`ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, `GEMINI_API_KEY`) and `thread_id` runtime config never appear in any Pydantic contract.

---

## 2. Core Data Contracts (Proposed)

### A. Request and Intake (`HiringRequest`)

**Purpose:** Represents the **external input/domain request contract** submitted by the CSM (`PRD` §4.1, `FR-01`), optionally capturing resolved/effective role and location values without duplicating mutable HITL workflow state.

| Field | Type | Required / Optional | Default | Validation Rules |
| --- | --- | --- | --- | --- |
| `role` | `str` | Required | — | Non-empty stripped string (`min_length=1`); original user-requested occupation. |
| `location` | `str` | Required | — | Non-empty stripped string (`min_length=1`); original geographic market input. |
| `seniority` | `str \| None` | Optional | `None` | Stripped if present; normalized `""` coerced to `None`. |
| `work_mode` | `Literal["remote", "hybrid", "on-site"] \| None` | Optional | `None` | Case-insensitive normalization to canonical literals if provided; `None` if unspecified. |
| `currency` | `str \| None` | Optional | `None` | Uppercase 3-letter ISO currency code (e.g., `"INR"`, `"USD"`) when specified; `None` if omitted. |
| `additional_requirements` | `str \| None` | Optional | `None` | Optional free-text hiring context (`max_length` bounded reasonably, e.g., `2000` **Proposed**). |
| `effective_role` | `str \| None` | Optional | `None` | Resolved/clarified role snapshot derived after clarity evaluation or `Command(resume=...)` (equals `role` when clear). |
| `effective_location` | `str \| None` | Optional | `None` | Resolved/clarified location snapshot derived after clarity evaluation or `Command(resume=...)` (equals `location` when clear). |

**Separation from `AgentState` and `ClarityAssessment` (Single Source of Truth):**
- **External domain contract (`HiringRequest`):** Validates user input at intake via a thin intake adapter (`HiringRequest -> AgentState` fields `raw_request`, `role`, `location`, `seniority`, `work_mode`, `currency`, `additional_requirements`, and initial `effective_role`/`effective_location`).
- **Clarity structured-output contract (`ClarityAssessment`, Proposed):** LLM output model (`is_clear: bool`, `rationale: str`, `questions: list[str]` constrained to `1..3` items when `is_clear=False`) produced by `clarity_evaluator`.
- **Mutable execution state (`AgentState` in `STATE_SCHEMA.md`):** Sole authoritative owner of `clarification_questions`, `clarification_answers`, `clarification_round_count`, and `clarification_assumptions` during HITL execution. Those fields are intentionally excluded from `HiringRequest` to avoid two competing sources of truth.

---

### B. Search Planning (`SearchPlan`)

**Purpose:** Represents the structured Adzuna retrieval strategy produced by `search_planner` (`FR-05`), optionally edited by the CSM in `search_approval` (`FR-25`), and updated by `search_broadener` across at most two retries (`FR-12`).

| Field | Type | Required / Optional | Default | Validation Rules |
| --- | --- | --- | --- | --- |
| `primary_query` | `str` | Required | — | Non-empty stripped search phrase (`what` parameter baseline). |
| `title_variants` | `list[str]` | Optional | `[]` | Non-empty unique stripped title strings used across searches/broadening. |
| `country_code` | `str` | Required | — | Lowercase 2-letter Adzuna country code (e.g., `"in"`, `"us"`, `"gb"`), validated against supported endpoints (`Decision pending` mapping table, `PRD` §16.6). |
| `location_filter` | `str` | Required | — | Non-empty normalized `where` location string (e.g., `"Bangalore"`, `"Austin, TX"`). |
| `max_days_old` | `int \| None` | Optional | `None` | Positive integer (`ge=1`) when date filtering is applied (`FR-05`); `None` if unrestricted. |
| `target_posting_count` | `int` | Required | `50` | Positive integer (`1 <= target_posting_count <= 50` under `Decision D-04 — RESOLVED: User approved Option A`, single-page retrieval cap protecting Adzuna quota; no automatic multi-page pagination). |
| `results_per_page` | `int` | Required | `50` | Integer `1..50` (Adzuna single-page retrieval max `1` page per attempt under `D-04`). |
| `work_mode_filter` | `Literal["remote", "hybrid", "on-site"] \| None` | Optional | `None` | Carried from `HiringRequest` for post-retrieval relevance filtering or query terms. |
| `seniority_filter` | `str \| None` | Optional | `None` | Carried from `HiringRequest` for title/relevance matching. |
| `broadening_attempt` | `int` | Required | `0` | Read-only provenance snapshot (`0 <= broadening_attempt <= 2`) copied from `AgentState.retry_count`; **not** an independent counter. |
| `broadening_strategy` | `str \| None` | Optional | `None` | Describes the relaxation applied when `broadening_attempt > 0` (exact strategy order **Decision pending**, `PRD` §16.3). |

**Broadening Counter Ownership:** `AgentState.retry_count` (`STATE_SCHEMA` §2.6) is the **sole authoritative counter** governing graph conditional routing and enforcing the maximum of two broadening retries (`FR-12`). Whenever `search_planner` (`retry_count=0`) or `search_broadener` (`retry_count=1` or `2`) emits an updated `SearchPlan`, it must set `search_plan.broadening_attempt = state["retry_count"]` in the same state transition (and pre-retrieval validation asserts equality) so the snapshot and authoritative state counter cannot diverge silently.

---

### C. Job Posting (`PostingRecord`)

**Purpose:** Normalizes raw Adzuna job records (`scripts/probe_adzuna.py` fields) into a strongly typed domain object (`FR-06`–`FR-10`). Missing source fields stay `None`; predicted salaries are explicitly flagged.

| Field | Type | Required / Optional | Default | Validation Rules |
| --- | --- | --- | --- | --- |
| `posting_id` | `str` | Required | — | Non-empty Adzuna `id` coerced to `str` (`min_length=1`). |
| `source` | `Literal["adzuna"]` | Optional (defaulted) | `"adzuna"` | Fixed attribution identifying Adzuna as the source provider; defaults to `"adzuna"` when omitted from raw Adzuna payloads. |
| `retrieval_key` | `str \| None` | Optional | `None` | Deterministic provenance tag (e.g., attempt/query/page) linking back to `raw_retrieval_batches` (`STATE_SCHEMA` §2.5). |
| `title` | `str` | Required | — | Non-empty stripped job title (`min_length=1`). |
| `company` | `str \| None` | Optional | `None` | Extracted from Adzuna `company.display_name`; `None` if missing or empty string. |
| `location_display` | `str \| None` | Optional | `None` | Extracted from `location.display_name`; `None` if missing. |
| `location_area` | `list[str]` | Optional | `[]` | Extracted from `location.area` hierarchy (e.g., `["India", "Karnataka", "Bangalore"]`). |
| `description` | `str` | Optional | `""` | Stripped posting text/snippet (often capped at `~500` chars in probes). |
| `description_truncated` | `bool` | Required | `False` | `True` when snippet ends with `"..."`, `"…"`, or `"[...]"` (`probe_adzuna.py` heuristic). |
| `contract_type` | `str \| None` | Optional | `None` | E.g., `"permanent"`, `"contract"`; observed missing in `94%` of baseline probes. |
| `contract_time` | `str \| None` | Optional | `None` | E.g., `"full_time"`, `"part_time"`; observed missing in `14%`–`48%` of probes. |
| `work_mode` | `Literal["remote", "hybrid", "on-site"] \| None` | Optional | `None` | Optional derived/available work-mode metadata if explicitly evidenced in posting text/fields; `None` if unknown. |
| `category_label` | `str \| None` | Optional | `None` | Extracted from Adzuna `category.label`. |
| `salary_min` | `float \| None` | Optional | `None` | Non-negative float (`ge=0`) when present; `None` if absent (never invented). |
| `salary_max` | `float \| None` | Optional | `None` | Non-negative float (`ge=0`); validated `salary_max >= salary_min` when both are non-`None`. |
| `salary_is_predicted` | `bool \| None` | Optional | `None` | Preserves raw Adzuna classification (`"1"` -> `True`, `"0"` -> `False`); remains `None` when missing/unrecognized so missing classification is **never** silently treated as employer-disclosed (`False`). |
| `salary_currency` | `str \| None` | Optional | `None` | Explicitly supplied 3-letter ISO currency code from the source record; remains `None` when omitted by Adzuna (never silently filled with inferred currency). |
| `inferred_currency` | `str \| None` | Optional | `None` | Currency inferred from Adzuna country endpoint (e.g., `"in"` -> `"INR"`, `"us"` -> `"USD"`) when `salary_currency` is `None`; kept strictly distinct from source-explicit `salary_currency` (`Decision pending` currency policy, `PRD` §16.5). |
| `salary_period` | `Literal["hourly", "daily", "weekly", "monthly", "annual", "unknown"]` | Required | `"unknown"` | Pay period from explicit source evidence or approved normalization rules (`Decision D-01 — RESOLVED: User approved`); supports all six values (`"annual"` canonical, not `"yearly"`) aligned with `NORMALIZATION_RULES.md` §2.3 and defaults strictly to `"unknown"` when absent or unverified so missing period data never poses as `"annual"`. |
| `redirect_url` | `str \| None` | Optional | `None` | Validated HTTP/HTTPS URL string (`redirect_url` from Adzuna) for evidence citations. |
| `created_at` | `datetime \| None` | Optional | `None` | Parsed UTC ISO-8601 datetime from Adzuna `created`; `None` if unparseable. |

---

### D. Skill Extraction (`PostingSkillExtraction`)

**Purpose:** Represents structured LLM skill extraction output for **one** posting (`FR-14`), guaranteeing a 1:1 mapping per `posting_id` so the downstream deterministic service counts each normalized skill at most once per posting (`FR-15`).

| Field | Type | Required / Optional | Default | Validation Rules |
| --- | --- | --- | --- | --- |
| `posting_id` | `str` | Required | — | Non-empty ID matching `PostingRecord.posting_id` (enforces one record per posting). |
| `raw_skills` | `list[str]` | Required | `[]` | Unique stripped skill names extracted directly from the posting description/title (deduplicated per posting). |
| `extraction_status` | `Literal["ok", "partial", "empty_description", "failed"]` | Required | `"ok"` | Tracks whether extraction succeeded, was limited by missing/short text, or degraded (`FR-23`). |
| `extraction_warning` | `str \| None` | Optional | `None` | Optional warning (e.g., snippet truncated or fallback used); `None` when clean. |

*(Supporting LLM batch wrapper: **`BatchSkillExtraction` (Proposed)** holding `items: list[PostingSkillExtraction]` for `<=200` and `>200` batched `.with_structured_output(...)` calls.)*

---

### E. Analytics Models (`DemandStats`, `CompensationStats`, and Supporting Models)

All analytics models are **100% deterministic Python outputs** (`NFR-02`). LLM nodes read these models; they never compute or alter them.

#### 1. `EmployerCount` (Supporting)
| Field | Type | Required / Optional | Default | Validation Rules |
| --- | --- | --- | --- | --- |
| `employer` | `str` | Required | — | Non-empty normalized company display name. |
| `posting_count` | `int` | Required | — | Integer `ge=1`. |
| `share_pct` | `float` | Required | — | Float `0.0 <= share_pct <= 100.0`. |

#### 2. `DemandStats`
| Field | Type | Required / Optional | Default | Validation Rules |
| --- | --- | --- | --- | --- |
| `api_total_count` | `int \| None` | Optional | `None` | Raw Adzuna `count` context (`ge=0`), kept strictly separate from `analysed_postings_count` (`PRD` §9.3). |
| `raw_retrieved_count` | `int` | Required | `0` | Integer `ge=0`; total records before deduplication. |
| `duplicates_removed_count` | `int` | Required | `0` | Integer `ge=0`. |
| `irrelevant_removed_count` | `int` | Required | `0` | Integer `ge=0`. |
| `analysed_postings_count` | `int` | Required | `0` | Integer `ge=0`; equals `len(filtered_postings)` (`0` in zero-posting degraded path). |
| `oldest_posting_at` | `datetime \| None` | Optional | `None` | Earliest `created_at` among analysed postings; `None` if `analysed_postings_count == 0` or no parseable dates. |
| `newest_posting_at` | `datetime \| None` | Optional | `None` | Latest `created_at` among analysed postings; `None` if unavailable. |
| `recent_postings_share_pct` | `float \| None` | Optional | `None` | Share (`0.0`–`100.0`) within recency window; `None` when `0` postings or window **Decision pending**. |
| `top_employers` | `list[EmployerCount]` | Required | `[]` | Ranked descending by `posting_count`; empty `[]` in `0`-posting mode. |
| `missing_company_count` | `int` | Required | `0` | Integer `ge=0`; postings lacking a company name. |

#### 3. `CompensationStats`
| Field | Type | Required / Optional | Default | Validation Rules |
| --- | --- | --- | --- | --- |
| `reporting_currency` | `str \| None` | Optional | `None` | Consistent 3-letter currency code (e.g., `"INR"`, `"USD"`), or `None` when unavailable/`0` postings. |
| `salary_period` | `Literal["annual", "monthly", "hourly", "unknown"]` | Required | `"unknown"` | Consistent period across reported compensation figures (`PRD` §5C), or `"unknown"` when unverified / `0` postings. |
| `total_postings_analysed` | `int` | Required | `0` | Integer `ge=0`; equals `len(filtered_postings)`. |
| `salary_available_count` | `int` | Required | `0` | Number of analysed postings with valid numeric salary data (`salary_min is not None or salary_max is not None`, `<= total_postings_analysed`). |
| `disclosed_salary_count` | `int` | Required | `0` | Number of analysed postings with valid numeric salary data **and** `salary_is_predicted is False`. |
| `predicted_salary_count` | `int` | Required | `0` | Number of analysed postings with valid numeric salary data **and** `salary_is_predicted is True`. |
| `unknown_classification_salary_count` | `int` | Required | `0` | Number of analysed postings with valid numeric salary data where `salary_is_predicted is None`; kept isolated so unknown classifications never contaminate `disclosed_salary_count` or `predicted_salary_count`. |
| `unknown_period_excluded_count` | `int` | Required | `0` | Number of salary-bearing postings excluded from verified period benchmarks because `salary_period == "unknown"`. |
| `disclosure_pct` | `float` | Required | `0.0` | `(disclosed_salary_count / total_postings_analysed) * 100.0`, or `0.0` when `total_postings_analysed == 0` (division-by-zero safe). |
| `predicted_share_pct` | `float` | Required | `0.0` | `(predicted_salary_count / total_postings_analysed) * 100.0`, or `0.0` when `total_postings_analysed == 0` (division-by-zero safe). |
| `median_salary` | `float \| None` | Optional | `None` | Median (`ge=0`) over verified closed-range (`D-05`) employer-disclosed (`D-10`) compensation sample via pure-Python linear interpolation (`D-06`); `None` when `0` eligible salaries (never fabricated). |
| `p25_salary` | `float \| None` | Optional | `None` | 25th percentile (`ge=0`, `<= median_salary` when both present) computed over the same eligible closed-range disclosed sample via pure-Python linear interpolation (`D-06`); `None` if unavailable. |
| `p75_salary` | `float \| None` | Optional | `None` | 75th percentile (`ge=0`, `>= median_salary` when both present) computed over the same eligible closed-range disclosed sample via pure-Python linear interpolation (`D-06`); `None` if unavailable. |
| `salary_basis_note` | `str` | Required | — | Explains exact sample scope: closed-range verified employer-disclosed only (`D-05`, `D-10` Resolved), pure-Python linear interpolation (`D-06` Resolved), currency inference vs. explicit source currency, and counts excluded for single-bound, predicted, unknown-classification, unknown-period, or currency mismatch (or `"Insufficient disclosed salary data"`). |

**Compensation Calculation & Integrity Rules (`D-05`, `D-06`, `D-10` — RESOLVED: User approved):**
- **Zero-posting guard:** When `total_postings_analysed == 0`, `disclosure_pct = 0.0`, `predicted_share_pct = 0.0`, and `median_salary`, `p25_salary`, and `p75_salary` remain `None` without division by zero.
- **Closed salary ranges only (`D-05` Resolved):** Primary compensation statistics (`median_salary`, `p25_salary`, `p75_salary`, and IQR) require **both** `salary_min` and `salary_max` to be present and valid (`> 0`, finite, `salary_max >= salary_min`). Single-bound records (`salary_min` only or `salary_max` only) and records lacking both bounds are **retained faithfully in the posting dataset** (`PostingRecord`) for completeness/auditing, **never** have missing bounds fabricated or single bounds treated as point estimates, and are **excluded** from median/P25/P75/IQR calculations.
- **Pure-Python linear interpolation (`D-06` Resolved):** `p25_salary`, `median_salary`, and `p75_salary` are computed deterministically using pure-Python linear interpolation (`pos = (n - 1) * (pct / 100.0)` over ascending sorted values; $n=0 \implies \text{None}$, $n=1 \implies x_1$; no NumPy or Pandas added solely for percentiles).
- **Unknown metadata & period exclusion:** Postings with `salary_is_predicted is None` never enter `disclosed_salary_count` or `predicted_salary_count`; postings with `salary_period == "unknown"` cannot enter verified normalized benchmarks.
- **Predicted salary exclusion policy (`D-10` Resolved):** Predicted salaries (`salary_is_predicted=True`) **must remain excluded** from primary `median_salary`, `p25_salary`, `p75_salary`, and IQR calculations and must never be combined with employer-disclosed salaries into one compensation distribution. Predicted counts/coverage (`predicted_salary_count`, `predicted_share_pct`) are retained and reported separately for auditing, with explicit labelling mandatory if predicted figures are ever surfaced separately in the future.

#### 4. `NormalizedSkillFrequency` (Supporting)
| Field | Type | Required / Optional | Default | Validation Rules |
| --- | --- | --- | --- | --- |
| `skill_name` | `str` | Required | — | Canonical normalized skill label (e.g., `"Power BI"`). |
| `merged_variants` | `list[str]` | Optional | `[]` | Raw spelling/casing variants merged into `skill_name` (`FR-15`). |
| `posting_count` | `int` | Required | — | Integer `ge=1` (counted at most once per posting). |
| `posting_share_pct` | `float` | Required | — | Float `0.0 < posting_share_pct <= 100.0`. |

#### 5. `ConfidenceFactors` (Supporting)
| Field | Type | Required / Optional | Default | Validation Rules |
| --- | --- | --- | --- | --- |
| `evidence_quantity` | `int` | Required | `0` | Integer `ge=0` (analysed unique postings). |
| `salary_disclosure_pct` | `float` | Required | `0.0` | Float `0.0`–`100.0`. |
| `description_truncated_pct` | `float` | Required | `0.0` | Float `0.0`–`100.0`. |
| `consistency_note` | `str` | Required | — | Deterministic summary of dispersion/agreement across postings (`CONFIDENCE_THRESHOLDS.md` §2C, `Decision D-12 — RESOLVED: User approved`). |
| `recommended_baseline_confidence` | `Literal["HIGH", "MEDIUM", "LOW"]` | Required | `"LOW"` | Deterministic floor/baseline (`"LOW"` when `degraded_mode=True`). |

---

### F. Final Talent Market Brief (`TalentMarketBrief`)

**Purpose:** Canonical top-level output contract (`FR-20`, `PRD` §5) enforcing all eight sections (`A`–`H`), evidence traceability, Joveo's classifications, Adzuna attribution, and transparent degraded-mode reporting.

#### Supporting Brief Sub-Models
- **`EvidenceReference`:** `posting_id: str`, `title: str`, `company: str | None = None`, `redirect_url: str | None = None`.
- **`MarketInsight` (Section E item):**
  - `finding: str` (`min_length=1`)
  - `confidence: Literal["HIGH", "MEDIUM", "LOW"]`
  - `supporting_postings_count: int` (`ge=0`)
  - `evidence_references: list[EvidenceReference]` (model validator: must be non-empty when `supporting_postings_count > 0`; may be `[]` only in zero-posting degraded mode).
- **`HiringRecommendations` (Section F — `Decision D-14 — RESOLVED: User approved`):**
  - `suggested_job_title: str` (`min_length=1`; primary title uses clarified `effective_role`; observed recurring equivalent titles may appear as supporting context without silently altering requested role, specialization, or seniority; preserves single scalar `str` field).
  - `recommended_salary_band: str` (requires minimum **`3`** eligible, employer-disclosed, closed-range salary records in consistent currency & normalized period with valid quartiles excluding predicted/unknown classifications per `D-05` & `D-10`; below `3`, returns exact **`"Insufficient disclosed salary data"`**; at least `3` formats `P25–P75`, transparently reporting equal bounds if `P25 == P75` without fabricating a wider band).
  - `skills_to_emphasize: list[str]` (`max_length=5`; ranked descending by `posting_count` strictly from normalized technical `TalentMarketBrief.skills` excluding soft skills per `D-03`, never invented; `[]` allowed in `degraded_zero`).
- **`SearchExpansion` (Section H item):**
  - `attempt: int` (`0 <= attempt <= 2`; `0` for initial search, `1..2` for broadening retries per `FR-12`)
  - `query: str` (`min_length=1`)
  - `location_filter: str` (`min_length=1`)
  - `strategy: str | None = None` (broadening adjustment applied when `attempt > 0`)
  - `reason: str | None = None` (trigger for broadening, e.g., insufficient or zero postings)
  - `results_returned: int` (`ge=0`; raw records returned by that search attempt)
- **`RunNotes` (Section H):**
  - `questions_asked: list[str]` (empty `[]` if none)
  - `user_answers: dict[str, str]` (`{}` if none)
  - `postings_analysed_summary: str` / funnel counts (`api_total_count`, `raw_retrieved_count`, `duplicates_removed_count`, `irrelevant_removed_count`, `analysed_postings_count`)
  - `search_expansions: list[SearchExpansion]` (strongly typed search queries & up to 2 broadening attempts)
  - `assumptions: list[str]` (currency/period, country mapping, vague-answer defaults, applied preferences)
  - `data_limitations: list[str]` (truncation %, missing/predicted salary caveats, sparse/zero-result notes)
  - `data_source_attribution: str` (explicitly cites Adzuna Jobs API as primary source and preserves posting `redirect_url` references)

#### Top-Level `TalentMarketBrief` Fields
| Field | PRD Section | Type | Required / Optional | Default | Validation Rules |
| --- | --- | --- | --- | --- | --- |
| `role` | Header | `str` | Required | — | Clarified/target role analysed. |
| `location` | Header | `str` | Required | — | Clarified/target location analysed. |
| `generated_at` | Header | `datetime` | Required | — | UTC ISO-8601 timestamp. |
| `analysis_mode` | Metadata | `Literal["normal", "degraded_sparse", "degraded_zero"]` | Required | — | Distinguishes normal vs. degraded sparse/zero runs. |
| `overall_confidence` | Metadata | `Literal["HIGH", "MEDIUM", "LOW"]` | Required | — | Must be `"LOW"` when `analysis_mode != "normal"`. |
| `summary` | **A. Summary** | `str` | Required | — | Concise 2–3 sentence executive market summary (`min_length=1`). |
| `demand_and_volume` | **B. Demand and Volume** | `DemandStats` | Required | — | Deterministic demand statistics (`analysed_postings_count=0` in `degraded_zero`). |
| `compensation` | **C. Compensation** | `CompensationStats` | Required | — | Deterministic salary stats (`median_salary=None` when missing/zero). |
| `skills` | **D. Skills** | `list[NormalizedSkillFrequency]` | Required | `[]` | Ranked normalized **technical/domain** skills (counted `<= 1` per posting; `[]` in `degraded_zero`). Generic soft skills must **never** enter this primary ranking (`Decision D-03 Option A`). |
| `soft_skills` | **D. Skills (Soft-Skill Bucket)** | `list[NormalizedSkillFrequency]` | Optional | `[]` | Separate persisted bucket (`Decision D-03 Option A — Resolved`) of normalized generic soft skills (e.g., Communication, Teamwork, Problem Solving, Analytical Skills, Time Management, Leadership), counted `<= 1` per posting (`[]` when absent or in `degraded_zero`). Kept strictly separate from technical `skills`. |
| `insights` | **E. Insights** | `list[MarketInsight]` | Required | — | Non-empty (`min_length=1`); in `degraded_zero`, holds a `LOW`-confidence zero-results advisory with `supporting_postings_count=0`. |
| `recommendations` | **F. Recommendations** | `HiringRecommendations` | Required | — | Suggested title, salary band (or insufficient-data note), and JD skills. |
| `hiring_outlook` | **G. Hiring Outlook** | `Literal["FAVOURABLE", "COMPETITIVE", "HARD TO FILL"]` | Required | — | Exact Joveo classification literal (`PRD` §11). |
| `hiring_outlook_justification` | **G. Hiring Outlook** | `str` | Required | — | Non-empty single-line justification grounded in evidence. |
| `run_notes` | **H. Run Notes** | `RunNotes` | Required | — | Full audit trail, funnel counts, assumptions, limitations, and Adzuna attribution. |

---

## 3. Validation and Serialization Rules

- **Pydantic v2 Behavior:** Contracts use `ConfigDict(str_strip_whitespace=True, extra="ignore")` on external API ingestion (`PostingRecord`) so unexpected Adzuna keys (`__CLASS__`, `adref`, `latitude`) do not break validation, while using `extra="forbid"` (**Proposed**) on internal LLM structured-output contracts (`SearchPlan`, `BatchSkillExtraction`, `TalentMarketBrief`) to reject hallucinated keys.
- **Required vs. Optional Fields:** Required domain identifiers (`role`, `location`, `posting_id`, `title`, `hiring_outlook`) raise `ValidationError` if empty or missing. Sparse/optional attributes (`company`, `salary_min`, `salary_max`, `contract_type`, `median_salary`, `p25_salary`, `p75_salary`) default to `None`.
- **Numeric Boundaries & Ranges:**
  - Counts (`analysed_postings_count`, `duplicates_removed_count`, `supporting_postings_count`, `broadening_attempt`): `ge=0`; `broadening_attempt <= 2` (`FR-12`).
  - Percentages (`disclosure_pct`, `predicted_share_pct`, `share_pct`, `description_truncated_pct`): `0.0 <= x <= 100.0`.
  - Salaries (`salary_min`, `salary_max`, `median_salary`, `p25_salary`, `p75_salary`): `ge=0.0`, with cross-field check `p25 <= median <= p75` and `salary_min <= salary_max` when non-`None`.
  - Recommendations (`Decision D-14`): `len(skills_to_emphasize) <= 5` (technical `TalentMarketBrief.skills` only, sorted descending by frequency); `recommended_salary_band == "Insufficient disclosed salary data"` whenever `< 3` eligible closed-range disclosed salary records exist.
  - Clarification questions: `1 <= len(questions) <= 3` whenever clarification is triggered (`FR-03`).
  - Phase 6 confidence & outlook thresholds follow approved baselines `D-12` (`CONFIDENCE_THRESHOLDS.md`) and `D-13` (`HIRING_OUTLOOK_RULES.md`); unresolved downstream items (`D-07`, `D-08`, `D-11`) remain deferred.
- **Enum / Literal Values:** `overall_confidence` and `MarketInsight.confidence` accept strictly `"HIGH" | "MEDIUM" | "LOW"`. `hiring_outlook` accepts strictly `"FAVOURABLE" | "COMPETITIVE" | "HARD TO FILL"`.
- **Date & Timestamp Formats:** All timestamps (`created_at`, `oldest_posting_at`, `newest_posting_at`, `generated_at`) use timezone-aware UTC ISO-8601 `datetime` objects (normalizing trailing `"Z"` to `"+00:00"` during parsing, matching `probe_adzuna.py`).
- **Missing Salary & Incomplete Adzuna Records:** Records missing `salary_min`/`salary_max` pass `PostingRecord` validation with `None` values, `salary_period` defaults to `"unknown"` when period is unverified, and missing `salary_is_predicted` stays `None` (never silently converted to `False`). Unknown salary metadata cannot enter verified compensation benchmarks (`median_salary`, `p25_salary`, `p75_salary`, `disclosed_salary_count`). Records missing critical identifiers (`id` or `title`) are skipped with a logged warning rather than crashing the batch.
- **Technical vs. Soft-Skill Separation (`Decision D-03 Option A`):** Generic soft skills (`soft_skills: list[NormalizedSkillFrequency] = []`) default to `[]`, reuse `NormalizedSkillFrequency`, and must never enter `TalentMarketBrief.skills` (primary technical skill rankings) or Section `F` technical skill recommendations.
- **JSON Serialization:** `TalentMarketBrief.model_dump_json(indent=2)` produces UTF-8 JSON with ISO-8601 timestamps and deterministic numeric values, consumed by `report_renderer` (`FR-21`).
- **Validation Failures & Handling:** On LLM `.with_structured_output(..., include_raw=True)` failures (`parsing_error` or `ValidationError`), `services/llm.py` catches errors cleanly (`FR-23`), optionally runs bounded repair/retry (`FR-27`, Recommended; retry count **Decision pending**), and falls back to degraded schema-compliant output (`NFR-09`) or clean redacted error state (`NFR-04`).

---

## 4. Contract Relationships & Mapping to `STATE_SCHEMA.md`

```mermaid
flowchart LR
    HR["HiringRequest (External Input + Effective Scope)"] -->|"Adapter"| STATE["AgentState (Clarification Q&As, retry_count)"]
    HR --> SP["SearchPlan (broadening_attempt = state.retry_count)"]
    SP --> PR["PostingRecord (Raw Adzuna Preserved + Inferred Currency Flagged)"]
    PR --> PSE["PostingSkillExtraction (1 Record per Posting ID)"]
    PR --> DS["DemandStats (Deterministic Volume & Employers)"]
    PR --> CS["CompensationStats (Disclosed vs Predicted vs Unknown)"]
    PSE --> NSF["NormalizedSkillFrequency (Once per Posting)"]
    PR --> CF["ConfidenceFactors (Quantity, Coverage, Consistency)"]
    DS --> TMB["TalentMarketBrief (Sections A-H: JSON & Markdown)"]
    CS --> TMB
    NSF --> TMB
    CF --> TMB
    STATE -. "Questions, Answers & Run Funnel" .-> TMB
    SP -. "Search Expansions" .-> TMB
    PR -. "Evidence References" .-> TMB
```

### Mapping to `docs/STATE_SCHEMA.md` Fields
| Data Contract (`DATA_CONTRACTS.md`) | Mapped `AgentState` Field(s) (`STATE_SCHEMA.md`) |
| --- | --- |
| `HiringRequest` | `raw_request`, `role`, `location`, `seniority`, `work_mode`, `currency`, `additional_requirements`, `effective_role`, `effective_location` *(adapter populates `AgentState`; Q&As live in `AgentState.clarification_questions` / `clarification_answers`)* |
| `ClarityAssessment` *(LLM structured output)* | `is_request_clear`, `clarity_rationale`, `clarification_questions` |
| `SearchPlan` | `search_plan` *(`SearchPlan.broadening_attempt` mirrors `AgentState.retry_count`)* |
| `PostingRecord` | `raw_retrieval_batches` (`dict[str, list[PostingRecord]]`), `raw_postings`, `deduped_postings`, `filtered_postings` |
| `PostingSkillExtraction` | `extracted_posting_skills` (`list[PostingSkillExtraction]`) |
| `DemandStats` | `demand_stats` |
| `CompensationStats` | `compensation_stats` |
| `NormalizedSkillFrequency` | `normalized_skill_counts` *(primary technical skills)*, `normalized_soft_skill_counts` *(separate soft-skill bucket -> `TalentMarketBrief.soft_skills`)*, and `skill_variant_merges` |
| `ConfidenceFactors` | `confidence_factors` *(supporting `overall_confidence`)* |
| `TalentMarketBrief` | `market_brief` *(rendered to `brief_json` and `brief_markdown`)* |

---

## 5. Illustrative Examples

> **Illustrative Notice:** All examples below are **illustrative synthetic shapes** demonstrating contract structure and validation semantics. They do **not** represent live API calls or newly measured market findings.

### 5.1 Complete `HiringRequest`
```json
{
  "role": "Data Analyst",
  "location": "Bangalore",
  "seniority": "Mid-level",
  "work_mode": null,
  "currency": "INR",
  "additional_requirements": "Focus on BI and SQL reporting",
  "effective_role": "Data Analyst",
  "effective_location": "Bangalore"
}
```

### 5.2 `SearchPlan`
```json
{
  "primary_query": "data analyst",
  "title_variants": ["Data Analyst", "Business Data Analyst"],
  "country_code": "in",
  "location_filter": "Bangalore",
  "max_days_old": 30,
  "target_posting_count": 50,
  "results_per_page": 50,
  "work_mode_filter": null,
  "seniority_filter": "Mid-level",
  "broadening_attempt": 0,
  "broadening_strategy": null
}
```

### 5.3 `PostingRecord` (With Disclosed Salary)
*(Note: In this illustrative example, `salary_currency` is `null` because Adzuna payloads typically omit an explicit currency field, while `inferred_currency` records the `"in"` endpoint default and `salary_period` illustrates an explicitly verified `"annual"` posting.)*
```json
{
  "posting_id": "example-1001",
  "source": "adzuna",
  "retrieval_key": "r0_q0_p1",
  "title": "Data Analyst",
  "company": "Example FinTech Pvt Ltd",
  "location_display": "Bangalore, Karnataka",
  "location_area": ["India", "Karnataka", "Bangalore"],
  "description": "Seeking a Data Analyst proficient in SQL, Python, and Power BI...",
  "description_truncated": true,
  "contract_type": "permanent",
  "contract_time": "full_time",
  "work_mode": null,
  "category_label": "IT Jobs",
  "salary_min": 800000.0,
  "salary_max": 1200000.0,
  "salary_is_predicted": false,
  "salary_currency": null,
  "inferred_currency": "INR",
  "salary_period": "annual",
  "redirect_url": "https://www.adzuna.in/details/example-1001",
  "created_at": "2026-12-01T09:00:00+00:00"
}
```

### 5.4 `PostingRecord` (With Missing Salary)
*(Note: With salary absent and pay classification/period unprovided, `salary_is_predicted` stays `null` and `salary_period` stays `"unknown"` rather than defaulting to `false` or `"annual"`.)*
```json
{
  "posting_id": "example-1002",
  "source": "adzuna",
  "retrieval_key": "r0_q0_p1",
  "title": "Business Data Analyst",
  "company": "Example Retail Analytics",
  "location_display": "Bangalore, Karnataka",
  "location_area": ["India", "Karnataka", "Bangalore"],
  "description": "Role involves SQL querying, dashboarding, and stakeholder reporting...",
  "description_truncated": true,
  "contract_type": null,
  "contract_time": "full_time",
  "work_mode": null,
  "category_label": "IT Jobs",
  "salary_min": null,
  "salary_max": null,
  "salary_is_predicted": null,
  "salary_currency": null,
  "inferred_currency": "INR",
  "salary_period": "unknown",
  "redirect_url": "https://www.adzuna.in/details/example-1002",
  "created_at": "2026-12-05T11:30:00+00:00"
}
```

### 5.5 `PostingSkillExtraction`
```json
{
  "posting_id": "example-1001",
  "raw_skills": ["SQL", "Python", "Power BI"],
  "extraction_status": "partial",
  "extraction_warning": "Description truncated at snippet boundary; skills later in full JD may be omitted."
}
```

### 5.6 `DemandStats` and `CompensationStats`
```json
{
  "demand_stats": {
    "api_total_count": 500,
    "raw_retrieved_count": 50,
    "duplicates_removed_count": 5,
    "irrelevant_removed_count": 3,
    "analysed_postings_count": 42,
    "oldest_posting_at": "2026-11-10T08:00:00+00:00",
    "newest_posting_at": "2026-12-12T10:00:00+00:00",
    "recent_postings_share_pct": 85.7,
    "top_employers": [
      {"employer": "Example FinTech Pvt Ltd", "posting_count": 4, "share_pct": 9.5}
    ],
    "missing_company_count": 1
  },
  "compensation_stats": {
    "reporting_currency": "INR",
    "salary_period": "annual",
    "total_postings_analysed": 42,
    "salary_available_count": 20,
    "disclosed_salary_count": 20,
    "predicted_salary_count": 0,
    "unknown_classification_salary_count": 0,
    "unknown_period_excluded_count": 0,
    "disclosure_pct": 47.62,
    "predicted_share_pct": 0.0,
    "median_salary": 1000000.0,
    "p25_salary": 800000.0,
    "p75_salary": 1350000.0,
    "salary_basis_note": "Computed strictly from 20 employer-disclosed annual INR records (currency inferred from country='in'); 22 postings omitted salary."
  }
}
```

### 5.7 Concise `TalentMarketBrief` (Sections A–H)
```json
{
  "role": "Data Analyst",
  "location": "Bangalore",
  "generated_at": "2026-12-13T03:20:00+00:00",
  "analysis_mode": "normal",
  "overall_confidence": "MEDIUM",
  "summary": "Illustrative example: Active demand for mid-level Data Analysts in Bangalore shows steady hiring across 42 unique relevant postings. Nearly half of analysed postings disclose annual INR compensation, while SQL and BI tools appear frequently despite truncated snippets.",
  "demand_and_volume": {
    "api_total_count": 500,
    "raw_retrieved_count": 50,
    "duplicates_removed_count": 5,
    "irrelevant_removed_count": 3,
    "analysed_postings_count": 42,
    "oldest_posting_at": "2026-11-10T08:00:00+00:00",
    "newest_posting_at": "2026-12-12T10:00:00+00:00",
    "recent_postings_share_pct": 85.7,
    "top_employers": [{"employer": "Example FinTech Pvt Ltd", "posting_count": 4, "share_pct": 9.5}],
    "missing_company_count": 1
  },
  "compensation": {
    "reporting_currency": "INR",
    "salary_period": "annual",
    "total_postings_analysed": 42,
    "salary_available_count": 20,
    "disclosed_salary_count": 20,
    "predicted_salary_count": 0,
    "unknown_classification_salary_count": 0,
    "unknown_period_excluded_count": 0,
    "disclosure_pct": 47.62,
    "predicted_share_pct": 0.0,
    "median_salary": 1000000.0,
    "p25_salary": 800000.0,
    "p75_salary": 1350000.0,
    "salary_basis_note": "Computed strictly from 20 employer-disclosed annual INR records (currency inferred from country='in'); 22 postings omitted salary."
  },
  "skills": [
    {"skill_name": "SQL", "merged_variants": ["sql", "SQL"], "posting_count": 30, "posting_share_pct": 71.4},
    {"skill_name": "Power BI", "merged_variants": ["PowerBI", "Power BI"], "posting_count": 18, "posting_share_pct": 42.9}
  ],
  "soft_skills": [
    {"skill_name": "Communication", "merged_variants": ["communication skills", "stakeholder comms"], "posting_count": 12, "posting_share_pct": 28.6}
  ],
  "insights": [
    {
      "finding": "SQL is the most frequently requested core skill across analysed listings.",
      "confidence": "MEDIUM",
      "supporting_postings_count": 30,
      "evidence_references": [
        {
          "posting_id": "example-1001",
          "title": "Data Analyst",
          "company": "Example FinTech Pvt Ltd",
          "redirect_url": "https://www.adzuna.in/details/example-1001"
        }
      ]
    }
  ],
  "recommendations": {
    "suggested_job_title": "Data Analyst",
    "recommended_salary_band": "INR 800,000 - 1,350,000 per year (based on middle 50% disclosed range)",
    "skills_to_emphasize": ["SQL", "Power BI", "Python"]
  },
  "hiring_outlook": "COMPETITIVE",
  "hiring_outlook_justification": "Multiple employers are competing for analysts with overlapping SQL and BI capabilities, making clear compensation bands important.",
  "run_notes": {
    "questions_asked": [],
    "user_answers": {},
    "postings_analysed_summary": "API total count: 500; fetched: 50; duplicates removed: 5; irrelevant removed: 3; analysed: 42.",
    "search_expansions": [],
    "assumptions": ["Annualized INR basis applied from explicit user currency preference."],
    "data_limitations": ["Job descriptions frequently truncated at ~500 characters; skill counts reflect snippet visibility only."],
    "data_source_attribution": "Job posting data sourced from the Adzuna Jobs API (with redirect_url references preserved)."
  }
}
```

---

## 6. Consistency Check & Open Decisions

### 6.1 Cross-Document Consistency Verification
- All six nested `(Task 19)` model types referenced in `docs/STATE_SCHEMA.md` (`SearchPlan`, `PostingRecord`, `PostingSkillExtraction`, `DemandStats`, `CompensationStats`, `TalentMarketBrief`) are defined here with matching field semantics and types, plus `HiringRequest`, `NormalizedSkillFrequency`, and `ConfidenceFactors`.
- All eight PRD brief sections (`A`–`H`) and sparse/zero-result degraded modes (`degraded_sparse`, `degraded_zero`) are supported without forcing fabricated compensation or empty-reference `ValidationError`s on zero-posting runs.
- **Pre-existing documentation note (left unmodified):** As previously noted in `ARCHITECTURE` verification, `PRD.md` §6 tags `FR-24` (Streamlit UI) as `Recommended` while `PRD.md` §15.1 Deliverable 7 mentions "Streamlit UI" under `Mandatory`; this contract layer is UI-agnostic and unaffected. Additionally, `STATE_SCHEMA.md` §2.5 lists `raw_postings` as `list[PostingRecord]` and `normalized_skill_counts` as `list[dict[str, Any]]` (which maps directly to `[m.model_dump() for m in ...]` or `list[NormalizedSkillFrequency]` in Task 27).

### 6.2 Pending Rules Preserved (Not Invented)
- Single-page retrieval cap (`D-04` **RESOLVED — User approved, Option A**): default `target_posting_count=50`, maximum `1` page per attempt, no automatic pagination; additional retrieval happens only via bounded broadening. Exact chunk size for `>200`-posting batch processing (`FR-13`) remains open for Task 44.
- Exact `max_days_old` recency default and `recent_postings_share_pct` window.
- Compensation analytics, confidence calibration, hiring outlook signal derivation, and recommendation evidence policies (`D-01`, `D-02`, `D-03`, `D-05`, `D-06`, `D-10`, **`D-12`**, **`D-13`**, **`D-14`** **RESOLVED — User approved**) and country-code resolution (`search_planner` / `location_resolver.py` implemented; cross-currency FX conversion remains unsupported/forbidden without an explicit FX source; external salary benchmarks prohibited under `D-13`).
- Remaining deferred/open downstream details (`D-07`, `D-08`, `D-11`, optional `FR-27` repair retry count) belong to later phases.
