# Technology Stack & Architecture Rationale: Talent Market Scout Agent

| Document Metadata | Value |
| --- | --- |
| **Product Name** | Talent Market Scout Agent |
| **Organization** | Joveo (AI Enablement Intern Technical Assessment) |
| **Document Path** | `docs/TECH_STACK.md` |
| **Source Specifications** | `docs/PRD.md`, `docs/REQUIREMENTS_TRACEABILITY.md` |
| **Target Branch** | `develop` |
| **Status** | Draft — Pre-Implementation Baseline |
| **Last Updated** | 2026-12-13 |

> **Repository Evidence & Status Note:** Every dependency version, probe metric, and file reference in this document is verified directly against `requirements.txt`, `.env.example`, `.gitignore`, `scripts/probe_adzuna.py`, `scripts/probe_gemini.py`, `.cache/` probe artifacts, `docs/PRD.md`, and `docs/REQUIREMENTS_TRACEABILITY.md`. At this stage, only environment configuration, probe scripts, empty package scaffolding (`src/talent_scout/*`, `tests/__init__.py`), and planning docs exist; application graph nodes, tools, schemas, analytics services, and UI are **planned** and not yet implemented. Where repository evidence does not yet confirm a runtime detail or package usage choice, it is explicitly marked **Not yet verified** or **Decision pending**.

---

## 1. Overview

### 1.1 Project Purpose
The **Talent Market Scout Agent** is a human-in-the-loop (HITL), decision-support market research assistant built for Joveo Customer Success Managers (CSMs). It converts a hiring request (at minimum a `Role` and `Location`, plus optional `Seniority`, `Work mode`, `Currency`, and `Additional requirements`) into an evidence-backed **Talent Market Brief** (JSON and Markdown) grounded in live job postings, deterministic market statistics, and traceable citations.

### 1.2 Overall Technology Philosophy
The stack is built around four engineering principles established in `docs/PRD.md`:
1. **Explicit orchestration over opaque prompting:** Control flow, human-in-the-loop pauses, search-broadening retries (capped at 2), and batch routing (>200 postings) are modeled explicitly as a **LangGraph** `StateGraph` with typed state rather than hidden inside a single prompt chain.
2. **Deterministic analytics separated from LLM synthesis:** All quantitative calculations (deduplication counts, posting recency, top employers, median and 25th–75th percentile compensation, disclosure vs. predicted salary shares, and once-per-posting normalized skill counts) are executed deterministically in Python; the LLM is reserved for reasoning, query/tool argument planning, structured skill extraction, and evidence-grounded brief synthesis.
3. **Schema-first validation at boundaries:** Every critical LLM output and state boundary—search plans, skill extraction results, and the final Sections `A`–`H` brief—is constrained and validated with **Pydantic v2** models.
4. **Quota-conscious, offline-first development:** Because live Adzuna development quota is capped at 25 API calls (~3 consumed during probing, ~22 remaining), development and `pytest` verification rely on cached probe payloads, local fixtures, and mocks, reserving live calls for intentional end-to-end validation and sample generation.

### 1.3 Why This Stack Fits the Assessment
Joveo's technical assessment allocates 80% of its rubric weight to **Graph architecture and state design (25%)**, **Human-in-the-loop and robustness (20%)**, **Output quality (20%)**, and **Prompting and structured output (15%)**, with the remaining 20% covering **Code quality and README (10%)**, **Good-to-have and stretch goals (5%)**, and **Write-up (5%)**. The Python + LangGraph + LangChain + Gemini + Pydantic + Adzuna + `pytest` + Streamlit stack satisfies every mandatory architectural rule in `docs/PRD.md` Section 8 without introducing heavy infrastructure (external databases, container orchestrators, or custom frontend build toolchains) that would distract from graph design, HITL reliability, and output rigor.

---

## 2. Core Technology Stack

### 2.1 Primary & Supporting Technologies

