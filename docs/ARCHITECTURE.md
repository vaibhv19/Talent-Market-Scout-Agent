# System Architecture Specification: Talent Market Scout Agent

| Document Metadata | Value |
| --- | --- |
| **Product Name** | Talent Market Scout Agent |
| **Organization** | Joveo (AI Enablement Intern Technical Assessment) |
| **Document Path** | `docs/ARCHITECTURE.md` |
| **Authoritative Sources** | `docs/PRD.md`, `docs/REQUIREMENTS_TRACEABILITY.md`, `docs/TECH_STACK.md`, `docs/APP_FLOW.md` |
| **Target Branch** | `develop` |
| **Status** | Draft — Pre-Implementation Baseline |
| **Last Updated** | 2026-12-13 |

> **Implementation Status Disclaimer:** This document specifies the **planned** software and LangGraph architecture for the Talent Market Scout Agent. As of this writing, the repository contains only configuration templates (`.env.example`, `requirements.txt`), probe scripts (`scripts/probe_adzuna.py`, `scripts/probe_gemini.py`), cached probe data (`.cache/`), empty package placeholders (`src/talent_scout/*`, `tests/__init__.py`), and planning documentation (`docs/`). No graph nodes, state schemas, LangChain tools, deterministic services, or Streamlit UI components have been implemented yet. Pending choices are explicitly marked **Proposed** or **Decision pending**; field-by-field state schema definitions are deferred to **Task 18**.

---

## 1. Architecture Overview

### 1.1 Overall System Architecture
The **Talent Market Scout Agent** is designed as a modular, layered Python application centered on an explicit **LangGraph `StateGraph`** workflow. Rather than burying business logic inside a single LLM prompt or an opaque agent loop, the architecture separates orchestration, domain contracts, deterministic computation, external integrations, and user presentation into distinct layers under `src/talent_scout/`:

| Planned Layer / Package | Responsibility | Implemented Today? |
| --- | --- | --- |
| **Graph Orchestration** (`src/talent_scout/graph.py`) | Compiles the `StateGraph`, attaches `MemorySaver` (and optional `Store`), and defines conditional edges. | Planned (not yet implemented) |
| **Workflow Nodes** (`src/talent_scout/nodes/`) | Single-responsibility graph steps driving intake, clarity checks, HITL pauses, search planning, fetching, filtering, extraction, and brief generation. | Empty `__init__.py` placeholder only |
| **Domain Contracts** (`src/talent_scout/schemas/`) | Typed graph state schema (Task 18) and Pydantic v2 models for clarity output, search plans, skill extraction, and the canonical Market Brief (`Sections A–H`). | Empty `__init__.py` placeholder only |
| **Tooling Boundary** (`src/talent_scout/tools/`) | Typed LangChain `@tool` wrapping the Adzuna Jobs Search API for LLM-parameterized retrieval. | Empty `__init__.py` placeholder only |
| **Deterministic & Support Services** (`src/talent_scout/services/`) | Deduplication, relevance filtering, compensation statistics, demand metrics, skill normalization, confidence calculation, LLM structured-output wrappers, and JSON/Markdown rendering. | Empty `__init__.py` placeholder only |
| **Config & Utilities** (`src/talent_scout/config/`, `utils/`) | Environment loading via `python-dotenv`, secret redaction helpers, and shared logging/text utilities. | Empty `__init__.py` placeholders only |
| **Presentation Layer** (`Streamlit` UI, `FR-24`) | Recommended interactive web interface for request submission, HITL clarification/plan-approval controls, progress feedback, and JSON/Markdown brief download. | Planned (not yet implemented) |

### 1.2 Core Component Responsibilities
- **LangGraph (`StateGraph`):** Owns workflow topology, typed state transitions, conditional branching (ambiguity gate, sufficiency check, max-2 retry cap, `>200` batching), and native HITL suspension (`interrupt()` / `Command(resume=...)`).
- **Google Gemini (`gemini-3.5-flash-lite`):** Performs semantic tasks that require natural-language reasoning—evaluating request clarity, generating 1–3 targeted clarification questions, formulating `SearchPlan` parameters, selecting Adzuna `@tool` arguments, extracting skills from job descriptions, and synthesizing narrative insights, recommendations, and Hiring Outlook justifications.
- **Adzuna Jobs API:** Serves as the live external job-posting source (`https://api.adzuna.com/v1/api/jobs/{country}/search/{page}`), accessed strictly through a LangChain `@tool` under strict quota discipline (`25` initial calls; `~22` remaining).
- **Pydantic v2:** Enforces strict runtime data contracts at all LLM, tool, and report boundaries (`NFR-10`), ensuring Sections `A`–`H`, confidence tags (`HIGH`/`MEDIUM`/`LOW`), and Hiring Outlook literals (`FAVOURABLE`/`COMPETITIVE`/`HARD TO FILL`) are schema-valid.
- **`MemorySaver`:** Provides in-memory thread-scoped checkpointing keyed by `thread_id` so interrupted workflows suspend cleanly and resume without losing state or re-executing earlier nodes.

