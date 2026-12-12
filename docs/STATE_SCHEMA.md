# LangGraph State Schema Specification: Talent Market Scout Agent

| Document Metadata | Value |
| --- | --- |
| **Product Name** | Talent Market Scout Agent |
| **Organization** | Joveo (AI Enablement Intern Technical Assessment) |
| **Document Path** | `docs/STATE_SCHEMA.md` |
| **Authoritative Sources** | `docs/PRD.md`, `docs/REQUIREMENTS_TRACEABILITY.md`, `docs/TECH_STACK.md`, `docs/APP_FLOW.md`, `docs/ARCHITECTURE.md` |
| **Target Branch** | `develop` |
| **Planned Target Module** | `src/talent_scout/schemas/state.py` *(Task 27)* |
| **Status** | Draft — Proposed Design (Pre-Implementation Baseline) |
| **Last Updated** | 2026-12-13 |

> **Scope & Status Disclaimer:** This document defines the **proposed** LangGraph state schema for the Talent Market Scout Agent so it can be implemented consistently in **Task 27**. No Python state schema, graph nodes, or Pydantic domain contracts currently exist in `src/talent_scout/`. Nested Pydantic data contracts (`SearchPlan`, `PostingRecord`, `SkillExtractionResult`, `TalentMarketBrief`, etc.) are referenced as **planned Task 19 dependencies** and are intentionally not defined field-by-field here. Unresolved implementation details remain marked **Proposed** or **Decision pending**.

---

## 1. Purpose and Design Principles

### 1.1 What Graph State Represents and Why It Is Needed
In LangGraph's `StateGraph`, graph state is the single typed, shared data structure passed through every node and conditional edge during one hiring-brief run. An explicit typed state schema is **mandatory** (`PRD` §8.2; `25%` rubric weight) because the workflow must:
- Carry user hiring parameters and clarification Q&As across `interrupt()` / `Command(resume=...)` pauses.
- Track bounded search-broadening retries (`retry_count <= 2`) and posting filtering funnels.
- Accumulate retrieved postings and extracted skills across retries and `>200`-posting batches without overwriting prior work.
- Separate deterministic Python analytics from LLM-generated synthesis and preserve a complete, auditable Run Notes trail.

### 1.2 How State Moves Between Nodes
- Every node receives a read-only snapshot of the current graph state and returns a **partial update dictionary** containing only the fields it owns or modifies.
- LangGraph merges each returned partial update into the state according to each field's update semantics: standard **last-write-wins overwrite** or an explicit **reducer** for accumulating collections (Section 4).
- Conditional edge functions inspect current state fields (e.g., `is_request_clear`, `is_sufficient_postings`, `retry_count`, `filtered_postings` length, `is_fatal_error`) to route execution without mutating state.

### 1.3 Graph State vs. Checkpoints vs. Configuration vs. Long-Term Preferences
| Concern | Mechanism | Lifetime / Scope | Belongs in Graph State? |
| --- | --- | --- | --- |
| **Per-Run Working Data** | Typed `AgentState` (**Proposed**, Task 27) | Single brief execution across nodes | **Yes** |
| **Checkpoint Persistence** | `MemorySaver` (`PRD` §8.2) | Process RAM, keyed by `thread_id` in `RunnableConfig` | **No** (stores snapshots *of* state; `thread_id` lives in runtime config) |
| **Configuration & Secrets** | `.env` + `python-dotenv` + `Settings` (`NFR-04`) | Process-wide environment configuration | **No** (credentials must never enter graph state) |
| **Long-Term User Preferences** | Optional LangGraph `Store` (`FR-28`, Stretch) | Cross-thread / cross-session persistence | **No** (lives in `Store`; only applied non-sensitive defaults/notes enter run state if enabled) |

---

## 2. Field-by-Field Schema (Proposed)

All field names, types, and initial values below are **Proposed** for `src/talent_scout/schemas/state.py` (to be implemented in Task 27). Nested Pydantic contracts marked `(Task 19)` are planned dependencies whose internal fields will be specified in Task 19.

### 2.1 Request and Intake Information