| Technology | Purpose | Why Selected | Alternative Considered | Trade-off |
| --- | --- | --- | --- | --- |
| **Python (`3.14.2` in `.venv`)** | Primary implementation language for graph logic, analytics, API integration, tests, and UI. | Native ecosystem for LangGraph, LangChain, Pydantic, `pytest`, and Streamlit; mandated by `docs/PRD.md` §8.1. | TypeScript / Node.js (`LangGraph.js`). | Single-language Python stack simplifies development and testing; minor runtime/packaging consideration when running newer Python (`3.14.2`) with third-party libraries (all installed cleanly in `.venv`). |
| **LangGraph (`langgraph==1.3.3`, `langgraph-prebuilt==1.1.3`, `langgraph-sdk==0.4.17`)** | Explicit `StateGraph` workflow orchestration, conditional edges, `interrupt()` / `Command(resume=...)` HITL, optional `Send` parallelism (`FR-26`), and `Store` (`FR-28`). | Directly satisfies mandatory `StateGraph`, typed state, conditional routing, checkpointing, and native HITL requirements (`25%` + `20%` rubric weight). | Plain Python control loop or single LangChain LCEL chain. | Adds explicit state/reducer boilerplate compared to a simple script, but is mandatory and makes pause/resume, retries, and batch routing inspectable and testable. |
| **LangChain (`langchain==1.6.0`, `langchain-core==1.9.4`, `langchain-google-genai==4.6.0`)** | `@tool` decorator (`FR-07`), `.bind_tools(...)`, `.with_structured_output(...)`, and standardized `AIMessage`/`ToolMessage` abstractions. | Verified working with `gemini-3.5-flash-lite` in `scripts/probe_gemini.py` for both structured output and two-step tool calling. | Direct `google-genai` SDK calls without LangChain wrappers. | Slight abstraction overhead over the raw Gemini SDK, in exchange for seamless `@tool` schema binding and native LangGraph interoperability. |
| **Google Gemini (`gemini-3.5-flash-lite` via `GEMINI_MODEL`)** | LLM reasoning for clarity checks, search planning, tool-argument selection, structured skill extraction, insight synthesis, and brief generation. | Configured in `.env.example` and verified in `.cache/gemini/usage.json` (`1.94s` structured output, `2.76s` tool-calling probe). Earlier probe against `gemini-2.5-flash` failed with `GoogleModelNotFoundError`. | OpenAI / Anthropic models or `gemini-2.5-flash` (not available to this key/endpoint). | Fast, low-latency inference compatible with free/developer usage, but requires strict Pydantic validation and deterministic Python math to guard against hallucinations or malformed output. |
| **Adzuna Jobs API** | Primary live source of real job postings (`https://api.adzuna.com/v1/api/jobs/{country}/search/{page}`). | Mandated by `docs/PRD.md` §8.1 & §9.1; provides structured fields (`id`, `title`, `description`, `created`, `company`, `location`, `salary_min`, `salary_max`, `salary_is_predicted`, `redirect_url`). | Synthetic/mocked-only job data or web scraping. | Real-world market grounding without ToS-violating scraping, at the cost of a strict 25-call dev quota (~22 left), ~500-char truncated descriptions, duplicates, and predicted US salaries. |
| **Pydantic v2 (`pydantic==2.14.4`, `pydantic_core==2.50.5`)** | Strict runtime schema validation for tool inputs, `SearchPlan`, `SkillExtraction`, `ClarificationQuestions`, and the canonical `TalentMarketBrief` (`Sections A–H`). | Integrates natively with `ChatGoogleGenerativeAI.with_structured_output(...)` and LangChain `@tool`, enforcing types, literals, and field constraints (`NFR-10`). | Plain Python `dataclasses` + manual `json.loads` validation. | Slightly stricter schema setup up front, but catches malformed LLM outputs at module boundaries before report rendering. |
| **LangGraph `MemorySaver` (`langgraph-checkpoint==4.3.2`)** | In-memory checkpointing keyed by `thread_id` to persist graph state across `interrupt()` and `Command(resume=...)`. | Mandatory per `docs/PRD.md` §8.2; zero-setup checkpointer ideal for single-process CLI/Streamlit sessions and offline `pytest` HITL tests. | `SqliteSaver` or Postgres-backed checkpointer. | Zero external DB setup, but checkpoints live only in RAM and are lost if the Python/Streamlit process restarts. |
| **Streamlit (`streamlit==1.68.0`)** | Recommended minimal interactive web UI (`FR-24`) for hiring intake, HITL clarification prompts, progress display, and JSON/Markdown brief export. | Allows pure-Python UI development in the same `.venv` without building a separate React/FastAPI frontend; supports optional Streamlit deployment (Deliverable 8). | CLI-only interface or custom FastAPI + JS/React frontend. | Rapid prototyping and visual HITL demo clarity, traded against Streamlit's full-script rerun execution model requiring careful `st.session_state` and `thread_id` management. |
| **Pytest (`pytest==9.2.0`, `pytest-mock==3.17.0`)** | Automated unit and integration testing using fixtures, cached probe payloads, and API/LLM mocks. | Standard Python testing framework pinned in `requirements.txt`; enables repeatable offline verification without spending Adzuna quota. | Python built-in `unittest`. | Minimal learning curve and concise fixture/mocking ergonomics (`pytest-mock`) versus `unittest` boilerplate. |
| **Environment & Config (`python-dotenv==1.2.4`)** | Loads `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, `GEMINI_API_KEY`, `GEMINI_MODEL`, `APP_ENV`, and `LOG_LEVEL` from `.env`. | Already used in `scripts/probe_adzuna.py` and `scripts/probe_gemini.py` alongside `.env.example` and `.gitignore`. | `pydantic-settings` or raw `os.environ` without `.env` loading. | Simple and explicit (`NFR-04`); lacks typed config parsing on its own, which `src/talent_scout/config/` can layer with Pydantic or dataclasses (`Decision pending`). |
| **Offline Currency Validation (`Python stdlib` static ISO-4217 allowlist)** | Validates 3-letter currency codes (`salary_currency`, `inferred_currency`, `reporting_currency`) 100% offline (`Decision D-02 Resolved`). | Uses a complete, verified, static ISO-4217 alphabetic currency-code allowlist maintained and versioned locally inside the repository (`src/talent_scout/config/`), requiring **zero additional third-party dependencies** and **zero external API or exchange-rate lookups**. | Third-party packages (`pycountry`, `babel`) or live FX/currency APIs. | Avoids adding dependencies to `requirements.txt` and prevents network failures or API leakage during validation; requires periodic manual version maintenance if ISO-4217 adds/retires currency codes. |
| **HTTP & Resilience Clients (`requests==2.34.2`, `httpx==0.29.0`, `tenacity==9.1.4`, `google-genai==3.9.0`)** | `requests` executes Adzuna REST calls (`probe_adzuna.py`); `google-genai` and `httpx` power Gemini transport; `tenacity` is available for bounded retries/backoff. | `requests` is proven in `probe_adzuna.py`; `google-genai`/`httpx` are pinned for `langchain-google-genai`; `tenacity` is pinned in `requirements.txt`. | `urllib.request` or custom `while` retry loops. | Synchronous `requests` is simple and easy to mock in `pytest`, though async fan-out—if ever needed for HTTP—would require `httpx`; whether `tenacity` is used directly in `src/talent_scout/` is **Decision pending**. |

### 2.2 Other Significant Dependencies Present in `requirements.txt`
The following packages are pinned in `requirements.txt` and should be categorized accurately without guessing unverified direct usage:

| Technology (Pinned Version) | Purpose / Role | Verification Status & Justification |
| --- | --- | --- |
| **LangGraph `Store`** (included in `langgraph==1.3.3`) | Stretch goal (`FR-28`, `UC-07`) for cross-thread CSM preference persistence. | Planned stretch capability in `docs/PRD.md` §6/§8.1; concrete store backend/namespace schema is **Decision pending**. |
| **`pandas==3.1.2`, `numpy==2.5.5`, `pyarrow==26.0.1`** | Bundled Streamlit ecosystem / DataFrame dependencies (not used for salary percentiles). | Present in `requirements.txt` as Streamlit dependencies. Per **`Decision D-06 — RESOLVED (User approved)`**, compensation percentiles (`FR-17`: P25, median, P75) must use **pure-Python linear interpolation**; NumPy and Pandas must **not** be introduced solely for percentile calculations. |
| **`altair==6.4.0`, `pydeck==0.9.4`, `pillow==13.0.0`** | Charting and visual rendering components in the Streamlit stack. | Installed as part of the Streamlit ecosystem in `requirements.txt`; direct custom chart usage in the UI is **Not yet verified** / **Decision pending**. |
| **`langsmith==0.16.12`** | Tracing/observability SDK bundled with LangChain/LangGraph. | Present in `requirements.txt` as a LangChain dependency; optional external LangSmith tracing is **Not yet verified** (no LangSmith env vars exist in `.env.example`). |
| **`Jinja2==3.1.6`, `PyYAML==6.0.4`** | Template rendering (`Jinja2`, also used by Streamlit/Altair) and YAML parsing. | Present in `requirements.txt`; whether Markdown brief rendering (`FR-21`) uses Python f-strings/formatters or `Jinja2` is **Decision pending**. |
| **`uvicorn==0.56.0`, `starlette==1.10.0`** | ASGI server/toolkit packages present in `requirements.txt`. | Likely installed alongside `langgraph-sdk`/`streamlit` tooling; no standalone REST API server is planned in `docs/PRD.md`, so direct application usage is **Not planned / Not yet verified**. |

---

## 3. Architecture-Level Choices

### 3.1 Why LangGraph Instead of a Single LLM Chain
A single linear LLM chain cannot cleanly satisfy the assessment's control-flow requirements:
- **Multi-path conditional routing (`FR-02`, `FR-11`–`FR-13`):** The workflow must branch between clear vs. ambiguous intake, sufficient vs. sparse postings (looping through at most 2 search-broadening retries), and normal vs. `>200`-posting batch extraction.
- **Native pause/resume (`FR-03`, `FR-04`):** A single chain cannot suspend mid-execution to ask a CSM 1–3 targeted clarifying questions and resume cleanly from the exact intermediate state.
- **Auditability (`25%` rubric weight):** `StateGraph` makes every transition, retry count, and state mutation explicit and inspectable.

### 3.2 Why Deterministic Python Analytics Instead of LLM-Calculated Statistics
Job-market briefs fail client trust if numbers drift or contradict the underlying sample:
- **Empirical data quirks require exact math:** In the cached Bangalore Adzuna probe, `6` of `50` records were duplicates across `5` groups (`44` unique) and only `52.0%` (`26/50`) included salary fields; in the Austin probe, `100%` had salary fields but `92.0%` (`46/50`) were Adzuna-predicted (`salary_is_predicted="1"`).
- **Exactness & non-fabrication (`NFR-02`):** Computing deduplication, posting recency, top employers, salary median, 25th–75th percentiles, disclosure percentage, and once-per-posting normalized skill frequencies in Python guarantees reproducibility, prevents LLM arithmetic errors, and ensures missing salaries are never invented.

### 3.3 Why Structured Pydantic Outputs
Free-form LLM prose cannot reliably feed downstream deterministic analytics, conditional routing, or dual JSON/Markdown rendering:
- **Boundary enforcement (`NFR-10`):** Pydantic v2 models validate `SearchPlan` arguments, per-posting/batched `SkillExtraction` records, `ClarificationQuestions` (`1–3` items), and the final `TalentMarketBrief` (`Sections A–H`, `HIGH`/`MEDIUM`/`LOW` confidence, and `FAVOURABLE`/`COMPETITIVE`/`HARD TO FILL` outlook literals).
- **Safe failure detection (`FR-23`, `FR-27`):** Using `.with_structured_output(..., include_raw=True)` (proven in `scripts/probe_gemini.py`) exposes `parsing_error` and `ValidationError` cleanly so malformed model outputs can trigger bounded retry/repair or graceful degradation.

### 3.4 Why a Real Jobs API Instead of Synthetic Job Data
Synthetic LLM-generated job postings would mask real-world labour-market noise and violate `FR-06`:
- **Authentic market signals:** Adzuna supplies live posting counts, employer names, `created` timestamps, geographic hierarchies, and compensation records.
- **Real engineering challenges surfaced early:** Probing Adzuna revealed `500`-character description truncation (`94%`–`100%`), cross-posting duplicates (`12%` in Bangalore), heavy reliance on predicted pay in US results (`92%`), and `0`-result niche markets (`Rust Developer, Indore`)—all of which shape the agent's deduplication, retry, confidence, and Run Notes design.

### 3.5 Why Checkpointing Is Necessary for Human-in-the-Loop Execution
LangGraph's `interrupt()` halts execution when critical information is missing (e.g., `"Engineer, Texas"`) or when optional search-plan approval (`FR-25`) pauses before spending Adzuna quota:
- **Preserving pre-interrupt context:** Without a checkpointer (`MemorySaver`), resuming after user input would require re-running intake, clarity evaluation, and (for post-planning pauses) LLM calls from scratch.
- **Thread isolation:** Keying checkpoints by `thread_id` allows Streamlit reruns or concurrent sessions to resume the exact paused thread via `Command(resume=...)` without cross-session state leakage.

---

## 4. Development and Testing Stack

### 4.1 Virtual Environment and Pinned Dependencies
- **Environment:** Isolated Python `3.14.2` virtual environment in `.venv` (gitignored via `.gitignore`).
- **Reproducibility:** `requirements.txt` pins 79 packages to exact `==` versions (including `langgraph==1.3.3`, `langchain==1.6.0`, `langchain-google-genai==4.6.0`, `pydantic==2.14.4`, `streamlit==1.68.0`, and `pytest==9.2.0`), preventing accidental upstream breaking changes during assessment review.

### 4.2 Git and Branch Strategy (`main` and `develop`)
- Observed branches: `main`, `develop` (current active branch), and remotes `origin/main`, `origin/develop`.
- All active documentation and planned implementation work proceeds on `develop`, keeping `main` clean for reviewed/stable milestones.

### 4.3 Offline Testing Using Fixtures and Mocks
- `pytest==9.2.0` and `pytest-mock==3.17.0` support offline unit and integration testing across analytics, Pydantic schemas, graph routing, `MemorySaver` `interrupt()`/`Command(resume=...)` flows, and failure modes (HTTP 429/500, timeouts, zero results, malformed LLM output).
- Offline testing is mandatory for day-to-day development to preserve the remaining Adzuna API quota (`PRD` §9.4).

### 4.4 Cached API Probe Responses
- Controlled probe scripts already exist in `scripts/probe_adzuna.py` and `scripts/probe_gemini.py`, both defaulting to **dry-run mode** (zero live requests unless `--live` is passed) and maintaining usage ledgers in `.cache/adzuna/usage.json` (3 calls recorded) and `.cache/gemini/usage.json` (4 calls recorded).
- Cached payloads in `.cache/adzuna/` (`in_data_analyst_bangalore.json`, `us_software_engineer_austin.json`, `in_rust_developer_indore.json`) and `.cache/gemini/` (`structured_output.json`, `tool_calling.json`) serve as verified empirical baselines and fixture sources for offline tests.

### 4.5 Environment Variables and Secret Protection
- `.env.example` defines the required non-secret template (`ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, `GEMINI_API_KEY`, `GEMINI_MODEL=gemini-3.5-flash-lite`, `APP_ENV=development`, `LOG_LEVEL=INFO`).
- `.gitignore` excludes `.env`, `.venv`, and `.cache/` from version control.
- Both probe scripts implement `_redact_secrets(...)` helpers to strip API keys and query-string credentials (`app_id=`, `app_key=`, `key=`) from error messages—a pattern that must be carried into `src/talent_scout/utils/` (`NFR-04`).