### 1.3 Deterministic Python Analytics vs. LLM-Generated Synthesis
A core architectural boundary separates **quantitative computation** from **qualitative synthesis**:
- **Deterministic Python services** compute duplicate removal, posting funnel counts, posting recency windows, top hiring employers, compensation disclosure percentages, disclosed-vs-predicted splits (`salary_is_predicted`), salary medians, 25th–75th percentiles, normalized canonical skill mappings, and once-per-posting skill frequencies (`FR-09`, `FR-15`–`FR-17`, `NFR-02`).
- **Gemini LLM synthesis** consumes only those verified Python metrics and state-grounded posting evidence to author the executive summary (`A`), confidence-tagged insights with posting references (`E`), client recommendations (`F`), and Hiring Outlook justification (`G`). Missing figures are never estimated or invented by the LLM.

### 1.4 End-to-End Data Flow
1. A CSM submits a hiring request (`Role`, `Location`, plus optional `Seniority`, `Work mode`, `Currency`, `Additional requirements`).
2. *(Optional Stretch `FR-28`)* Stored CSM preferences may be read from LangGraph `Store` to pre-fill omitted defaults.
3. Clarity evaluation determines whether the request is actionable or requires `interrupt()` clarification (1–3 questions, resumed via `Command(resume=...)`).
4. Search planning generates a `SearchPlan` (with an optional Recommended `FR-25` approval pause before calling Adzuna).
5. The job fetcher invokes the Adzuna `@tool` using Gemini-selected arguments.
6. Deduplication and relevance filtering clean retrieved postings before sufficiency evaluation.
7. If unique relevant postings are insufficient and retries remain (`< 2`), search broadening relaxes query constraints and re-fetches (up to 2 retries max).
8. Execution branches into **Normal Analysis** (`<=200` standard or `>200` batched / optional `Send` parallel) when sufficient, or **Degraded Analysis** (sparse sample or zero-postings limitations path) when retries exhaust without sufficiency.
9. Brief generation validates the complete Sections `A`–`H` Pydantic model, and the renderer outputs both JSON and Markdown artifacts with Run Notes and evidence references.

---

## 2. Graph Architecture Diagram

The diagram below aligns with `docs/APP_FLOW.md` and distinguishes **Mandatory (`P0`)** flows from **Recommended (`P1`)** and **Stretch (`P2`)** capabilities:

```mermaid
flowchart TD
    Start(["START"]) -- "Store enabled (FR-28, Stretch)" --> PrefLoad["Preference Loader (FR-28, Stretch)"]
    PrefLoad --> Intake["Request Intake (FR-01, Mandatory)"]
    Start -- "Store disabled (Default)" --> Intake

    Intake --> Clarity["Clarity Evaluator (FR-02, Mandatory)"]
    Clarity --> ClarityRoute{"Clear or Ambiguous?"}

    ClarityRoute -- "Ambiguous / Missing Scope" --> Clarify["Clarification Node: interrupt() 1-3 Questions (FR-03, Mandatory)"]
    Clarify --> ResumeClarify["Resume via Command(resume=...) (FR-04, Mandatory)"]
    ResumeClarify --> Planner["Search Planner (FR-05, Mandatory)"]

    ClarityRoute -- "Actionable Request" --> Planner

    Planner --> ApprovalGate{"Optional Plan Approval Enabled? (FR-25, Recommended)"}
    ApprovalGate -- "Yes (Recommended)" --> PlanInterrupt["Plan Review: interrupt() & Command(resume=...)"]
    PlanInterrupt --> Fetcher["Job Fetcher + Adzuna LangChain @tool (FR-06 to FR-08, Mandatory)"]
    ApprovalGate -- "No / Auto-Proceed" --> Fetcher

    Fetcher --> FetchStatus{"Unrecoverable Config or API Error?"}
    FetchStatus -- "Fatal Credential / Unresolved API Error (FR-23)" --> FatalEnd["Clean Failure / Redacted Diagnostic (NFR-01, NFR-04)"]
    FatalEnd --> EndNode(["END"])

    FetchStatus -- "Payload Retrieved (Including 0-Result)" --> DedupFilter["Deduplicate & Relevance Filter (FR-09, FR-10, Mandatory)"]
    DedupFilter --> Sufficiency{"Sufficiency Evaluation (FR-11, Mandatory)"}

    Sufficiency -- "Insufficient and retry_count < 2" --> Broaden["Search Broadening (FR-12, Max 2 Retries, Mandatory)"]
    Broaden --> Fetcher

    Sufficiency -- "Sufficient Postings" --> BatchRoute{"Relevant Postings > 200? (FR-13, Mandatory)"}
    BatchRoute -- "No (<= 200)" --> ExtractStd["Skill Extraction: Structured Output (FR-14, Mandatory)"]
    BatchRoute -- "Yes (> 200)" --> ExtractBatch["Batched Skill Extraction (FR-13 Mandatory; Send FR-26 Stretch)"]

    ExtractStd --> NormalStats["Normal Analysis: Python Normalization, Demand & Comp Stats (FR-15 to FR-17)"]
    ExtractBatch --> NormalStats

    Sufficiency -- "Insufficient and retry_count == 2" --> DegradedCheck{"Any Relevant Postings Retained?"}
    DegradedCheck -- "Sparse Sample (> 0)" --> SparseExtract["Degraded Sparse Path: Attempt Skill Extraction on Available Postings (FR-14, NFR-09)"]
    SparseExtract --> SparseStats["Degraded Sparse Analysis: Partial Deterministic Stats + Low-Confidence Caveats (FR-15 to FR-17, NFR-09)"]
    DegradedCheck -- "Zero Postings (0)" --> ZeroDegraded["Degraded Zero-Postings Path: Skip Extraction & Posting Stats, Log Limitations (NFR-09)"]

    NormalStats --> BriefGen["Pydantic Brief Generation & Validation (FR-18 to FR-20, FR-27 Recommended)"]
    SparseStats --> BriefGen
    ZeroDegraded --> BriefGen

    BriefGen --> Render["Render JSON & Markdown + Run Notes (FR-21, FR-22, Mandatory)"]
    Render -- "Store enabled (FR-28, Stretch)" --> PrefSave["Preference Saver (FR-28, Stretch)"]
    PrefSave --> EndNode
    Render -- "Store disabled (Default)" --> EndNode
```