| Field name | Type | Required / Optional | Initial value | Purpose | Written by | Read by | Lifecycle | Persistence |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `raw_request` | `dict[str, Any]` | Optional | `{}` | Preserves the original unnormalized user submission for auditability. | `request_intake` | `clarity_evaluator`, `brief_generator` | Set once at intake. | Per-run graph state |
| `role` | `str` | Required | `""` | Primary requested job title or occupation (`PRD` §4.1). | `request_intake` | `clarity_evaluator`, `clarification`, `search_planner`, `post_filter`, `brief_generator` | Populated at intake; immutable after intake. | Per-run graph state |
| `location` | `str` | Required | `""` | Primary requested city, state, or geographic market (`PRD` §4.1). | `request_intake` | `clarity_evaluator`, `clarification`, `search_planner`, `post_filter`, `brief_generator` | Populated at intake; immutable after intake. | Per-run graph state |
| `seniority` | `str \| None` | Optional | `None` | Optional seniority qualifier (e.g., junior, mid-level, senior). | `request_intake`, `clarification` | `clarity_evaluator`, `search_planner`, `post_filter`, `brief_generator` | Set at intake or enriched after HITL clarification. | Per-run graph state |
| `work_mode` | `str \| None` | Optional | `None` | Optional workplace constraint (`remote`, `hybrid`, `on-site`). | `request_intake`, `clarification` | `clarity_evaluator`, `search_planner`, `post_filter`, `brief_generator` | Set at intake or enriched after HITL clarification. | Per-run graph state |
| `currency` | `str \| None` | Optional | `None` | Preferred reporting currency (e.g., `INR`, `USD`); may default via `Store` (`FR-28`) or target market. | `preference_loader` *(Stretch)*, `request_intake`, `clarification` | `search_planner`, `analytics`, `brief_generator` | Set at pre-load/intake or updated during clarification. | Per-run graph state |
| `additional_requirements` | `str \| None` | Optional | `None` | Optional free-text hiring context (domain, tech stack, contract type). | `request_intake`, `clarification` | `clarity_evaluator`, `search_planner`, `post_filter`, `brief_generator` | Set at intake or appended/updated via clarification. | Per-run graph state |
| `effective_role` | `str` | Required | `""` | Clarified/resolved role string used for search planning (equals `role` when clear). | `clarity_evaluator`, `clarification` | `search_planner`, `post_filter`, `brief_generator` | Set after clarity check or updated after HITL resume. | Per-run graph state |
| `effective_location` | `str` | Required | `""` | Clarified/resolved geographic market used for search planning (equals `location` when clear). | `clarity_evaluator`, `clarification` | `search_planner`, `post_filter`, `brief_generator` | Set after clarity check or updated after HITL resume. | Per-run graph state |
| `applied_preferences` | `dict[str, Any]` | Optional | `{}` | Records non-sensitive defaults applied from optional `Store` (`FR-28`) for Run Notes transparency (`PRD` §5H). | `preference_loader` *(Stretch)* | `request_intake`, `brief_generator` | Set at run start only when Stretch `FR-28` is enabled. | Per-run snapshot of `Store` defaults |

### 2.2 Clarity Assessment and Clarification

| Field name | Type | Required / Optional | Initial value | Purpose | Written by | Read by | Lifecycle | Persistence |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `is_request_clear` | `bool` | Required | `False` | Controls conditional routing between HITL `clarification` and `search_planner` (`FR-02`). | `clarity_evaluator` | Conditional clarity edge | Set by `clarity_evaluator` before planning. | Per-run graph state |
| `clarity_rationale` | `str \| None` | Optional | `None` | Explains why the request was judged clear or ambiguous. | `clarity_evaluator` | `clarification`, `brief_generator` | Set by `clarity_evaluator`. | Per-run graph state |
| `clarification_questions` | `list[str]` | Required | `[]` | Holds `1`–`3` targeted questions presented during `interrupt()` (`FR-03`). | `clarity_evaluator` | `clarification`, `brief_generator` | Populated when `is_request_clear=False`; preserved for Run Notes. | Per-run graph state |
| `clarification_answers` | `dict[str, str]` | Required | `{}` | Maps questions (or question indices) to CSM resume answers (`FR-04`). | `clarification` | `search_planner`, `post_filter`, `brief_generator` | Populated after `Command(resume=...)`; empty if skipped. | Per-run graph state |
| `clarification_round_count` | `int` | Required | `0` | Tracks number of clarification interrupt rounds executed (guards against loops). | `clarification` | `clarification`, conditional edge *(if re-ask allowed; pending)* | Incremented on clarification resume. | Per-run graph state |
| `clarification_assumptions` | `list[str]` | Required | `[]` | Documents fallback assumptions when user answers remain terse or vague (`APP_FLOW` §4). | `clarification`, `search_planner` | `brief_generator` | Populated on resume/planning when ambiguity remains. | Per-run graph state |

### 2.3 Search Plan and User Approval

| Field name | Type | Required / Optional | Initial value | Purpose | Written by | Read by | Lifecycle | Persistence |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `search_plan` | `SearchPlan \| None` *(Task 19)* | Optional | `None` | Active Pydantic search plan (query, title variants, country/location, recency window, target count) (`FR-05`). | `search_planner`, `search_approval` *(Recommended)*, `search_broadener` | `search_approval`, `job_fetcher`, `post_filter`, `search_broadener`, `brief_generator` | Created by `search_planner`; optionally edited in `search_approval`; updated by `search_broadener`. | Per-run graph state |
| `plan_approval_enabled` | `bool` | Required | `False` | Controls whether optional pre-fetch `FR-25` approval pause runs (`Recommended`). | `preference_loader` *(Stretch)*, `request_intake` | Conditional approval edge | Set at intake/pre-load; unchanged afterward. | Per-run graph state (default may come from `Store`) |
| `plan_approved` | `bool \| None` | Optional | `None` | Indicates whether the CSM approved (`True`) or rejected (`False`) the planned search (`FR-25`). | `search_approval` *(Recommended)* | Conditional approval edge | Set when `search_approval` resumes; `None` if approval skipped. If `False`, workflow does not proceed to `job_fetcher` and transitions cleanly to `"cancelled"` (or return-to-user exit). | Per-run graph state |
| `plan_modifications` | `list[str]` | Required | `[]` | Audit trail of user edits made to the search plan during `FR-25` review. | `search_approval` *(Recommended)* | `brief_generator` | Populated on `search_approval` resume if edits occurred. | Per-run graph state |

### 2.4 Adzuna Retrieval and Pagination/Batching