---

## 5. Technology Trade-offs and Limitations

| Area | Constraint / Limitation | Practical Impact & Mitigation |
| --- | --- | --- |
| **Gemini Free-Tier & Model Constraints** | Exact free-tier RPM/TPM limits are **Not yet verified** in repo logs; however, probing showed `gemini-2.5-flash` returned `GoogleModelNotFoundError` while `gemini-3.5-flash-lite` succeeded. | Parameterize model name via `GEMINI_MODEL` in `.env`, batch postings (`>200`) to reduce call volume, enforce timeouts and bounded retries, and keep math out of LLM calls. |
| **Adzuna Limited API Quota** | Strict development budget of **25 total calls** (~3 consumed in initial probes; **~22 remaining**). | Zero unnecessary live calls during development; rely on cached probe payloads and mocks in `pytest`; optionally pause via `FR-25` before live fetches; cap broadening retries at 2 (`FR-12`). |
| **Truncated Job Descriptions** | In observed probes, Adzuna `description` fields maxed out at 500 characters and appeared truncated in **94%** (Bangalore) and **100%** (Austin) of records. | Skill extraction only sees snippet text; Section `D` and Run Notes must disclose truncation limitations and temper insight confidence tags (`MEDIUM`/`LOW`). |
| **Predicted Salary Data** | Adzuna may return `salary_is_predicted="1"` on a large share of postings (**92%** in the Austin probe vs. **0%** in Bangalore). | Deterministic compensation logic (`FR-17`) must separate or explicitly flag predicted vs. employer-disclosed salaries so CSMs do not treat algorithmic estimates as posted employer budgets. |
| **In-Memory Checkpoint Persistence (`MemorySaver`)** | `MemorySaver` stores checkpoints strictly in process memory (`RAM`). | Interrupted runs (`interrupt()`) cannot survive a full Python/Streamlit server restart or horizontal scaling; acceptable for single-instance demo assessment, with `SqliteSaver`/DB checkpointer noted as a future upgrade. |
| **Streamlit Suitability for Assessment Demo** | Streamlit (`1.68.0`) re-runs the script top-to-bottom on every widget interaction and lacks native multi-user enterprise auth/routing out of the box. | Ideal for a lightweight, Python-only assessment UI and live HITL demo, provided `thread_id`, interrupt state, and brief outputs are stored cleanly in `st.session_state`. |