---

## 3. Node Catalogue

All node names and internal boundaries below are **Proposed** based on `docs/REQUIREMENTS_TRACEABILITY.md` and `docs/APP_FLOW.md`, as no Python modules are implemented yet. Inputs and state updates are described conceptually; exact field names are deferred to Task 18.

| Node *(Proposed)* | Responsibility | Inputs | State Updates | Possible Next Nodes | Requirement Mapping |
| --- | --- | --- | --- | --- | --- |
| **`preference_loader`** *(Proposed, Stretch)* | Reads stored CSM defaults (e.g., currency, default market, review toggle) from LangGraph `Store` at thread start. | User/session identifier, `Store` namespace *(pending)* | Pre-populates optional preference defaults without overriding explicit inputs; logs applied defaults for Run Notes. | `request_intake` / `clarity_evaluator` | `FR-28`, `UC-07` *(Stretch)* |
| **`request_intake`** *(Proposed)* | Validates and normalizes incoming hiring request (`Role`, `Location`, optional qualifiers) into typed graph state. | Raw CSM request inputs | Initializes request context, run metadata, and initial Run Notes funnel structure. | `clarity_evaluator` | `FR-01`, `NFR-10` |
| **`clarity_evaluator`** *(Proposed)* | Evaluates via Gemini whether `Role` and `Location` are sufficiently specific to plan a reliable search, or critically ambiguous. | Hiring request inputs | Records clarity assessment verdict and, if ambiguous, 1–3 targeted clarifying questions. | `clarification`, `search_planner` | `FR-02`, `NFR-10` |
| **`clarification`** *(Proposed)* | Pauses graph execution via LangGraph `interrupt()` to present 1–3 questions, receives user replies via `Command(resume=...)`, and merges clarifications/assumptions. | Clarity questions, `MemorySaver` checkpoint, resume payload | Updates effective role/location/qualifiers, records Q&As and any vague-answer default assumptions in Run Notes. | `search_planner` | `FR-03`, `FR-04`, `FR-22`, `NFR-01`, `NFR-08` |
| **`search_planner`** *(Proposed)* | Generates a structured Pydantic `SearchPlan` (primary query, title variants, country/location mapping, recency window, target count) and validates country/location resolvability prior to retrieval. | Clarified hiring request, any broadening directives | Stores validated `SearchPlan` and records planned query parameters (or flags unresolvable/unsupported country for clarification or clean diagnostic). | `search_approval` *(Recommended)*, `job_fetcher`, `clarification` / diagnostic exit | `FR-05`, `FR-23`, `NFR-06`, `NFR-10` |
| **`search_approval`** *(Proposed, Recommended)* | Pauses via `interrupt()` before API spending so the CSM can approve or edit the `SearchPlan` and resumes via `Command(resume=...)`. | Proposed `SearchPlan`, user review decision | Applies approved/modified `SearchPlan` and logs user edits in Run Notes. | `job_fetcher` | `FR-25`, `NFR-06` *(Recommended)* |
| **`job_fetcher`** *(Proposed)* | Binds the Adzuna LangChain `@tool` to Gemini so the model supplies tool arguments, executes retrieval, and separates fatal configuration/API failures from valid (including `0`-result) payloads. | Active `SearchPlan`, retry context | Appends retrieved raw postings (note: `0`-result responses are non-fatal), records API `count` and search query metadata, or records redacted diagnostic errors. | `post_filter`, clean failure exit (`END`) | `FR-06`, `FR-07`, `FR-08`, `FR-23`, `NFR-01`, `NFR-04`, `NFR-06` |
| **`post_filter`** *(Proposed)* | Deduplicates postings by `id` and normalized `(title, company, location)` and filters irrelevant listings before sufficiency checking. | Accumulated raw postings, hiring criteria | Updates unique relevant postings list and records deduplication/filtering funnel counts for Run Notes. | `search_broadener`, `skill_extractor` (standard `<=200`, batched `>200` / `Send` workers, or sparse `>0` degraded extraction), `brief_generator` (`0`-posting degraded path skipping extraction & stats) | `FR-09`, `FR-10`, `FR-11`, `NFR-02`, `NFR-06` |
| **`search_broadener`** *(Proposed)* | Relaxes search parameters (exact order **Decision pending**) when relevant results are insufficient and `retry_count < 2`. | Current `SearchPlan`, `retry_count`, insufficiency reason | Increments `retry_count` (max 2), updates `SearchPlan` with broadened query, logs expansion in Run Notes. | `job_fetcher` | `FR-12`, `NFR-06`, `NFR-09` |
| **`skill_extractor`** / **`skill_worker`** *(Proposed)* | Extracts skills per posting via Gemini `.with_structured_output(...)` on sufficient postings (`<=200` standard, `>200` sequential batches, or `Send` Stretch workers) and attempts extraction on sparse (`>0`) postings; skipped when `0` relevant postings remain. | Unique relevant postings (`>0`, or batch slice when `>200`) | Stores raw extracted skills per posting and any extraction warnings/truncation observations. | `analytics` | `FR-13`, `FR-14`, `FR-26` *(Stretch)*, `FR-27` *(Recommended)*, `NFR-05`, `NFR-09` |
| **`analytics`** *(Proposed)* | Executes deterministic Python calculations: skill normalization/variant merging (once per posting), demand stats, recency, top employers, compensation median/IQR, disclosure %, and predicted-vs-disclosed split; computes partial stats with low-confidence caveats for sparse (`>0`) runs (skipped in `0`-posting runs). | Filtered postings (`>0`), extracted skills | Writes deterministic metrics, truncation rates, and partial-sample degradation caveats into state. | `brief_generator` | `FR-15`, `FR-16`, `FR-17`, `NFR-02`, `NFR-09` |
| **`brief_generator`** *(Proposed)* | Synthesizes summary (`A`), confidence-tagged insights with posting references (`E`), recommendations (`F`), Hiring Outlook + justification (`G`), and Run Notes (`H`), validated against the top-level Pydantic brief schema (including sparse degraded and `0`-posting no-data briefs without fabricating metrics). | Deterministic analytics (or empty funnel in `0`-posting mode), state evidence references, Run Notes funnel | Stores validated `TalentMarketBrief` Pydantic object with appropriate low-confidence tags and limitations when degraded. | `report_renderer` | `FR-18`, `FR-19`, `FR-20`, `FR-22`, `FR-27`, `NFR-03`, `NFR-08`, `NFR-09`, `NFR-10` |
| **`report_renderer`** *(Proposed)* | Serializes the validated brief to JSON and renders clean Markdown containing Sections `A`–`H`. | Validated `TalentMarketBrief` | Stores final JSON string/dict and Markdown brief text in state. | `preference_saver` *(Stretch)*, `END` | `FR-21`, `FR-22` |
| **`preference_saver`** *(Proposed, Stretch)* | Persists updated non-sensitive CSM preferences (e.g., currency, review toggle) to LangGraph `Store` at completion. | Run preferences, `Store` namespace | Updates durable `Store` entry across threads. | `END` | `FR-28`, `UC-07` *(Stretch)* |