| Field name | Type | Required / Optional | Initial value | Purpose | Written by | Read by | Lifecycle | Persistence |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `search_queries_executed` | `list[dict[str, Any]]` | Required | `[]` | Ordered log of Adzuna queries executed (params, page, timestamp, API count, outcome) for Run Notes and quota audit. | `job_fetcher` | `brief_generator`, `report_renderer` | Appended on every Adzuna `@tool` invocation. | Per-run graph state |
| `api_total_count` | `int \| None` | Optional | `None` | Latest/primary Adzuna `count` field (kept distinct from retrieved/analysed count per `PRD` §9.3). | `job_fetcher` | `analytics`, `brief_generator` | Updated on each retrieval; `0` for empty markets. | Per-run graph state |
| `api_requests_made` | `int` | Required | `0` | Total outbound Adzuna HTTP requests attempted in this run (including failed or zero-result calls) for strict quota accounting (`PRD` §9.4). | `job_fetcher` | `job_fetcher`, `brief_generator` | Incremented on every outbound Adzuna HTTP request attempt. | Per-run graph state |
| `pages_fetched` | `int` | Required | `0` | Total Adzuna result pages successfully retrieved (`HTTP 200` responses parsed), distinct from HTTP request attempts and total API quota. | `job_fetcher` | `job_fetcher`, `brief_generator` | Incremented only when an Adzuna result page is successfully retrieved. | Per-run graph state |
| `batch_mode_required` | `bool` | Required | `False` | True when `len(filtered_postings) > 200` (`FR-13`). | `post_filter` | Conditional batching edge, `skill_extractor`, `brief_generator` | Set by `post_filter` after sufficiency check passes. | Per-run graph state |
| `skill_batches_total` | `int` | Required | `0` | Total number of skill-extraction batches dispatched when `batch_mode_required=True` (or `1` in standard mode). | `post_filter` / batch dispatcher | `skill_extractor`, `brief_generator` | Set prior to extraction; `0` if skipped (zero-posting path). | Per-run graph state |
| `skill_batches_completed` | `int` | Required | `0` | Counter of completed extraction batches/workers (`FR-13`, `FR-26`). | `skill_extractor` / `skill_worker` | `analytics`, `brief_generator` | Incremented per completed batch. | Per-run graph state |

### 2.5 Posting Storage, Deduplication and Filtering

| Field name | Type | Required / Optional | Initial value | Purpose | Written by | Read by | Lifecycle | Persistence |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `raw_retrieval_batches` | `dict[str, list[PostingRecord]]` *(Task 19)* | Required | `{}` | Stores raw Adzuna payloads keyed by deterministic `retrieval_key` (e.g., retry + query + page) so checkpoint replay overwrites idempotently while preserving overlaps across separate searches/pages. | `job_fetcher` | `post_filter` | Updated per retrieval call via key-based dict merge (`Proposed`). | Per-run graph state |
| `raw_postings` | `list[PostingRecord]` *(Task 19)* | Required | `[]` | Deterministically flattened list of all records across `raw_retrieval_batches`, preserving intra-page and cross-search duplicates for accurate funnel accounting. | `post_filter` | `post_filter` | Recomputed cleanly by flattening `raw_retrieval_batches` in retrieval order before deduplication. | Per-run graph state |
| `deduped_postings` | `list[PostingRecord]` *(Task 19)* | Required | `[]` | Unique postings deterministically derived from `raw_postings` via ID and normalized `(title, company, location)` deduplication (`FR-09`). | `post_filter` | `post_filter` (funnel), `analytics` | Recomputed cleanly from `raw_postings` during `post_filter`. | Per-run graph state |
| `filtered_postings` | `list[PostingRecord]` *(Task 19)* | Required | `[]` | Final unique, relevance-filtered postings used for sufficiency, skill extraction, and stats (`FR-10`). | `post_filter` | Conditional edges, `skill_extractor`, `analytics`, `brief_generator` | Recomputed cleanly from `deduped_postings` during `post_filter`. | Per-run graph state |
| `duplicates_removed_count` | `int` | Required | `0` | Exact number of duplicate records removed during deduplication (`len(raw_postings) - len(deduped_postings)`) for Section `H` funnel. | `post_filter` | `analytics`, `brief_generator` | Updated on each `post_filter` pass. | Per-run graph state |
| `irrelevant_removed_count` | `int` | Required | `0` | Number of off-target postings removed by relevance filtering (`FR-10`). | `post_filter` | `analytics`, `brief_generator` | Updated on each `post_filter` pass. | Per-run graph state |
| `is_sufficient_postings` | `bool` | Required | `False` | Indicates whether `len(filtered_postings)` meets the sufficiency threshold (`FR-11`). | `post_filter` | Conditional sufficiency edge | Evaluated after dedup and filtering on every retrieval cycle. | Per-run graph state |

### 2.6 Retry and Broadening Tracking

| Field name | Type | Required / Optional | Initial value | Purpose | Written by | Read by | Lifecycle | Persistence |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `retry_count` | `int` | Required | `0` | Tracks search-broadening retries executed (`0`, `1`, or max `2`) (`FR-12`). | `search_broadener` | Conditional sufficiency edge, `search_broadener`, `brief_generator` | Starts at `0`; incremented by `1` per broadening attempt (hard cap `2`). | Per-run graph state |
| `broadening_history` | `list[dict[str, Any]]` | Required | `[]` | Records each broadening step (strategy used, old vs. new query, reason) for Section `H` Search expansions. | `search_broadener` | `brief_generator` | Appended each time `search_broadener` executes. | Per-run graph state |
| `insufficiency_reason` | `str \| None` | Optional | `None` | Captures why results were insufficient (e.g., `0` raw postings or low post-filter count). | `post_filter` | `search_broadener`, `brief_generator` | Updated when `is_sufficient_postings=False`. | Per-run graph state |

### 2.7 Skill Extraction and Normalization