---

## 6. Final Stack Summary

| Category | Technologies | Status / Classification |
| --- | --- | --- |
| **Mandatory Assessment Technologies** | Python (`3.14.2` in `.venv`), LangGraph (`StateGraph`, `interrupt()`, `Command(resume=...)`, conditional routing), LangChain (`@tool`, `langchain-core`, `langchain-google-genai`), Google Gemini (`gemini-3.5-flash-lite`), Adzuna Jobs API, Pydantic v2, `MemorySaver` | **Mandatory (`P0`)** — Non-negotiable per `docs/PRD.md` §8 and rubric (`80%` core technical weight). |
| **Supporting Technologies** | `python-dotenv`, `requests`, `httpx` / `google-genai` (LLM transport), `tenacity` *(usage pending)*, `pytest` + `pytest-mock`, Git + GitHub (`main` / `develop`), cached `.cache/` probe fixtures; `pandas`/`numpy`/`Jinja2` *(direct usage Decision pending)* | **Supporting (`P0`/`P1`)** — Enables config, secret safety, API calls, resilience, and offline testing (`10%` Code Quality & README). |
| **Recommended UI Components** | Streamlit (`streamlit==1.68.0`) web interface (`FR-24`), plus optional Streamlit deployment (Deliverable 8) | **Recommended (`P1`)** — Facilitates interactive CSM intake, HITL resume walkthrough, and JSON/Markdown download. |
| **Optional Stretch Technologies** | LangGraph `Send` parallel batch fan-out (`FR-26`), LangGraph `Store` cross-thread preference persistence (`FR-28` / `UC-07`) | **Optional Stretch (`P2`)** — Contributes to the `5%` Good-to-have and stretch goals rubric area once `P0`/`P1` are complete. |