---

## 4. Conditional Edges and Routing Rules

All conditional routing rules below reflect established constraints in `docs/PRD.md`, `docs/REQUIREMENTS_TRACEABILITY.md`, and `docs/APP_FLOW.md`. Pending numerical thresholds are explicitly left unfixed.

| Routing Decision | Condition Evaluated | Destination | PRD / NFR Mapping | Notes & Constraints |
| --- | --- | --- | --- | --- |
| **1. Clear vs. ambiguous request** | Clarity verdict indicates blocking ambiguity or missing scope; **else** request is sufficiently specific (`Role` + `Location` actionable). | `clarification` **else** `search_planner` | `FR-02`, `FR-03` | Triggers 1–3 targeted questions when ambiguous; skips `interrupt()` when clear. |
| **2. Clarification completion & vague answers** | User submits resume payload via `Command(resume=...)`; answers are merged (even if terse/partial). | `search_planner` | `FR-04`, `FR-22`, `FR-23`, `NFR-08`, `NFR-09` | Exact re-asking policy (1 round vs. bounded follow-up) is **Decision pending**; infinite loops prohibited; unresolved gaps recorded as Run Notes assumptions. |
| **3. Optional search-plan approval** | Pre-fetch review option is enabled; **else** auto-proceed. | `search_approval` **else** `job_fetcher` | `FR-25` *(Recommended)*, `NFR-06` | Conserves Adzuna quota (`~22` remaining calls) by letting CSMs inspect/edit queries first. |
| **4. Sufficient vs. insufficient results** | `unique_relevant_count >= sufficiency_threshold`; **else** below threshold and `retry_count < 2`. | Analysis pipeline (`>200` check) **else** `search_broadener` | `FR-11`, `FR-12`, `NFR-06` | Exact `sufficiency_threshold` is **Decision pending** (`PRD` §16.3). Evaluated strictly *after* dedup and filtering. |
| **5. Maximum two broadening retries** | `retry_count >= 2` and `unique_relevant_count < sufficiency_threshold`. | `DegradedCheck`: if `> 0` sparse postings -> `skill_extractor` -> partial `analytics` -> `brief_generator`; if `0` postings -> skip extraction/stats -> `brief_generator` (no-data path). | `FR-12`, `NFR-06`, `NFR-09` | Hard cap of **2** broadening retries (`FR-12`). Zero-result outcomes are not API failures; they route through this broadening & degradation flow. |
| **6. Normal vs. `>200`-posting analysis** | `unique_relevant_count > 200`; **else** `<= 200`. | Batched extraction (`FR-13`) / optional `Send` fan-out (`FR-26`, Stretch) **else** standard extraction (`FR-14`) | `FR-13`, `FR-14`, `FR-26` *(Stretch)*, `NFR-05` | Exact batch chunk size is **Decision pending** (`PRD` §16.4). |
| **7. Successful analysis vs. graceful degradation** | Sufficient postings & valid data available; **else** sparse (`>0`) sample after max retries, `0` postings, or partial data issues (missing salaries, predicted pay, truncated descriptions, duplicates). | Normal analysis -> full brief **else** Sparse (`>0`) attempts extraction + partial deterministic stats + low-confidence caveats **else** Zero (`0`) skips extraction & posting stats -> no-data brief | `FR-23`, `NFR-02`, `NFR-09` | Never fabricate metrics or promise meaningful skill coverage from sparse data; downgrade confidence (`MEDIUM`/`LOW`) and document limitations in Run Notes. |
| **8. Fatal errors vs. recoverable errors** | **Fatal:** Missing/invalid credentials (`ADZUNA_*` / `GEMINI_API_KEY`) or unresolved transient API failures after bounded retries (**Proposed**). **Pre-call country issue:** Unsupported country / unresolvable location. **Recoverable:** Zero search results, transient API error resolved by bounded retry (**Decision pending**), or partial data/LLM validation issues. | **Fatal:** Stop cleanly -> `END` with redacted diagnostic.<br>**Country issue:** Validation clarification or clean diagnostic (no invalid API call).<br>**Recoverable:** Bounded retry/broadening or degraded continuation with Run Notes caveats. | `FR-23`, `NFR-01`, `NFR-04`, `NFR-09` | Zero results (`count=0`) are non-fatal. Exact transient API retry/backoff policy is **Decision pending**; no new retry counts introduced here. Fatal errors must never leak credentials (`NFR-04`). |