| Field name | Type | Required / Optional | Initial value | Purpose | Written by | Read by | Lifecycle | Persistence |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `extracted_posting_skills` | `list[PostingSkillExtraction]` *(Task 19)* | Required | `[]` | Raw structured skill lists extracted per posting ID (`FR-14`). | `skill_extractor` / `skill_worker` | `analytics` | Populated during extraction (`<=200`, batched, or sparse `>0`); stays `[]` on `0`-posting runs. | Per-run graph state |
| `normalized_skill_counts` | `list[dict[str, Any]]` | Required | `[]` | Deterministic ranked canonical **technical/domain** skills (`NormalizedSkillFrequency` shape) with per-posting counts and shares (`FR-15`). Excludes generic soft skills per `Decision D-03` (`Option A`). | `analytics` | `brief_generator` | Computed once deterministically in `analytics` (each skill counted at most once per posting; overwritten safely on recompute). | Per-run graph state |
| `normalized_soft_skill_counts` | `list[dict[str, Any]]` | Required | `[]` | Deterministic ranked canonical generic **soft skills** (e.g., Communication, Teamwork, Problem Solving, Analytical Skills, Time Management, Leadership) in the same `NormalizedSkillFrequency` structure (`Decision D-03 Option A — Resolved`), kept strictly separate from `normalized_skill_counts`. | `analytics` | `brief_generator` | Initialized to `[]`; computed deterministically in `analytics` (each soft skill counted at most once per posting; stays `[]` in `degraded_zero`; overwritten cleanly on recompute). | Per-run graph state |
| `skill_variant_merges` | `dict[str, list[str]]` | Required | `{}` | Audit map of canonical skill names (across both technical and soft-skill normalization) to merged spelling/casing variants (`FR-15`). | `analytics` | `brief_generator` | Computed during skill normalization in `analytics`. | Per-run graph state |
| `skill_extraction_warnings` | `list[str]` | Required | `[]` | Captures per-batch extraction failures, skipped malformed chunks, or partial extraction notices. | `skill_extractor` / `skill_worker` | `analytics`, `brief_generator` | Appended if any batch degrades or fails validation. | Per-run graph state |

### 2.8 Market Analytics and Salary Statistics

| Field name | Type | Required / Optional | Initial value | Purpose | Written by | Read by | Lifecycle | Persistence |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `demand_stats` | `DemandStats \| None` *(Task 19)* | Optional | `None` | Deterministic volume, recency window, and top-employer metrics (`FR-16`). | `analytics` | `brief_generator` | Populated in normal/sparse analysis; `None` or zero-summary in `0`-posting mode. | Per-run graph state |
| `compensation_stats` | `CompensationStats \| None` *(Task 19)* | Optional | `None` | Deterministic median, middle 50% (25th–75th), disclosure %, currency/period, and predicted-vs-disclosed split (`FR-17`). | `analytics` | `brief_generator` | Populated in normal/sparse analysis; `None` in `0`-posting mode (never fabricated). | Per-run graph state |
| `truncated_description_count` | `int` | Required | `0` | Count of analysed postings whose description appears truncated (`PRD` §9.2–9.3). | `analytics` | `brief_generator` | Computed deterministically during `analytics`. | Per-run graph state |
| `truncated_description_pct` | `float` | Required | `0.0` | Percentage of analysed postings with truncated descriptions (feeds confidence & Run Notes). | `analytics` | `brief_generator` | Computed deterministically during `analytics`. | Per-run graph state |
| `analysis_mode` | `Literal["normal", "degraded_sparse", "degraded_zero"] \| None` | Optional | `None` | Explicitly distinguishes sufficient analysis from sparse (`>0`) and zero-posting (`0`) degraded paths (`ARCHITECTURE` §2). | `post_filter` / `analytics` | `skill_extractor`, `analytics`, `brief_generator` | Set once sufficiency/retry outcome is final. | Per-run graph state |

### 2.9 Confidence and Hiring Outlook

| Field name | Type | Required / Optional | Initial value | Purpose | Written by | Read by | Lifecycle | Persistence |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `overall_confidence` | `Literal["HIGH", "MEDIUM", "LOW"] \| None` | Optional | `None` | Baseline evidence-strength tag derived from quantity, coverage, and consistency (`PRD` §10). | `analytics`, `brief_generator` | `brief_generator`, `report_renderer` | Derived in `analytics` (forced `LOW` in degraded modes); reflected in brief. | Per-run graph state |
| `confidence_factors` | `dict[str, Any]` | Required | `{}` | Structured summary of evidence quantity, coverage %, and consistency inputs supporting confidence tagging. | `analytics` | `brief_generator` | Computed in `analytics` for transparent insight synthesis. | Per-run graph state |
| `hiring_outlook` | `Literal["FAVOURABLE", "COMPETITIVE", "HARD TO FILL"] \| None` | Optional | `None` | Standardized Joveo classification (`PRD` §11). | `brief_generator` | `report_renderer` | Assigned during brief synthesis (`Section G`). | Per-run graph state |
| `hiring_outlook_justification` | `str \| None` | Optional | `None` | One-line evidence-backed justification for the assigned Hiring Outlook (`PRD` §5G). | `brief_generator` | `report_renderer` | Assigned alongside `hiring_outlook`. | Per-run graph state |

### 2.10 Generated Talent Market Brief