---

## 5. State and Checkpoint Architecture

### 5.1 Typed Graph State Architecture
- **Explicit State Contract (`PRD` §8.2):** The compiled `StateGraph` uses a single typed state schema (`TypedDict` or Pydantic `BaseModel`) shared across all nodes. *(Exact field names, types, and default values will be defined in **Task 18**; this document does not invent the final schema.)*
- **Reducer-Managed Accumulation:** List-like fields that grow across retries, multi-step tool calls, or batched/parallel worker branches (such as retrieved raw postings, Run Notes entries, search expansion logs, and per-batch extracted skills) require reducer semantics (e.g., append/merge reducers) so retry loops and optional `Send` workers do not overwrite prior state.

### 5.2 State Ownership and Updates Across Nodes
- **Intake / Clarification nodes** own initial hiring parameters, clarity status, clarification Q&As, and initial user-assumption notes.
- **Planner / Approval nodes** own the active `SearchPlan` and plan-modification audit records.
- **Fetcher / Filter / Broadener nodes** own raw retrieved postings, deduplicated/filtered posting sets, filtering funnel counts, and `retry_count`.
- **Extraction / Analytics nodes** own normalized skill counts, deterministic demand/compensation statistics, and data-quality flags (truncation %, predicted salary %).
- **Brief Generator / Renderer nodes** own the validated Pydantic `TalentMarketBrief` and rendered JSON/Markdown outputs.

### 5.3 `MemorySaver` Checkpointing & `thread_id` Consistency
- **Mandatory Checkpointer (`PRD` §8.2):** The graph compiles with LangGraph's `MemorySaver()`.
- **Thread-Scoped Persistence:** Every invocation (`graph.invoke(...)` or stream) supplies a `RunnableConfig` with a consistent `thread_id` (generated per CSM session/run in Streamlit or tests). Concurrent runs remain isolated by `thread_id`.
- **Process Lifetime Trade-off:** `MemorySaver` stores checkpoints solely in RAM; restarting the Streamlit/Python server clears active in-memory checkpoints.