| Field name | Type | Required / Optional | Initial value | Purpose | Written by | Read by | Lifecycle | Persistence |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `market_brief` | `TalentMarketBrief \| None` *(Task 19)* | Optional | `None` | Validated top-level Pydantic brief containing Sections `A`–`H` (`FR-20`). | `brief_generator` | `report_renderer`, UI / caller | Set once Pydantic validation succeeds in `brief_generator`. | Per-run graph state |
| `brief_json` | `str \| None` | Optional | `None` | Serialized JSON string representation of `market_brief` (`FR-21`). | `report_renderer` | UI / CLI / file exporter | Generated from validated `market_brief` at completion. | Per-run graph state |
| `brief_markdown` | `str \| None` | Optional | `None` | Rendered human-readable Markdown brief containing Sections `A`–`H` (`FR-21`). | `report_renderer` | UI / CLI / file exporter | Generated from validated `market_brief` at completion. | Per-run graph state |

### 2.11 Run Notes, Warnings and Errors

| Field name | Type | Required / Optional | Initial value | Purpose | Written by | Read by | Lifecycle | Persistence |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `run_notes` | `list[dict[str, Any]]` *(Proposed structured event)* | Required | `[]` | Chronological, redacted operational events (e.g., `event_id`, `stage`, `message`) feeding Section `H` (`FR-22`) without dropping valid repeated events or duplicating on replay. | Any node | `brief_generator`, `report_renderer` | Merged by `event_id` across workflow stages (`Proposed` for Task 27). | Per-run graph state |
| `data_limitations` | `list[str]` | Required | `[]` | Structured list of dataset caveats (truncation, missing pay, predicted pay, small sample) (`PRD` §5H). | `post_filter`, `skill_extractor`, `analytics`, `brief_generator` | `brief_generator`, `report_renderer` | Accumulated during retrieval, extraction, and analytics. | Per-run graph state |
| `warnings` | `list[str]` | Required | `[]` | Non-fatal redacted diagnostic warnings (e.g., partial batch failure, fallback used). | Any node | `brief_generator`, UI | Appended on recoverable issues. | Per-run graph state |
| `errors` | `list[str]` | Required | `[]` | Redacted error messages for fatal failures or exhausted retries (`FR-23`, `NFR-04`). | `search_planner`, `job_fetcher`, `skill_extractor`, `brief_generator` | Conditional error edges, UI / caller | Appended when an operation fails (must never contain secrets). | Per-run graph state |
| `is_fatal_error` | `bool` | Required | `False` | Triggers clean termination to `END` on unrecoverable errors (missing credentials, unresolved fatal API failure). | `request_intake`, `search_planner`, `job_fetcher`, `brief_generator` | Conditional error routing edges | Remains `False` unless a fatal error halts execution. | Per-run graph state |
| `degraded_mode` | `bool` | Required | `False` | Indicates the run proceeded under sparse, zero-result, or fallback degradation (`NFR-09`). | `post_filter`, `analytics`, `brief_generator` | `brief_generator`, `report_renderer`, UI | Set to `True` when entering sparse/zero degraded paths or fallback synthesis. | Per-run graph state |

### 2.12 Execution Metadata and Status

| Field name | Type | Required / Optional | Initial value | Purpose | Written by | Read by | Lifecycle | Persistence |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `run_status` | `Literal["initialized", "awaiting_clarification", "awaiting_plan_approval", "running", "completed", "degraded_completed", "cancelled", "failed"]` | Required | `"initialized"` | High-level lifecycle indicator for UI progress and diagnostics. | All lifecycle nodes | UI / caller / tests | Transitions as the graph enters pauses, active execution, cancellation (`plan_approved=False`), or terminal states. | Per-run graph state |
| `current_stage` | `str` | Required | `"intake"` | Name of the most recent active node/stage for UI status display. | Every node | UI / logging | Overwritten upon node entry/exit. | Per-run graph state |
| `messages` | `list[AnyMessage]` *(Proposed)* | Required when enabled (always initialized to `[]`) | `[]` | LangChain tool-calling message history (`AIMessage`/`ToolMessage`) when global message tracking is enabled (`FR-08`); stays `[]` if tool calls remain local to `job_fetcher` (omission from `AgentState` is an open Task 27 choice). | `job_fetcher` | `job_fetcher` *(if multi-turn tool loop used)* | Always initialized to `[]`; accumulated via `add_messages` only if global tool-turn history is enabled. | Per-run graph state |
| `started_at` | `str \| None` | Optional | `None` | ISO-8601 UTC start timestamp of the run for Run Notes reproducibility. | `request_intake` | `brief_generator`, `report_renderer` | Set once at intake. | Per-run graph state |
| `completed_at` | `str \| None` | Optional | `None` | ISO-8601 UTC completion timestamp of the run. | `report_renderer` / fatal exit | UI / `brief_generator` | Set once when reaching terminal output or fatal exit. | Per-run graph state |

---

## 3. State Lifecycle

1. **Intake (`request_intake`, optional `preference_loader`):**
   - If Stretch `FR-28` is enabled, `preference_loader` reads non-sensitive defaults from LangGraph `Store` into `currency`, `plan_approval_enabled`, and `applied_preferences`.
   - `request_intake` writes `raw_request`, `role`, `location`, optional fields (`seniority`, `work_mode`, `currency`, `additional_requirements`), `started_at`, and `run_status="running"`.
2. **Clarity Check (`clarity_evaluator`):**
   - Inspects `role`, `location`, and optional context; writes `is_request_clear` and `clarity_rationale`.
   - If clear: populates `effective_role=role`, `effective_location=location`, leaves `clarification_questions=[]`, and skips clarification.
   - If ambiguous: writes `1`–`3` questions to `clarification_questions`.
3. **Human Clarification and Resume (`clarification`):**
   - Sets `run_status="awaiting_clarification"` and calls `interrupt()`. `MemorySaver` checkpoints state.
   - On `Command(resume=...)`, merges replies into `clarification_answers`, updates `effective_role`, `effective_location`, and any newly provided optional fields, increments `clarification_round_count`, logs `clarification_assumptions` if answers are still terse/vague, and restores `run_status="running"`.
   - *Idempotency rule:* Any state-independent prep before `interrupt()` must avoid duplicating `run_notes` or mutating counters if the node is re-entered on resume (`ARCHITECTURE` §5.4).
4. **Search-Plan Generation and Approval (`search_planner`, optional `search_approval`):**
   - `search_planner` resolves country/location (flagging unsupported countries via `is_fatal_error` / diagnostic `errors` or clarification before any HTTP call) and writes `search_plan`.
   - Separate from mandatory clarification (`FR-03`/`FR-04`), if `plan_approval_enabled=True` (`FR-25`, Recommended), `search_approval` sets `run_status="awaiting_plan_approval"` and pauses via `interrupt()`. On `Command(resume=...)`:
     - If approved (`plan_approved=True`), applies any edits to `search_plan`, appends `plan_modifications`, sets `run_status="running"`, and proceeds to `job_fetcher`.
     - If rejected (`plan_approved=False`), the graph **must not proceed to `job_fetcher`** (zero Adzuna calls executed); it sets `run_status="cancelled"` and exits cleanly to `END` (or returns control to the Streamlit UI so the CSM can adjust inputs and start a new run).
5. **Posting Retrieval (`job_fetcher`):**
   - Gemini determines Adzuna `@tool` arguments from `search_plan`; the tool executes HTTP `GET` request(s).
   - Increments `api_requests_made` on every outbound HTTP request attempt (tracking quota usage against the 25-call dev cap / ~22 remaining calls), increments `pages_fetched` only on successfully parsed `HTTP 200` result pages, updates `api_total_count`, appends query metadata to `search_queries_executed`, and writes returned records into `raw_retrieval_batches` keyed by deterministic `retrieval_key`.
   - On fatal config/API errors, sets `is_fatal_error=True`, appends redacted text to `errors`, sets `run_status="failed"`, and transitions to `END`. Zero-result payloads (`count=0`) are non-fatal (`raw_retrieval_batches` records an empty batch for that `retrieval_key`).
6. **Deduplication and Filtering (`post_filter`):**
   - Flattens `raw_retrieval_batches` into `raw_postings` in retrieval order, preserving genuine overlaps across separate pages/searches and intra-page duplicates while remaining immune to checkpoint-replay inflation.
   - Deterministically derives `deduped_postings` from `raw_postings` and `filtered_postings` from `deduped_postings`; sets `duplicates_removed_count = len(raw_postings) - len(deduped_postings)` and `irrelevant_removed_count = len(deduped_postings) - len(filtered_postings)`.
7. **Sufficiency Evaluation and Bounded Broadening (`post_filter` -> `search_broadener`):**
   - `post_filter` sets `is_sufficient_postings` and `insufficiency_reason`.
   - If insufficient and `retry_count < 2`, `search_broadener` increments `retry_count`, updates `search_plan`, appends to `broadening_history`, and loops to `job_fetcher`.
   - Once sufficient, sets `analysis_mode="normal"` and `batch_mode_required=(len(filtered_postings) > 200)`.
   - Once `retry_count == 2` and still insufficient: sets `degraded_mode=True` and sets `analysis_mode="degraded_sparse"` if `len(filtered_postings) > 0`, or `analysis_mode="degraded_zero"` if `0`.
8. **Skill Extraction (`skill_extractor` / `skill_worker`):**
   - For `normal` (`<=200` or `>200` batched / optional `Send` Stretch) and `degraded_sparse` (`>0`), extracts per-posting skills into `extracted_posting_skills`, incrementing `skill_batches_completed` and recording any `skill_extraction_warnings`.
   - For `degraded_zero` (`0` postings), skill extraction is skipped completely.
9. **Market Analytics (`analytics`):**
   - For `normal` and `degraded_sparse`, computes `normalized_skill_counts` (technical skills only), `normalized_soft_skill_counts` (separate soft-skill bucket per `D-03 Option A`), `skill_variant_merges`, `demand_stats`, `compensation_stats`, `truncated_description_count`, `truncated_description_pct`, `confidence_factors`, and baseline `overall_confidence` (downgraded to `"LOW"` for sparse).
   - For `degraded_zero`, skips posting-dependent stats (`demand_stats`/`compensation_stats` remain `None`, skill lists remain `[]`), sets `overall_confidence="LOW"`, and records zero-data `data_limitations`.
10. **Brief Generation (`brief_generator`):**
    - Synthesizes narrative sections (`A`, `E`, `F`, `G`) grounded strictly in computed analytics, `filtered_postings` references, and Run Notes; assigns `hiring_outlook` and `hiring_outlook_justification`; validates the complete `market_brief` (`FR-20`, with optional `FR-27` repair fallback).
11. **Output Formatting (`report_renderer`, optional `preference_saver`):**
    - Renders `brief_json` and `brief_markdown` from `market_brief`; sets `completed_at` and `run_status` (`"degraded_completed"` if `degraded_mode` else `"completed"`). Optional Stretch `preference_saver` writes updated non-sensitive preferences to `Store`.

---

## 4. Reducers and Update Semantics