### 5.4 Interrupt / Resume Lifecycle
1. When execution reaches `interrupt(payload)` (either `clarification` under `FR-03` or optional `search_approval` under `FR-25`), LangGraph checkpoints the graph state in `MemorySaver` and returns an interrupt payload to the caller.
2. The caller (Streamlit UI or `pytest`/CLI runner) collects the CSM's responses without mutating state manually outside the graph.
3. The caller resumes execution by invoking the graph with the **same `thread_id`** and `Command(resume=user_response)`.
4. Execution resumes from the checkpointed interrupt (earlier completed nodes are not re-run), and the node continues downstream once `interrupt(...)` resolves with `user_response`.
5. **Pre-interrupt replay safety:** Because LangGraph re-enters the interrupted node to reach the `interrupt()` call on resume, **any code within that node that executes before `interrupt()` may execute again**. Node logic preceding `interrupt()` must therefore be designed to be idempotent and side-effect-free (avoiding duplicate API calls, duplicate Run Notes entries, or unintended state mutations).

### 5.5 Per-Run Graph State vs. Optional Cross-Session `Store` (`FR-28`, Stretch)
| Aspect | Per-Run Graph State (`MemorySaver`) | Cross-Session Preferences (`LangGraph Store`, Stretch) |
| --- | --- | --- |
| **Requirement Status** | **Mandatory (`P0`)** | **Stretch (`P2`, `FR-28`, `UC-07`)** |
| **Scope & Lifetime** | Scoped to one hiring-brief run via `thread_id`; lives in process RAM. | Scoped across separate `thread_id` runs/sessions for a returning CSM. |
| **Stored Data** | Request fields, Q&As, postings, funnel counts, analytics, `TalentMarketBrief`. | Lightweight non-sensitive user preferences (e.g., preferred currency, default market, plan-review toggle). |
| **Namespace / Schema** | Defined in Task 18 (`schemas/state.py`). | Backend & namespace key structure: **Decision pending** (`PRD` §16.7). |

---

## 6. Integration Architecture

### 6.1 Adzuna Integration Boundary
- **External API:** Adzuna Jobs Search REST API (`https://api.adzuna.com/v1/api/jobs/{country}/search/{page}`), authenticated via `ADZUNA_APP_ID` and `ADZUNA_APP_KEY` loaded from `.env` (`NFR-04`).
- **LangChain `@tool` Boundary (`FR-07`, `FR-08`):** Wrapped inside `src/talent_scout/tools/` as a typed LangChain `@tool` with explicit argument schema and docstring so Gemini determines search parameters (`what`, `where`, `country`, etc.) from the `SearchPlan`.
- **Client & Configuration (`TECH_STACK` §2.1):** Executes HTTP `GET` calls via `requests` with explicit timeouts and secret-redacting error handlers (mirroring `_redact_secrets` in `scripts/probe_adzuna.py`).
- **Post-Retrieval Cleaning (`FR-09`, `FR-10`):** Immediately after retrieval, `services/` deduplicates by `id` and normalized `(title, company, location)` and filters off-target listings before sufficiency checks or LLM extraction.
- **Quota-Conscious Bounded Behavior (`PRD` §9.4):** With 25 initial calls and ~22 remaining, live calls are minimized via max-2 broadening retries (`FR-12`), pre-LLM deduplication, optional pre-fetch plan approval (`FR-25`), and offline fixtures/mocks for `pytest`.

### 6.2 Google Gemini Integration Boundary
- **Configured Model:** `gemini-3.5-flash-lite` via `GEMINI_MODEL` in `.env` and `langchain-google-genai` (`ChatGoogleGenerativeAI`).
- **Tool-Call Argument Generation (`FR-08`):** Bound with the Adzuna `@tool` via `.bind_tools(...)` during job fetching.
- **Structured Output (`FR-14`, `FR-20`):** Uses `.with_structured_output(..., include_raw=True)` backed by Pydantic v2 models for clarity checks, `SearchPlan`, skill extraction (`<=200` direct or batched for `>200`), and Market Brief synthesis (`A`, `E`, `F`, `G`).
- **Validation & Error Handling (`FR-23`, `FR-27`):** Captures HTTP/quota/timeout failures cleanly with secret redaction, and inspects `parsing_error` / `ValidationError` so bounded repair/retry (`FR-27`, Recommended) or graceful degradation (`NFR-09`) prevents pipeline crashes.

### 6.3 Python Deterministic Services Boundary
- **Analytics & Normalization (`src/talent_scout/services/`):** Pure Python modules compute demand metrics, posting recency, top employers, salary median and middle 50% (25th–75th percentile via pure-Python linear interpolation per `Decision D-06 — RESOLVED: User approved`; no NumPy/Pandas used), closed-range disclosed-only filtering (`Decision D-05` & `D-10` Resolved), salary disclosure rate, predicted-vs-disclosed separation, normalized skill deduplication (once per posting), and confidence inputs.
- **Rendering (`FR-21`):** Deterministic renderer serializes the validated Pydantic `TalentMarketBrief` into JSON and readable Markdown (`Sections A–H`), ensuring numeric consistency across formats.

### 6.4 Streamlit UI Integration Boundary *(Recommended, `FR-24`)*
- **Planned Presentation Layer:** Thin Streamlit web application interacting with the compiled LangGraph workflow via a runner/service wrapper (never embedding business logic or direct API calls in UI widgets).
- **Capabilities:** Form intake for `Role`, `Location`, and optional inputs; interactive rendering of `interrupt()` payloads (1–3 clarification questions and optional `FR-25` search-plan editor) that resume the same `thread_id` via `Command(resume=...)` stored in `st.session_state`; progress feedback; and formatted Markdown viewing plus JSON/Markdown download.

---

## 7. Failure and Recovery Architecture

| Failure / Edge Case | Responsible Layer | Expected Recovery Behavior | Requirement Status |
| --- | --- | --- | --- |
| **Adzuna zero results (`count = 0`)** | `post_filter` -> `search_broadener` -> `brief_generator` | Treated as a non-fatal search outcome (not an API failure): routes through up to 2 broadening retries (`FR-12`). If still `0`, skips skill extraction and posting-dependent statistics and generates a no-data `LOW`-confidence brief without fabricating metrics. | **Mandatory** (`FR-12`, `FR-23`, `NFR-09`) |
| **API timeout / rate limit (HTTP 429/5xx)** | `tools/` (Adzuna client) & `services/llm.py` | Catches timeouts and HTTP 429/5xx errors with secret redaction; recovers only through bounded, explicitly configured retry behavior *(exact policy **Decision pending**)*; otherwise halts/reports a clean failure without crashing. | **Mandatory** clean failure (`FR-23`, `NFR-01`, `NFR-04`); retry policy **Decision pending** |
| **Unsupported country / unresolvable location** | `search_planner` / `tools/` pre-validation | Handled via pre-call validation and user-facing clarification or a clean diagnostic before any HTTP request, without making an invalid Adzuna API call. *(Exact mapping policy **Decision pending**.)* | **Mandatory** safe handling (`FR-23`); mapping policy **Decision pending** (`PRD` §16.6) |
| **Gemini quota / model failure** | `services/llm.py` & `nodes/` | Catches quota exhaustion, `GoogleModelNotFoundError`, or API errors with redacted diagnostics; recovers only if bounded retry applies (**Decision pending**), otherwise stops cleanly or degrades with explicit failure notice. | **Mandatory** (`FR-23`, `NFR-01`, `NFR-04`) |
| **Missing/invalid credentials** | `config/` & `tools/` / `services/llm.py` | Fatal configuration error: stops execution cleanly before/at integration boundary with a redacted diagnostic message and never leaks `.env` secrets. | **Mandatory** (`FR-23`, `NFR-01`, `NFR-04`) |
| **Malformed structured output** | `services/llm.py` (`.with_structured_output(..., include_raw=True)`) | Recoverable partial/output error: catches `parsing_error` (`FR-23`); `FR-27` adds bounded retry/repair (**Decision pending**) before continuing in degraded mode or reporting a clean failure. | **Mandatory** (`FR-23`) / **Recommended** (`FR-27`) |
| **Pydantic validation failure** | `schemas/` & `services/llm.py` | Rejects schema-violating payloads (`ValidationError`), triggers bounded `FR-27` repair if enabled, or falls back to degraded schema-compliant output while recording limitations. | **Mandatory** (`NFR-10`, `FR-20`) / **Recommended** (`FR-27`) |
| **Missing salary information** | `services/` (compensation analytics) & `brief_generator` | Recoverable data gap: computes percentiles strictly over valid salary records, reports exact disclosure %, records `"Insufficient disclosed salary data"` when absent, and downgrades confidence without fabricating pay. | **Mandatory** (`FR-17`, `NFR-02`, `NFR-09`) |
| **Truncated descriptions** | `skill_extractor`, `analytics`, `brief_generator` | Recoverable data limitation: extracts skills from available snippet text, computes truncation share, logs limitations in Run Notes (`H`), and downgrades confidence (`MEDIUM`/`LOW`). | **Mandatory** (`PRD` §9.3, `NFR-09`) |
| **Duplicate postings** | `services/` (deduplication in `post_filter`) | Recoverable data noise: removes duplicates by `id` and normalized `(title, company, location)` before sufficiency checks, employer counts, compensation math, and LLM skill extraction. | **Mandatory** (`FR-09`, `NFR-02`, `NFR-06`) |
| **Empty or vague clarification answers** | `clarification` & `search_planner` | Recoverable input gap: avoids infinite clarification loops by accepting partial answers, recording default assumptions in Run Notes, and downgrading confidence as appropriate. *(Re-ask cap **Proposed / Decision pending**.)* | **Mandatory** (`FR-04`, `NFR-08`, `NFR-09`) / **Pending** (re-ask cap) |

---

## 8. Architecture Decisions and Trade-offs