### 4.1 Update Modes Across State Fields
- **Last-Write-Wins (Overwrite) Semantics:** Scalar fields, single-object snapshots, and recomputed derived collections (`role`, `location`, `is_request_clear`, `search_plan`, `api_total_count`, `raw_postings`, `deduped_postings`, `filtered_postings`, `normalized_skill_counts`, `normalized_soft_skill_counts`, `skill_variant_merges`, `retry_count`, `demand_stats`, `compensation_stats`, `market_brief`, `brief_json`, `brief_markdown`, `run_status`, `current_stage`) overwrite the previous value when returned by a node. *(Recomputing `normalized_skill_counts` and `normalized_soft_skill_counts` deterministically from `posting_id`-deduplicated `extracted_posting_skills` guarantees replay-safe idempotence.)*
- **Accumulating Fields:** Collections and counters that grow across retries, multi-page fetches, parallel `Send` batches, or multiple nodes require explicit accumulation rules:
  - `raw_retrieval_batches` (merged by deterministic `retrieval_key` across `job_fetcher` executions)
  - `extracted_posting_skills` (merged by `posting_id` across sequential batches or `Send` workers)
  - `run_notes` (structured events merged by `event_id` across nodes)
  - `search_queries_executed`, `broadening_history`, `data_limitations`, `warnings`, `errors`, `skill_extraction_warnings`, `clarification_assumptions`, `plan_modifications`
  - `api_requests_made`, `pages_fetched`, and `skill_batches_completed` (monotonic counters incremented by owning nodes; if parallel `Send` workers report batch completion concurrently, a summing or unique-batch-ID count avoids lost increments)
  - `messages` (if retained in global `AgentState`, always initialized to `[]` and updated via LangGraph's `add_messages` reducer)

### 4.2 Replay-Safe Accumulation vs. Blind List Concatenation (`operator.add`)
Using naive `operator.add` on accumulating collections creates correctness bugs under retries, overlaps, and checkpoint replay:
1. **Raw retrieval evidence & duplicate accounting:** If `raw_postings` deduplicated records in its reducer, genuine overlaps across separate Adzuna pages or broadened retries would be lost before `post_filter`, making `duplicates_removed_count = len(raw_postings) - len(deduped_postings)` inconsistent. Conversely, naive `operator.add` on `raw_postings` would inflate counts if a `job_fetcher` step replayed from a checkpoint. Storing batches in `raw_retrieval_batches` keyed by deterministic `retrieval_key` (e.g., `(retry_count, query_idx, page)`) ensures **replay of the same retrieval overwrites idempotently**, while **distinct pages and broadened searches preserve their genuine overlapping records** until `post_filter` flattens `raw_postings` and computes `deduped_postings` and `duplicates_removed_count` deterministically.
2. **Duplicate skill extractions across batches or checkpoint replay:** If `skill_extractor` or a `Send` worker re-runs after a partial retry or node re-entry, naive `operator.add` on `extracted_posting_skills` would double-count a posting's skills, violating the **once-per-posting skill rule (`FR-15`)**. Merging `extracted_posting_skills` by `posting_id` guarantees at most one extraction record per posting.
3. **Run Notes replay safety without dropping valid repeated events:** Blindly deduplicating `run_notes` by string text would accidentally discard legitimate repeated operational events (such as two separate broadening retries or two separate batch warnings with identical wording). Instead, representing `run_notes` as structured event entries carrying a unique `event_id` (derived deterministically from stage + step/retry index, or emitted only after `interrupt()` resolves) and merging by `event_id` preserves separate operational events while preventing the exact same event from being recorded twice after checkpoint replay.

> **Proposed Status:** Exact LangGraph reducer implementations (e.g., `merge_retrieval_batches`, `merge_skills_by_posting_id`, `merge_events_by_id`) and the `RunNoteEvent` structure are **Proposed** and will be finalized and unit-tested during **Task 27** implementation.

---

## 5. State Boundaries and Safety

The following strict data-boundary rules are mandatory (`NFR-04`, `PRD` §8.2, §12):

1. **No API credentials in graph state:** `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, and `GEMINI_API_KEY` must **never** be stored in any field of the state schema. Because `MemorySaver` checkpoints full state (and `brief_json` / UI debug views may inspect state), putting secrets in state risks leaking them across logs, checkpoints, or UI exports.
2. **Secrets loaded strictly via configuration:** Credentials must be loaded from `.env` / environment variables through `src/talent_scout/config/` (`python-dotenv`), accessed only inside tool/service initialization boundaries.
3. **`thread_id` belongs in runtime configuration, not domain state:** `thread_id` is passed via LangGraph `RunnableConfig` (`{"configurable": {"thread_id": ...}}`) to drive `MemorySaver` checkpoint isolation, rather than duplicating it as ordinary domain state unless a future requirement explicitly justifies read-only run-ID metadata.
4. **Long-term preferences belong in LangGraph `Store`, not baseline run state:** Cross-session preferences (`FR-28`, Stretch) live in the optional LangGraph `Store`. Runs without `FR-28` enabled must not require `Store` coupling; when enabled, only applied non-sensitive preference labels (`applied_preferences`) are recorded in run state for Section `H` transparency.
5. **No unnecessary PII:** Do not store user emails, phone numbers, API tokens, or candidate resumes/PII (`PRD` §12 Non-Goals) in graph state or checkpoints.
6. **Secret redaction before state writes:** All exception strings, API diagnostic messages, `warnings`, `errors`, and `run_notes` must pass through secret redaction (`src/talent_scout/utils/redaction.py`) before being written into graph state, serialized to JSON/Markdown, or rendered in Streamlit.

---

## 6. Example State (Illustrative Initial Snapshot)

The Python-style dictionary below illustrates an **initial default state** immediately before/at intake using empty/default values (without fabricated job-market data, credentials, or finalized Task 19 sub-model definitions):

```python
initial_state = {
    # 1. Request and intake
    "raw_request": {},
    "role": "",
    "location": "",
    "seniority": None,
    "work_mode": None,
    "currency": None,
    "additional_requirements": None,
    "effective_role": "",
    "effective_location": "",
    "applied_preferences": {},

    # 2. Clarity and clarification
    "is_request_clear": False,
    "clarity_rationale": None,
    "clarification_questions": [],
    "clarification_answers": {},
    "clarification_round_count": 0,
    "clarification_assumptions": [],

    # 3. Search plan and approval
    "search_plan": None,
    "plan_approval_enabled": False,
    "plan_approved": None,
    "plan_modifications": [],

    # 4. Adzuna retrieval and batching
    "search_queries_executed": [],
    "api_total_count": None,
    "api_requests_made": 0,
    "pages_fetched": 0,
    "batch_mode_required": False,
    "skill_batches_total": 0,
    "skill_batches_completed": 0,

    # 5. Postings, dedup, and filtering
    "raw_retrieval_batches": {},
    "raw_postings": [],
    "deduped_postings": [],
    "filtered_postings": [],
    "duplicates_removed_count": 0,
    "irrelevant_removed_count": 0,
    "is_sufficient_postings": False,

    # 6. Retry and broadening
    "retry_count": 0,
    "broadening_history": [],
    "insufficiency_reason": None,

    # 7. Skill extraction and normalization
    "extracted_posting_skills": [],
    "normalized_skill_counts": [],
    "normalized_soft_skill_counts": [],
    "skill_variant_merges": {},
    "skill_extraction_warnings": [],

    # 8. Analytics and salary stats
    "demand_stats": None,
    "compensation_stats": None,
    "truncated_description_count": 0,
    "truncated_description_pct": 0.0,
    "analysis_mode": None,

    # 9. Confidence and hiring outlook
    "overall_confidence": None,
    "confidence_factors": {},
    "hiring_outlook": None,
    "hiring_outlook_justification": None,

    # 10. Generated brief
    "market_brief": None,
    "brief_json": None,
    "brief_markdown": None,

    # 11. Run notes, warnings, and errors
    "run_notes": [],
    "data_limitations": [],
    "warnings": [],
    "errors": [],
    "is_fatal_error": False,
    "degraded_mode": False,

    # 12. Execution metadata and status
    "run_status": "initialized",
    "current_stage": "intake",
    "messages": [],
    "started_at": None,
    "completed_at": None,
}
```

---

## 7. Design Decisions and Open Questions

### 7.1 Established Decisions (From Existing Documentation)
1. **Typed state schema is mandatory (`PRD` §8.2):** Graph state must be explicitly typed and compiled with `MemorySaver` and `thread_id` checkpointing.
2. **Maximum 2 broadening retries (`FR-12`):** `retry_count` is strictly bounded to `<= 2`.
3. **1–3 clarification questions (`FR-03`):** `clarification_questions` holds between 1 and 3 targeted questions when triggered.
4. **Separate raw API count from analysed count (`PRD` §9.3):** `api_total_count` is tracked independently of `len(filtered_postings)`.
5. **Batching above 200 postings (`FR-13`):** `batch_mode_required` triggers whenever `len(filtered_postings) > 200`.
6. **Sparse vs. zero degraded distinction (`ARCHITECTURE` §2–§4):** Sparse (`>0`) attempts extraction and partial stats (`degraded_sparse`); zero (`0`) skips extraction and posting-dependent stats (`degraded_zero`).
7. **Deterministic analytics outside the LLM (`NFR-02`):** Demand, compensation, and skill-counting fields are computed in Python, never estimated by Gemini.
8. **Zero secrets in state (`NFR-04`):** Credentials remain strictly in `.env`/config and redacted from `run_notes`, `warnings`, and `errors`.

### 7.2 Unresolved Implementation Choices (Decision Pending)
1. **Top-level state container type (`Task 27`):** Whether `AgentState` uses `typing.TypedDict` (idiomatic for partial-dict updates in LangGraph) or Pydantic `BaseModel` (`PRD` §8.2 permits either).
2. **Nested Pydantic sub-models (`Task 19`):** Exact field definitions for `SearchPlan`, `PostingRecord`, `PostingSkillExtraction`, `DemandStats`, `CompensationStats`, and `TalentMarketBrief`.
3. **Exact custom reducer & event implementations (`Section 4`):** Exact Python implementations for `raw_retrieval_batches` key-merge, `extracted_posting_skills` `posting_id`-merge, and `run_notes` structured `RunNoteEvent` (`event_id`-keyed) replay-safe appending.
4. **Retention of `messages` in global state:** Baseline example initializes `messages` to `[]` (using `add_messages` if retained); Task 27 will finalize whether global `messages` tracking is kept in `AgentState` or omitted entirely when tool-calling turns remain encapsulated inside `job_fetcher`.
5. **Search-plan rejection UX (`FR-25`):** Whether `plan_approved=False` strictly terminates the graph as `"cancelled"` (baseline proposal) or offers an immediate in-graph edit/re-plan loop in Streamlit.
6. **Carried-forward operational thresholds (`PRD` §16, `ARCHITECTURE` §9):** Exact `is_sufficient_postings` numerical threshold, broadening strategy order, `HIGH`/`MEDIUM`/`LOW` confidence cutoffs, Hiring Outlook rubric, clarification re-ask cap (1 round Proposed vs. follow-up), batch chunk size (`>200`), Adzuna page cap, country/currency normalization rules, `FR-27` repair retry count, and `FR-28` `Store` namespace/key design.