### 8.1 Confirmed Decisions (Established by PRD, RTM, and Tech Stack)
1. **Why LangGraph `StateGraph` is used:** Required by `PRD` §8.2 (`25%` rubric weight) to model multi-branch conditional routing, bounded retry loops, `>200`-posting batching, and native `interrupt()`/`Command(resume=...)` pauses transparently—capabilities a single LLM chain cannot provide cleanly.
2. **Why deterministic analytics are separated from LLM synthesis:** Empirical Adzuna probes showed `12%` duplicates in Bangalore, `52%` salary coverage in Bangalore, and `92%` predicted salaries in Austin (`PRD` §9.2). Separating Python math from Gemini synthesis guarantees exact medians/IQRs, zero hallucinated numbers, and strict per-posting skill counting (`NFR-02`).
3. **Why Pydantic v2 contracts are used:** Enforces structural guarantees (`Sections A–H`, `HIGH`/`MEDIUM`/`LOW`, single Joveo Hiring Outlook) via `.with_structured_output(..., include_raw=True)` and catches malformed LLM responses before report rendering (`NFR-10`).
4. **Why bounded retries are necessary:** Capping search broadening at `2` retries (`FR-12`) prevents infinite loops on sparse markets (such as `Rust Developer, Indore` with `count=0`) and protects Adzuna's limited development quota (`25` initial calls, `~22` remaining).
5. **Why `MemorySaver` is suitable for the current prototype:** Mandated by `PRD` §8.2; requires zero database infrastructure and supports thread-isolated `interrupt()`/`Command(resume=...)` recovery in single-process CLI, `pytest`, and Streamlit assessment runs.

### 8.2 Proposed Decisions & Known Limitations (Future Improvements)
- **Proposed Node Decomposition & Single-Round Clarification:** Splitting workflow into focused nodes (`clarity_evaluator`, `clarification`, `search_planner`, `job_fetcher`, `post_filter`, `search_broadener`, `skill_extractor`, `analytics`, `brief_generator`, `report_renderer`) and capping clarification at 1 `interrupt()` round (**Proposed**, pending final design sign-off).
- **Known Limitations:**
  - `MemorySaver` loses checkpoints on server/process restart (future improvement: `SqliteSaver` or Postgres checkpointer).
  - Adzuna `500`-character snippet truncation limits full-JD skill extraction (`94%`–`100%` truncated in probes).
  - Adzuna development quota (`~22` remaining calls) requires offline fixture/mock testing during development.
  - Streamlit's rerun model requires disciplined `st.session_state` and `thread_id` management for multi-step HITL flows.

---

## 9. Unresolved Decisions

The following design decisions remain **Decision pending** across `docs/PRD.md`, `docs/REQUIREMENTS_TRACEABILITY.md`, `docs/TECH_STACK.md`, and `docs/APP_FLOW.md` and are intentionally **not** finalized in this architecture document:

1. **Posting sufficiency threshold (`PRD` §16.3, `FR-11`):** Minimum count of unique, relevant postings required to bypass search broadening.
2. **Search-broadening strategy (`D-09` RESOLVED — User approved, Option A):** Deterministic curated broadening order across at most `2` retries (`LOCATION_EXPANSION_HIERARCHY` within same `country_code`, `SAFE_ROLE_SYNONYMS` for Retry 1, `PARENT_DISCIPLINE_MAP` for Retry 2, deterministic `EssentialConstraints`, no Gemini fallback, no speculative location/role expansion). *(Resolved in `SEARCH_SUFFICIENCY_RULES.md` §10.1 & `IMPLEMENTATION_ROADMAP.md` §4.2.)*
3. **Confidence thresholds (`PRD` §10, §16.1):** Exact quantitative rules mapping posting count, signal coverage %, and dispersion to `HIGH`, `MEDIUM`, and `LOW`.
4. **Hiring Outlook calibration (`PRD` §11, §16.2):** Exact quantitative rubric or decision rules distinguishing `FAVOURABLE`, `COMPETITIVE`, and `HARD TO FILL`.
5. **Clarification re-asking policy (`APP_FLOW` §4, §10):** Whether clarification is strictly capped at 1 `interrupt()` round (**Proposed**) or allows a bounded follow-up for empty/contradictory replies.
6. **Batch size (`FR-13`) & resolved pagination cap (`D-04`):** `D-04` is **RESOLVED (User approved — Option A)**: default `target_posting_count=50`, maximum `1` page per retrieval attempt, no automatic pagination (additional retrieval via bounded broadening only). Exact batch chunk size when `>200` postings are analysed remains pending for Task 44.
7. **Country-code and compensation policies (`PRD` §16.5, §16.6):** `D-01` (6 salary periods), `D-02` (offline ISO-4217 allowlist), `D-05` (closed ranges only for primary stats), `D-06` (pure-Python linear interpolation), and `D-10` (predicted salaries excluded from primary stats) are **RESOLVED — User approved**. Unsupported FX conversions remain disabled/forbidden without an explicit verified FX source.
8. **Structured-output repair attempts (`FR-27`, `APP_FLOW` §10):** Maximum bounded retry/repair attempts when Pydantic validation fails on Gemini output, plus whether `tenacity` is used directly (`TECH_STACK` §2.1).
9. **LangGraph `Store` namespace design (`PRD` §16.7, `FR-28`):** Key/namespace schema and Streamlit user/session identification for cross-thread preference memory.
10. **Supporting library & attribution details (`TECH_STACK` §2.2, `APP_FLOW` §8):** Choice of `statistics`/`math` vs. `pandas`/`numpy` for analytics, Python formatting vs. `Jinja2` for Markdown rendering, exact Adzuna attribution wording beyond source citation + `redirect_url` links, and optional Streamlit Cloud deployment target.
