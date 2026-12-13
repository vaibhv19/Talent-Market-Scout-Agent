# Requirements Traceability Matrix: Talent Market Scout Agent

| Document Metadata | Value |
| --- | --- |
| **Product Name** | Talent Market Scout Agent |
| **Organization** | Joveo (AI Enablement Intern Technical Assessment) |
| **Document Path** | `docs/REQUIREMENTS_TRACEABILITY.md` |
| **Source Specification** | `docs/PRD.md` (`Draft — Pending Review`, 2026-12-13) |
| **Target Branch** | `develop` |
| **Status** | Draft — Pre-Implementation Baseline |

> **Implementation Status Disclaimer:** All planned implementation components (`src/talent_scout/...`, Streamlit app, test suites, sample outputs, and technical write-up) documented in this matrix represent **planned work** derived from `docs/PRD.md`. As of this writing, only project scaffolding, configuration templates (`.env.example`, `requirements.txt`), probe scripts (`scripts/probe_adzuna.py`, `scripts/probe_gemini.py`), cached probe payloads (`.cache/`), and documentation (`docs/PRD.md` and `docs/REQUIREMENTS_TRACEABILITY.md`) exist in the repository. No planned requirement is claimed as implemented.

---

## 1. Official Evaluation Rubric

This traceability matrix aligns strictly with Joveo's official assessment evaluation rubric and weights:

| ID | Evaluation Area | Weight |
| --- | --- | --- |
| **A** | Graph architecture and state design | **25%** |
| **B** | Human-in-the-loop and robustness | **20%** |
| **C** | Output quality | **20%** |
| **D** | Prompting and structured output | **15%** |
| **E** | Code quality and README | **10%** |
| **F** | Good-to-have and stretch goals | **5%** |
| **G** | Write-up | **5%** |
| — | **Total** | **100%** |

---

## 2. Requirement Mapping

The matrices below map each official evaluation area and baseline assessment expectation to PRD requirement IDs (`FR-*`, `NFR-*`), planned repository components under `src/talent_scout/`, verification methods, and concrete completion evidence.

### A. Graph Architecture and State Design — 25%

| Evaluation Area | Weight | Assessment Expectations | Corresponding PRD Requirement IDs | Planned Implementation Components | Verification Method | Expected Evidence of Completion |
| --- | --- | --- | --- | --- | --- | --- |
| Graph architecture and state design | 25% | **Typed graph state:** Explicit typed schema with reducers for accumulating postings, messages, clarification history, and run notes. | `FR-01`, `FR-04`, `FR-22`, `NFR-08`, `NFR-10` | `src/talent_scout/schemas/state.py` (TypedDict / Pydantic state schema & reducers) | Static type inspection and unit tests verifying state initialization and reducer updates. | Documented typed state definition in code and state-schema diagram/summary. |
| Graph architecture and state design | 25% | **LangGraph `StateGraph`:** Explicit stateful workflow compiled via `StateGraph`, avoiding opaque single-chain or ad-hoc loops. | `FR-01`–`FR-23`, `NFR-07` | `src/talent_scout/graph.py` (graph builder & compiler) | Graph compilation test and visual graph export (`draw_mermaid` / PNG). | Compiled `StateGraph` module and exported graph visualization showing all nodes and edges. |
| Graph architecture and state design | 25% | **Explicit nodes and conditional edges:** Single-responsibility nodes connected by explicit conditional routing functions. | `FR-02`, `FR-03`, `FR-11`, `FR-12`, `FR-13`, `NFR-07` | `src/talent_scout/nodes/*.py`, `src/talent_scout/graph.py` (routing edge functions) | Integration tests exercising each conditional branch (clear vs. ambiguous, sufficient vs. insufficient, normal vs. >200 batch). | Passing branch-coverage tests and graph edge inspection matching design. |
| Graph architecture and state design | 25% | **Search planning:** Structured query plan defining title variants, location/country mapping, date range, and target posting count. | `FR-05`, `NFR-06`, `NFR-10` | `src/talent_scout/nodes/search_planner.py`, `src/talent_scout/schemas/search.py` | Unit tests verifying generated search-plan fields for clear and clarified requests. | Sample search plan outputs and passing search-planner tests. |
| Graph architecture and state design | 25% | **Adzuna LangChain tool:** Adzuna Jobs API wrapped as a typed LangChain `@tool` invoked with LLM-determined arguments. | `FR-06`, `FR-07`, `FR-08`, `NFR-04`, `NFR-06` | `src/talent_scout/tools/adzuna_tool.py`, `src/talent_scout/nodes/job_fetcher.py` | Mocked `pytest` tests verifying `@tool` schema, credential redaction, and tool-call execution. | `@tool` implementation, tool-call binding logs, and passing mocked tool tests. |
| Graph architecture and state design | 25% | **Posting sufficiency routing:** Conditional check determining whether unique relevant postings meet sufficiency criteria before analysis. | `FR-10`, `FR-11`, `NFR-02` | `src/talent_scout/nodes/post_filter.py` (or dedup/filter node), `src/talent_scout/graph.py` | Unit/integration tests with sparse vs. sufficient mocked datasets verifying routing transitions. | Passing conditional-routing tests demonstrating transition to either broaden or analyse. |
| Graph architecture and state design | 25% | **Maximum two search-broadening retries:** Bounded query-broadening loop capped strictly at 2 retries when results are insufficient or zero. | `FR-12`, `NFR-06`, `NFR-09` | `src/talent_scout/nodes/search_broadener.py` (or planner retry logic), `retry_count` state guard | Mocked loop test forcing empty/sparse responses and asserting retry counter terminates at `<= 2`. | Passing retry-cap test log and Run Notes showing search expansion history capped at 2. |
| Graph architecture and state design | 25% | **Batch analysis above 200 postings:** Conditional routing into bounded batches whenever more than 200 relevant postings are retrieved. | `FR-13`, `FR-14`, `NFR-05` | `src/talent_scout/nodes/skill_extractor.py`, batching utility in `src/talent_scout/services/` | Synthetic fixture test with `>200` postings verifying chunked processing and full aggregation. | Passing `>200` batch-routing test showing all chunks processed without context overflow. |
| Graph architecture and state design | 25% | **`MemorySaver` checkpointing:** Checkpointer attached to compiled graph using `thread_id` configuration for pause/resume persistence. | `FR-03`, `FR-04`, `NFR-01` | `src/talent_scout/graph.py` (`MemorySaver()`), session runner in `src/talent_scout/services/` | End-to-end interrupt/resume test checking checkpoint state continuity across invocations. | Passing checkpointed interrupt/resume test using unique `thread_id`. |

### B. Human-in-the-Loop and Robustness — 20%

| Evaluation Area | Weight | Assessment Expectations | Corresponding PRD Requirement IDs | Planned Implementation Components | Verification Method | Expected Evidence of Completion |
| --- | --- | --- | --- | --- | --- | --- |
| Human-in-the-loop and robustness | 20% | **Request clarity evaluation:** Node assessing whether input `Role` and `Location` are actionable or critically ambiguous. | `FR-01`, `FR-02`, `NFR-10` | `src/talent_scout/nodes/clarity_evaluator.py`, `src/talent_scout/schemas/clarity.py` | Unit tests covering clear requests (`Data Analyst, Bangalore`) and ambiguous ones (`Engineer, Texas`). | Passing clarity-routing test results. |
| Human-in-the-loop and robustness | 20% | **`interrupt()`:** Native LangGraph `interrupt()` call pausing graph execution when clarification is needed. | `FR-03`, `NFR-01` | `src/talent_scout/nodes/clarification.py` | Graph invocation test asserting execution pauses and emits structured interrupt payload. | Execution trace / test confirming `interrupt()` pause payload before external fetch. |
| Human-in-the-loop and robustness | 20% | **`Command(resume=...)`:** Resuming paused execution via `Command(resume=...)` without restarting the graph from scratch. | `FR-04`, `NFR-01` | `src/talent_scout/services/runner.py` (or app controller), `src/talent_scout/nodes/clarification.py` | Integration test invoking graph with `Command(resume=...)` and asserting downstream nodes receive merged answers. | Passing end-to-end HITL `interrupt()` -> `Command(resume=...)` test and sample run. |
| Human-in-the-loop and robustness | 20% | **Thread-based checkpoint recovery:** Persisting pre-interrupt state under `thread_id` so multi-turn resume recovers full context. | `FR-03`, `FR-04`, `FR-22`, `NFR-01`, `NFR-08` | `src/talent_scout/graph.py` (`MemorySaver`), runner thread management | Multi-thread isolation test verifying two concurrent `thread_id` sessions do not overwrite each other. | Passing multi-thread checkpoint recovery test. |
| Human-in-the-loop and robustness | 20% | **One to three clarification questions:** Enforcing between 1 and 3 targeted, non-generic questions per ambiguous request. | `FR-03`, `NFR-10` | `src/talent_scout/schemas/clarity.py` (`min_length=1, max_length=3`), clarity prompt | Pydantic schema constraint tests and prompt-output tests on ambiguous inputs. | Passing validation checks and sample HITL brief showing 1–3 recorded questions. |
| Human-in-the-loop and robustness | 20% | **Vague-answer handling:** Handling terse, partial, or still-vague user answers cleanly (recording assumptions or defaulting safely without crashing). | `FR-04`, `FR-22`, `FR-23`, `NFR-08`, `NFR-09` | `src/talent_scout/nodes/clarification.py`, `src/talent_scout/nodes/search_planner.py` | Unit/integration test passing minimal or `"not sure"` resume payloads and checking Run Notes assumptions. | Passing vague-resume test producing valid search plan and documented assumptions. |
| Human-in-the-loop and robustness | 20% | **API errors and timeouts:** Graceful handling of Adzuna/Gemini HTTP 429/5xx, network failures, and timeouts without credential leaks. | `FR-23`, `NFR-01`, `NFR-04`, `NFR-09` | `src/talent_scout/tools/adzuna_tool.py`, `src/talent_scout/utils/redaction.py`, `src/talent_scout/services/llm.py` | Mocked `requests` / LLM exception tests (timeout, HTTP 429, HTTP 500) checking safe fallback and secret redaction. | Passing error-handling tests confirming zero unhandled crashes and redacted diagnostics. |
| Human-in-the-loop and robustness | 20% | **Zero-result handling:** Graceful recovery after retries when Adzuna returns `count=0` (e.g., `Rust Developer, Indore`), yielding honest low-data output. | `FR-11`, `FR-12`, `FR-23`, `NFR-09` | `src/talent_scout/nodes/search_broadener.py`, `src/talent_scout/nodes/brief_generator.py` | Replay/fixture test using `.cache/adzuna/in_rust_developer_indore.json` verifying retry cap and valid `LOW`-confidence brief. | Passing zero-result test outputting schema-valid brief with data-limitation caveats. |
| Human-in-the-loop and robustness | 20% | **Malformed LLM output:** Catching invalid JSON or Pydantic `ValidationError` from Gemini calls and degrading or recovering cleanly. | `FR-23`, `FR-27`, `NFR-01`, `NFR-10` | `src/talent_scout/services/llm.py`, structured-output wrapper | Mocked LLM test returning malformed JSON / missing fields and verifying clean error capture or recovery. | Passing malformed-output test suite. |

### C. Output Quality — 20%

| Evaluation Area | Weight | Assessment Expectations | Corresponding PRD Requirement IDs | Planned Implementation Components | Verification Method | Expected Evidence of Completion |
| --- | --- | --- | --- | --- | --- | --- |
| Output quality | 20% | **Demand statistics:** Deterministic calculation of analysed postings count (distinct from API total `count`), posting recency, and top employers. | `FR-16`, `FR-22`, `NFR-02`, `NFR-08` | `src/talent_scout/services/analytics.py` | Deterministic unit tests against cached Bangalore/Austin probe fixtures. | Passing demand-math unit tests and verified Section B in sample briefs. |
| Output quality | 20% | **Salary median and middle 50%:** Accurate deterministic median and 25th–75th percentile range in consistent currency/period without inventing missing pay (`D-05` closed ranges only, `D-06` pure-Python linear interpolation, `D-10` predicted excluded from primary stats). | `FR-17`, `NFR-02`, `NFR-09` | `src/talent_scout/services/compensation.py` | Unit tests covering odd/even sample sizes, small samples (`n=0,1,2`), duplicate values, boundary percentiles, single-bound exclusion (`D-05`), predicted exclusion (`D-10`), missing/zero-salary edge cases, and hourly-to-annual normalization. | Passing compensation-math unit tests and verified Section C in sample briefs. |
| Output quality | 20% | **Salary disclosure percentage:** Explicit disclosure coverage rate distinguishing employer-disclosed vs. `salary_is_predicted="1"` records. | `FR-17`, `NFR-02`, `NFR-03` | `src/talent_scout/services/compensation.py` | Fixture tests using Austin (`92%` predicted) and Bangalore (`52%` disclosed) probe structures. | Passing disclosure-split tests and clear predicted-vs-disclosed breakdown in Section C. |
| Output quality | 20% | **Skill extraction and normalization:** Normalized skill names, merged spelling variants, and counting each skill at most once per posting. | `FR-14`, `FR-15`, `NFR-02` | `src/talent_scout/nodes/skill_extractor.py`, `src/talent_scout/services/skills.py` | Unit tests verifying `"PowerBI"`/`"Power BI"` merging and per-posting deduplicated counting. | Passing skill-normalization tests and Section D ranked skill table in sample briefs. |
| Output quality | 20% | **Deduplication:** Removing duplicate postings via ID and normalized `(title, company, location)` prior to analytics and LLM extraction. | `FR-09`, `NFR-02`, `NFR-06` | `src/talent_scout/services/dedup.py` (or `post_filter.py`) | Fixture test using Bangalore probe (`6` duplicate extra records across `5` groups -> `44` unique). | Passing deduplication test and Run Notes funnel counts. |
| Output quality | 20% | **Confidence-tagged insights:** Every insight includes finding, `HIGH`/`MEDIUM`/`LOW` tag (`D-12`), supporting posting count, and traceable evidence. | `FR-18`, `NFR-03`, `NFR-09` | `src/talent_scout/nodes/brief_generator.py`, `src/talent_scout/services/confidence.py`, `src/talent_scout/schemas/brief.py` | Unit confidence tests (`D-12`), Pydantic schema assertions, and sample brief audit verifying non-empty evidence references and valid tags. | Passing confidence tests and sample JSON/Markdown briefs with Section E insights grounded in state postings. |
| Output quality | 20% | **Hiring outlook:** Exactly one classification (`FAVOURABLE`, `COMPETITIVE`, `HARD TO FILL`) via deterministic `D-13` signal derivation with a one-line evidence-backed justification. | `FR-19`, `NFR-03`, `NFR-10` | `src/talent_scout/services/outlook.py`, `src/talent_scout/schemas/brief.py` (`Literal["FAVOURABLE", "COMPETITIVE", "HARD TO FILL"]`), brief synthesis | Deterministic outlook derivation tests (`D-13`), enum/Literal validation, and manual review of sample briefs. | Passing outlook derivation tests and verified Section G in sample briefs. |
| Output quality | 20% | **Recommendations:** Evidence-grounded `effective_role` job title, min-3 `P25–P75` salary band or `"Insufficient disclosed salary data"` (`D-05`, `D-10`, `D-14`), and max-5 normalized technical JD skills (`D-03`, `D-14`). | `FR-19`, `NFR-03` | `src/talent_scout/nodes/brief_generator.py`, `src/talent_scout/schemas/brief.py` | Unit recommendation guardrail tests (`D-14`) and review of sample briefs for internal consistency between Sections B–D and Section F. | Passing recommendation tests and verified Section F in two sample runs. |
| Output quality | 20% | **Evidence references:** Posting IDs, employer/title labels, or URLs traceable back to actual retrieved postings in Run Notes and Insights. | `FR-18`, `FR-22`, `NFR-03`, `NFR-08` | `src/talent_scout/schemas/brief.py`, `src/talent_scout/nodes/brief_generator.py` | Test asserting insight evidence references are a subset of analysed posting IDs/records in state. | Passing evidence-traceability test and auditable citations in sample briefs. |
| Output quality | 20% | **JSON and Markdown reports:** Dual-format output containing all eight sections (`A`–`H`) cleanly formatted and serializable. | `FR-20`, `FR-21`, `FR-22`, `NFR-08` | `src/talent_scout/services/renderer.py`, `src/talent_scout/schemas/brief.py` | Unit tests verifying JSON serialization round-trip and presence of all Markdown Sections A–H. | Generated `.json` and `.md` sample brief artifacts under `samples/`. |

### D. Prompting and Structured Output — 15%

| Evaluation Area | Weight | Assessment Expectations | Corresponding PRD Requirement IDs | Planned Implementation Components | Verification Method | Expected Evidence of Completion |
| --- | --- | --- | --- | --- | --- | --- |
| Prompting and structured output | 15% | **Gemini prompting:** Clear, non-hallucinatory system/task prompts tailored to `gemini-3.5-flash-lite` for clarity, planning, extraction, and synthesis. | `FR-02`, `FR-05`, `FR-14`, `FR-18`, `FR-19`, `NFR-03` | `src/talent_scout/prompts/*.py` (or prompt templates) | Prompt review plus mocked/live verification ensuring prompts forbid inventing missing data. | Prompt template modules and consistent structured responses in sample runs. |
| Prompting and structured output | 15% | **LLM-driven Adzuna tool arguments:** Binding the Adzuna `@tool` to Gemini so the model selects query arguments (`what`, `where`, `country`, etc.) from the search plan. | `FR-07`, `FR-08`, `NFR-06` | `src/talent_scout/nodes/job_fetcher.py`, `src/talent_scout/tools/adzuna_tool.py` | Unit tests with mocked LLM `tool_calls` verifying valid argument binding and invocation. | Passing tool-calling tests and tool-invocation logs in sample runs. |
| Prompting and structured output | 15% | **Pydantic search-plan schema:** Strict Pydantic v2 model governing search query, title variants, location, date window, and target count. | `FR-05`, `FR-20`, `NFR-10` | `src/talent_scout/schemas/search.py` | Pydantic validation unit tests for valid and invalid search-plan payloads. | Passing schema tests for `SearchPlan`. |
| Prompting and structured output | 15% | **Pydantic skill extraction schema:** Strict Pydantic v2 model for per-posting / batched skill extraction via `.with_structured_output(...)`. | `FR-14`, `FR-20`, `NFR-10` | `src/talent_scout/schemas/skills.py` | Pydantic validation tests and mocked `.with_structured_output(..., include_raw=True)` tests. | Passing skill-schema validation tests. |
| Prompting and structured output | 15% | **Pydantic market brief schema:** Canonical top-level Pydantic v2 schema enforcing Sections `A`–`H`, confidence tags, and Joveo Outlook literals. | `FR-18`, `FR-19`, `FR-20`, `FR-21`, `NFR-10` | `src/talent_scout/schemas/brief.py` | Comprehensive Pydantic tests rejecting invalid outlook tags, missing evidence, or out-of-range summary/field types. | Passing brief-schema validation test suite. |
| Prompting and structured output | 15% | **Structured-output validation and fallback:** Handling `parsing_error` / `ValidationError` safely when `include_raw=True` detects malformed output. | `FR-23`, `FR-27`, `NFR-01`, `NFR-10` | `src/talent_scout/services/llm.py` | Mocked tests injecting malformed raw LLM messages and verifying bounded retry or graceful degradation. | Passing validation-failure and fallback unit tests. |

### E. Code Quality and README — 10%

| Evaluation Area | Weight | Assessment Expectations | Corresponding PRD Requirement IDs | Planned Implementation Components | Verification Method | Expected Evidence of Completion |
| --- | --- | --- | --- | --- | --- | --- |
| Code quality and README | 10% | **Modular package architecture:** Clean separation across `config/`, `schemas/`, `tools/`, `nodes/`, `services/`, `utils/`, `graph.py`, and UI entrypoint. | `NFR-07` | `src/talent_scout/*` package structure | Code structure review verifying cohesive single-purpose modules without circular coupling. | Clean repository tree under `src/talent_scout/`. |
| Code quality and README | 10% | **Type annotations:** Consistent Python type hints across state, schemas, tools, nodes, and services. | `NFR-07`, `NFR-10` | All modules under `src/talent_scout/` and `tests/` | Static inspection / type-checking pass and code review. | Fully type-annotated function signatures and state models. |
| Code quality and README | 10% | **Docstrings:** Concise, accurate docstrings on modules, classes, `@tool` definitions, and key functions. | `NFR-07` | All modules under `src/talent_scout/` | Code review verifying docstring clarity (especially `@tool` docstrings used by Gemini). | Consistent docstrings across public interfaces. |
| Code quality and README | 10% | **Configuration management:** Centralized env loading (`python-dotenv`), `.env.example`, and parameterized `GEMINI_MODEL` / runtime settings. | `FR-06`, `NFR-04`, `NFR-07` | `src/talent_scout/config/settings.py`, `.env.example` | Unit tests verifying settings loading and failure on missing required environment variables. | Passing config tests and up-to-date `.env.example`. |
| Code quality and README | 10% | **Secret protection:** API keys excluded from Git (`.gitignore`), never hardcoded, and redacted from error logs, UI, and Run Notes. | `NFR-04` | `.gitignore`, `src/talent_scout/utils/redaction.py` | Unit tests asserting `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, and `GEMINI_API_KEY` are masked in error strings; `git status` check. | Passing redaction tests and clean public repository history. |
| Code quality and README | 10% | **Unit and integration tests:** Offline `pytest` suite using cached probes, fixtures, and mocks (zero unnecessary live API calls). | `NFR-01`, `NFR-02`, `NFR-06`, `NFR-07` | `tests/unit/*`, `tests/integration/*`, `tests/fixtures/*` | Running `.venv\Scripts\pytest.exe` offline and verifying 100% pass rate. | Clean `pytest` execution output covering analytics, graph routing, HITL, schemas, and error paths. |
| Code quality and README | 10% | **README and setup instructions:** Complete `README.md` with overview, architecture diagram, `venv` + `.env` setup, Streamlit launch, and test commands. | `NFR-07`, `NFR-08` | `README.md` | Fresh-walkthrough review verifying every documented command and path matches the repository. | Completed `README.md` in repository root. |

### F. Good-to-have and Stretch Goals — 5%

| Evaluation Area | Weight | Assessment Expectations | Corresponding PRD Requirement IDs | Planned Implementation Components | Verification Method | Expected Evidence of Completion |
| --- | --- | --- | --- | --- | --- | --- |
| Good-to-have and stretch goals | 5% | **Search-plan approval pause:** Optional HITL `interrupt()` after search planning allowing the CSM to approve or modify queries/filters before Adzuna API calls. | `FR-25`, `NFR-06` | `src/talent_scout/nodes/search_approval.py` (or planner + interrupt gate) | Integration test pausing on search plan and resuming with modified title variants via `Command(resume=...)`. | Passing approval/modification test and Run Notes reflecting plan edits. |
| Good-to-have and stretch goals | 5% | **LangGraph `Send` parallel processing:** Fan-out/fan-in batch analysis using LangGraph `Send` for large (>200) posting sets. | `FR-13`, `FR-26`, `NFR-05` | `src/talent_scout/graph.py` (`Send` edge mapper), `src/talent_scout/nodes/skill_worker.py` | Integration test dispatching parallel `Send` branches over >200 mocked postings and verifying aggregated counts. | Passing parallel `Send` fan-out/fan-in test. |
| Good-to-have and stretch goals | 5% | **Malformed-output retry/fallback:** Automated bounded retry or repair pass when structured LLM output fails Pydantic validation. | `FR-27`, `NFR-01`, `NFR-10` | `src/talent_scout/services/llm.py` | Mocked test failing first LLM response with invalid JSON and succeeding on bounded retry/repair attempt. | Passing retry/repair fallback test. |
| Good-to-have and stretch goals | 5% | **LangGraph `Store`:** Integration of LangGraph `Store` for durable key-value namespace storage outside single-thread checkpoints. | `FR-28` | `src/talent_scout/services/memory_store.py`, `src/talent_scout/graph.py` | Unit/integration test verifying `Store` read/write operations across distinct `thread_id` runs. | Passing `Store` persistence tests. |
| Good-to-have and stretch goals | 5% | **Cross-thread preference persistence:** Remembering CSM preferences (e.g., currency, default location, review toggle) across separate sessions. | `FR-28`, `UC-07` | `src/talent_scout/nodes/preference_loader.py` (or intake/output hooks), Streamlit user profile state | Two-session test: Session 1 stores preference (`INR`), Session 2 (`new thread_id`) recalls default automatically. | Passing cross-session preference test and UI/Run Notes demonstration. |
| Good-to-have and stretch goals | 5% | **Optional deployment:** Live hosted Streamlit application URL (alongside clean local Streamlit interactive UI). | `FR-24` (Deliverable 8) | `app.py` (or `src/talent_scout/ui/app.py`), deployment config | Smoke check of local and (if deployed) public Streamlit app performing intake, HITL resume, and report download. | Working local Streamlit UI (Recommended) and optional live deployment URL in `README.md`. |

### G. Write-up — 5%

| Evaluation Area | Weight | Assessment Expectations | Corresponding PRD Requirement IDs | Planned Implementation Components | Verification Method | Expected Evidence of Completion |
| --- | --- | --- | --- | --- | --- | --- |
| Write-up | 5% | **Architecture explanation:** Clear narrative and diagram of the LangGraph workflow, node responsibilities, and `@tool` integration. | `FR-05`–`FR-21`, `NFR-07` | `docs/TECHNICAL_WRITEUP.md` (or dedicated write-up deliverable) | Review against implemented `src/talent_scout/graph.py`. | Concise one-page technical write-up accurately describing implemented architecture. |
| Write-up | 5% | **State design:** Rationale for typed state schema, reducers, and separating deterministic analytics from LLM synthesis. | `FR-01`–`FR-22`, `NFR-02`, `NFR-10` | `docs/TECHNICAL_WRITEUP.md` | Cross-check against `src/talent_scout/schemas/state.py`. | Write-up section explaining state schema and reducer choices. |
| Write-up | 5% | **HITL implementation:** Explanation of `interrupt()`, `Command(resume=...)`, `MemorySaver`, and 1–3 targeted question design. | `FR-03`, `FR-04`, `FR-25` | `docs/TECHNICAL_WRITEUP.md` | Cross-check against clarity/clarification nodes and demo walkthrough. | Write-up section explaining pause/resume lifecycle. |
| Write-up | 5% | **Failure modes:** Summary of observed Adzuna/Gemini realities (truncated descriptions, 92% predicted US salaries, duplicates, 0-results, malformed JSON) and mitigations. | `FR-09`, `FR-12`, `FR-23`, `NFR-01`, `NFR-09` | `docs/TECHNICAL_WRITEUP.md` | Cross-check against PRD Section 9 and implemented error/degradation logic. | Write-up section detailing failure modes and empirical probe evidence. |
| Write-up | 5% | **Technical trade-offs:** Discussion of choices such as deterministic Python math vs. LLM reasoning, batching/parallelism vs. latency, and Adzuna quota conservation. | `FR-13`, `FR-16`, `FR-17`, `NFR-02`, `NFR-06` | `docs/TECHNICAL_WRITEUP.md` | Technical review for grounded reasoning without exaggerated claims. | Write-up section articulating concrete engineering trade-offs. |
| Write-up | 5% | **Future improvements:** Practical roadmap items beyond assessment scope (e.g., multi-source job APIs, full-JD retrieval, FX API, calibration tuning). | `FR-26`, `FR-28` (plus Section 16 open items) | `docs/TECHNICAL_WRITEUP.md` | Review for alignment with PRD Non-Goals and Pending Design Decisions. | Write-up closing section outlining actionable next steps. |

---

## 3. Requirement Traceability

Every Functional Requirement (`FR-01`–`FR-28`) and Non-Functional Requirement (`NFR-01`–`NFR-10`) from `docs/PRD.md` is explicitly accounted for below. No PRD requirement is omitted.

### 3.1 Functional Requirements Coverage (`FR-01`–`FR-28`)

| PRD ID | Requirement Summary | PRD Priority | Traceability Category | Primary Area | Secondary / Supporting Area(s) | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| **FR-01** | Hiring request intake | Mandatory | Multi-area / Necessary foundational | **A** (25%) | **B** (20%), **G** (5%) | Entry point feeding typed state and clarity evaluation. |
| **FR-02** | Request clarity evaluation | Mandatory | Multi-area | **B** (20%) | **A** (25%), **D** (15%) | Conditional clarity gate + structured clarity prompt. |
| **FR-03** | HITL clarification via `interrupt()` | Mandatory | Multi-area | **B** (20%) | **A** (25%), **G** (5%) | Core HITL mechanism + checkpointing dependency. |
| **FR-04** | Resume execution via `Command(resume=...)` | Mandatory | Multi-area | **B** (20%) | **A** (25%), **G** (5%) | Resumes graph from `MemorySaver` checkpoint. |
| **FR-05** | Search planning | Mandatory | Multi-area | **A** (25%) | **D** (15%), **G** (5%) | Graph node + Pydantic `SearchPlan` structured output. |
| **FR-06** | Real job retrieval through Adzuna API | Mandatory | Multi-area | **A** (25%) | **E** (10%) | Live API retrieval subject to 25-call quota discipline. |
| **FR-07** | Expose jobs API through a LangChain `@tool` | Mandatory | Multi-area | **A** (25%) | **D** (15%), **E** (10%) | Mandatory architectural constraint and tool docstring quality. |
| **FR-08** | LLM-determined tool arguments | Mandatory | Multi-area | **D** (15%) | **A** (25%) | Tool-calling capability exercised in fetcher node. |
| **FR-09** | Deduplicate retrieved postings | Mandatory | Multi-area | **C** (20%) | **G** (5%) | Directly impacts employer/skill/salary accuracy. |
| **FR-10** | Filter irrelevant postings | Mandatory | Direct | **A** (25%) | **C** (20%) | Precedes sufficiency routing and clean analytics. |
| **FR-11** | Evaluate posting sufficiency | Mandatory | Multi-area | **A** (25%) | **B** (20%) | Conditional edge governing broadening vs. analysis. |
| **FR-12** | Broaden searches (max 2 retries) | Mandatory | Multi-area | **A** (25%) | **B** (20%), **G** (5%) | Hard cap of 2 retries protects Adzuna quota and prevents loops. |
| **FR-13** | Batch analysis for >200 postings | Mandatory | Multi-area | **A** (25%) | **F** (5%), **G** (5%) | Mandatory batching path; optionally enhanced via `Send` (`FR-26`). |
| **FR-14** | Extract skills using structured output | Mandatory | Multi-area | **D** (15%) | **C** (20%) | Structured Gemini extraction feeding normalized skill counts. |
| **FR-15** | Merge skill variants & count once per posting | Mandatory | Direct | **C** (20%) | — | Deterministic normalization and per-posting uniqueness rule. |
| **FR-16** | Calculate demand statistics | Mandatory | Multi-area | **C** (20%) | **G** (5%) | Deterministic volume, recency, and top-employer math. |
| **FR-17** | Calculate compensation statistics | Mandatory | Multi-area | **C** (20%) | **G** (5%) | Median, middle 50%, disclosure %, predicted-vs-disclosed split. |
| **FR-18** | Generate confidence-tagged insights | Mandatory | Multi-area | **C** (20%) | **D** (15%) | Every insight requires tag, count, and evidence references. |
| **FR-19** | Generate hiring recommendations | Mandatory | Multi-area | **C** (20%) | **D** (15%) | Suggested title, salary band, JD skills, and Joveo Hiring Outlook. |
| **FR-20** | Produce structured Pydantic output | Mandatory | Multi-area | **D** (15%) | **C** (20%) | Enforces canonical schema across Sections `A`–`H`. |
| **FR-21** | Render JSON and Markdown reports | Mandatory | Direct | **C** (20%) | — | Dual-format deliverable output. |
| **FR-22** | Preserve run notes and evidence references | Mandatory | Multi-area | **C** (20%) | **A** (25%), **B** (20%) | End-to-end audit trail in state and Section `H`. |
| **FR-23** | Handle API failures and malformed LLM responses | Mandatory | Multi-area | **B** (20%) | **D** (15%), **G** (5%) | Core robustness and graceful-degradation requirement. |
| **FR-24** | Support a minimal interactive web interface | Recommended | Necessary / Unweighted UX + Optional Deployment Link | **F** (5%) *(if deployed)* | **B** (20%), **C** (20%) | Streamlit UI is a Recommended deliverable (`PRD` §6/§15) facilitating HITL demos and brief viewing; local UI itself is not a separate rubric percentage beyond supporting B/C and F (deployment). |
| **FR-25** | Search-plan approval or modification before fetching | Recommended | Stretch / Good-to-have | **F** (5%) | **B** (20%), **G** (5%) | Secondary HITL `interrupt()` conserving Adzuna quota. |
| **FR-26** | Parallel batch analysis using LangGraph `Send` | Stretch | Stretch | **F** (5%) | **A** (25%), **G** (5%) | Parallel fan-out upgrade on top of mandatory `FR-13` batching. |
| **FR-27** | Fallback or retry handling for malformed model output | Recommended | Multi-area (Good-to-have + Structured Output) | **F** (5%) | **B** (20%), **D** (15%) | Bounded repair/retry above baseline error capture (`FR-23`). |
| **FR-28** | Remember user preferences across runs using LangGraph `Store` | Stretch | Stretch | **F** (5%) | **G** (5%) | Implements `UC-07` cross-session memory via LangGraph `Store`. |

### 3.2 Non-Functional Requirements Coverage (`NFR-01`–`NFR-10`)

| PRD ID | NFR Category | PRD Priority | Traceability Category | Primary Area | Secondary Area(s) | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| **NFR-01** | Reliability | Mandatory | Multi-area | **B** (20%) | **E** (10%), **D** (15%) | Ensures crash-free error handling and reliable checkpoint recovery. |
| **NFR-02** | Data Accuracy | Mandatory | Multi-area | **C** (20%) | **E** (10%), **G** (5%) | Enforces deterministic Python math and no salary fabrication. |
| **NFR-03** | Evidence Traceability | Mandatory | Multi-area | **C** (20%) | **D** (15%) | Grounds insights and recommendations in retrieved posting references. |
| **NFR-04** | Security & API Key Management | Mandatory | Direct (Cross-cutting) | **E** (10%) | **A** (25%), **B** (20%) | `.env` isolation, gitignore hygiene, and error-message redaction. |
| **NFR-05** | Performance | Recommended | Necessary / Unweighted quality attribute | **A** (25%) *(batching)* | **F** (5%) *(`Send`)* | Practical interactive runtime; not weighted standalone in rubric. |
| **NFR-06** | API Quota Efficiency | Mandatory | Necessary operational constraint + Multi-area | **A** (25%) | **D** (15%), **E** (10%), **F** (5%) | Critical due to 25-call Adzuna budget (~22 remaining); enforces dedup, max-2 retries, and offline mocking. |
| **NFR-07** | Maintainability | Mandatory | Multi-area | **E** (10%) | **A** (25%), **G** (5%) | Clean package modularization, type hints, docstrings, and README. |
| **NFR-08** | Reproducibility | Mandatory | Multi-area | **C** (20%) | **A** (25%), **E** (10%) | Full Run Notes funnel and JSON capture of queries and assumptions. |
| **NFR-09** | Graceful Degradation | Mandatory | Multi-area | **B** (20%) | **C** (20%), **G** (5%) | Valid `LOW`-confidence outputs under zero-result, sparse, or truncated inputs. |
| **NFR-10** | Structured Validation | Mandatory | Multi-area | **D** (15%) | **A** (25%), **B** (20%), **C** (20%) | Pydantic v2 validation at every schema boundary. |

### 3.3 Traceability Summary by Classification
1. **Requirements directly mapped to a primary evaluation criterion:** `FR-10`, `FR-15`, `FR-21`, `NFR-04`.
2. **Requirements supporting multiple evaluation areas:** `FR-01`–`FR-09`, `FR-11`–`FR-14`, `FR-16`–`FR-20`, `FR-22`, `FR-23`, `FR-25`, `FR-27`, `NFR-01`–`NFR-03`, `NFR-06`–`NFR-10`.
3. **Requirements necessary operationally/for deliverables but not explicitly weighted as standalone rubric items:**
   - `FR-24` (Minimal interactive web interface — Recommended UX layer supporting B/C demonstrations and optional F deployment).
   - `NFR-05` (Interactive performance — Recommended runtime hygiene).
   - `NFR-06` (Adzuna quota conservation — Mandatory operational constraint under the 25-call cap / ~22 remaining calls, though not a named rubric row).
4. **Stretch requirements (`5%` Rubric Bucket F):** `FR-26` (`Send` parallel batching) and `FR-28` (`LangGraph Store` cross-session memory), alongside Recommended/Good-to-have items `FR-25` (search-plan approval), `FR-27` (malformed-output repair/retry), and Deliverable 8 (optional live deployment).

---

## 4. Verification Strategy

All development verification must adhere to `PRD` Section 9.4: **prefer cached responses (`.cache/adzuna/`), fixtures, and mocked APIs in `pytest`**; reserve the ~22 remaining live Adzuna calls strictly for final end-to-end validation and generating the two required sample runs.

| Evaluation Area | Weight | Verification Approach & Concrete Evidence |
| --- | --- | --- |
| **A. Graph Architecture & State Design** | **25%** | - **Artifacts:** Graph topology visualization (Mermaid/PNG exported from `StateGraph.get_graph()`) and typed state schema inspection.<br>- **Tests:** Offline `pytest` routing tests verifying clear vs. ambiguous path, sufficiency check, max-2 retry loop termination, `>200` batch branch, and `MemorySaver` `thread_id` persistence.<br>- **Tool Proof:** Mocked `@tool` execution trace showing LLM-selected Adzuna arguments. |
| **B. Human-in-the-Loop & Robustness** | **20%** | - **Tests:** Automated HITL tests calling `graph.invoke(...)` -> asserting `__interrupt__` with 1–3 questions -> resuming via `Command(resume=...)` -> verifying Run Notes.<br>- **Failure Simulation:** Mocked `pytest` cases for Adzuna HTTP 429/500, timeouts, zero-result fixture (`in_rust_developer_indore.json`), vague resume answers, and malformed LLM JSON.<br>- **Demo Evidence:** Live/recorded Streamlit walkthrough showing pause & resume without state loss. |
| **C. Output Quality** | **20%** | - **Math Tests:** Deterministic `pytest` suites using `.cache/adzuna/in_data_analyst_bangalore.json` and `us_software_engineer_austin.json` fixtures verifying dedup counts (6 removed -> 44 unique), median/IQR math, disclosed-vs-predicted split (`92%` predicted flagged), and once-per-posting skill counts.<br>- **Deliverable Evidence:** Two complete sample runs (`samples/*.json`, `samples/*.md`) containing Sections `A`–`H`, confidence tags, Joveo Hiring Outlook, and evidence references. |
| **D. Prompting & Structured Output** | **15%** | - **Schema Tests:** Pydantic v2 unit tests validating `SearchPlan`, `SkillExtractionResult`, and `TalentMarketBrief` (and asserting `ValidationError` on invalid enums, missing citations, or out-of-bounds question counts).<br>- **Mocked LLM Tests:** Tests verifying `.with_structured_output(..., include_raw=True)` parsing and tool-argument generation. |
| **E. Code Quality & README** | **10%** | - **Repo Audit:** Clean `src/talent_scout/` modular layout, type hints, docstrings, `.env.example`, and `.gitignore` protecting secrets.<br>- **Test Run:** Full offline `pytest` suite passing with secret-redaction assertions.<br>- **Docs:** Complete `README.md` verified step-by-step against actual repo commands; public GitHub repository link. |
| **F. Good-to-Have & Stretch Goals** | **5%** | - **Feature Tests:** `pytest` cases for search-plan approval/edit (`FR-25`), `Send` parallel batch aggregation (`FR-26`), malformed-output retry/repair (`FR-27`), and two-session `LangGraph Store` preference recall (`FR-28`).<br>- **Optional Deployment:** Live Streamlit URL verified via browser smoke test (if deployed). |
| **G. Write-up** | **5%** | - **Deliverable:** One-page technical write-up (`docs/TECHNICAL_WRITEUP.md` or PDF/MD deliverable) cross-checked for accuracy against actual code, observed probe data, and recorded demo walkthrough. |

---

## 5. Priority Classification

Implementation priorities (`P0`/`P1`/`P2`) govern **execution sequencing and release gating**, which is distinct from Joveo's **evaluation weights** (`25%`/`20%`/`20%`/`15%`/`10%`/`5%`/`5%`). For example, `FR-24` (Streamlit UI) is `P1` (Recommended) in implementation priority while directly supporting demonstrations of `20%`-weighted HITL (`B`) and `20%`-weighted Output Quality (`C`).

| Implementation Priority | Definition | Mapped PRD Requirements & Deliverables |
| --- | --- | --- |
| **P0 — Mandatory Assessment Requirements** | Core non-negotiable functionality and deliverables required for a valid submission. Cannot be skipped. | `FR-01`–`FR-23`, `NFR-01`–`NFR-04`, `NFR-06`–`NFR-10`; Deliverables 1–7 (Public GitHub repo, `README.md`, `.env.example`, 2 sample runs, 1-page write-up, 2–3 min demo, working application). |
| **P1 — Important Recommended Improvements** | Strongly recommended UX, safety, and quality enhancements that elevate reliability, demo clarity, and reviewer score. | `FR-24` (Streamlit interactive web interface), `FR-25` (Search-plan approval/modification `interrupt()`), `FR-27` (Bounded retry/repair fallback for malformed LLM output), `NFR-05` (Performance optimization); Deliverable 8 (Deployed Streamlit link). |
| **P2 — Stretch Goals & Optional Enhancements** | Bonus architectural capabilities showcasing advanced LangGraph mastery once `P0` and `P1` are stable. | `FR-26` (Parallel batch analysis via LangGraph `Send`), `FR-28` / `UC-07` (Cross-session preference memory via LangGraph `Store`); Deliverable 9. |

---

## 6. Final Summary

### 6.1 Evaluation Coverage Percentage
- **Rubric Specification Coverage:** **100%** of Joveo's official evaluation rubric (`25% + 20% + 20% + 15% + 10% + 5% + 5% = 100%`) is explicitly mapped to PRD requirements, planned components, and verification criteria in this document.
- **Implementation Completion:** **0% implemented** at this documentation baseline (only scaffolding, `.env.example`, `requirements.txt`, probe scripts/caches, `docs/PRD.md`, and `docs/REQUIREMENTS_TRACEABILITY.md` exist).

### 6.2 Critical Requirements That Cannot Be Skipped (`P0` Gatekeepers)
Skipping any of the following breaks mandatory constraints or heavily weighted rubric categories:
1. Explicit LangGraph `StateGraph` with typed state schema, conditional edges, and `MemorySaver` checkpointing (`25%`).
2. Native `interrupt()` + `Command(resume=...)` asking 1–3 targeted clarification questions (`20%`).
3. Adzuna wrapped as a LangChain `@tool` with LLM-determined arguments, max-2 broadening retries, and >200 batch handling (`25%` / `15%`).
4. Deterministic Python calculations for dedup, demand stats, compensation median/IQR, disclosure vs. predicted split, and once-per-posting normalized skills (`20%`).
5. Strict Pydantic v2 structured output schemas with full Sections `A`–`H` rendered in both JSON and Markdown, confidence tags, Joveo Hiring Outlook, and evidence references (`20%` / `15%`).
6. Secret protection (`.env` untracked, error redaction), offline `pytest` suite, `README.md`, 2 sample runs, 1-page write-up, and 2–3 minute demo (`10%` / `5%`).

### 6.3 Recommended Implementation Order
Given Adzuna's remaining budget (~22 live calls), build and test **offline first** before running final live validations:
1. **Phase 1 — Foundation & Schemas (`P0`):** `config/settings.py`, `utils/redaction.py`, Pydantic models (`schemas/state.py`, `search.py`, `skills.py`, `clarity.py`, `brief.py`).
2. **Phase 2 — Deterministic Analytics & Tooling (`P0`):** `services/dedup.py`, `analytics.py`, `compensation.py`, `skills.py`, `renderer.py`, and `tools/adzuna_tool.py`, verified against `.cache/adzuna/` fixtures in `pytest`.
3. **Phase 3 — Core LangGraph Workflow & HITL (`P0`):** Nodes (`clarity_evaluator`, `clarification` with `interrupt()`, `search_planner`, `job_fetcher`, `post_filter`, `search_broadener` max-2 retries, `skill_extractor` with >200 batching, `brief_generator`) wired into `StateGraph` with `MemorySaver`.
4. **Phase 4 — Robustness & Offline E2E Tests (`P0` + `P1`):** Add `FR-27` structured-output repair/retry, error/timeout/zero-result tests, and full mocked HITL `interrupt()`/`Command(resume=...)` integration tests.
5. **Phase 5 — Interactive UI & High-Value Recommended/Stretch Features (`P1` -> `P2`):** Build Streamlit UI (`FR-24`), search-plan approval pause (`FR-25`), `Send` parallel batching (`FR-26`), and LangGraph `Store` preference persistence (`FR-28`).
6. **Phase 6 — Controlled Live Runs & Submission Artifacts (`P0` + `P1`):** Execute minimal intentional live runs (preserving quota) to generate the 2 required sample runs (`samples/`), write `README.md` and the 1-page technical write-up, record the 2–3 minute demo, and optionally deploy Streamlit.

### 6.4 Potential Scoring Risks
| Risk | Affected Rubric Area | Mitigation |
| --- | --- | --- |
| **Exhausting the ~22 remaining Adzuna calls prematurely** | `A` (25%), `B` (20%), `C` (20%) | Enforce offline `pytest` fixtures/mocks for all dev cycles; only run live Adzuna calls for final E2E verification and sample generation. |
| **Treating Adzuna predicted salaries (`92%` in US probe) as disclosed pay** | `C` (20%) | Explicitly split and label `salary_is_predicted="1"` vs. employer-disclosed records in compensation analytics and Section `C`. |
| **Truncated 500-char descriptions skewing skill confidence** | `C` (20%), `D` (15%) | Factor truncation rates into confidence tags (`MEDIUM`/`LOW`) and document in Run Notes rather than overclaiming completeness. |
| **LLM inventing numbers or skipping evidence IDs** | `C` (20%), `D` (15%) | Compute all metrics deterministically in Python; enforce Pydantic non-empty evidence references on every insight. |
| **HITL pause/resume losing state or looping on vague answers** | `B` (20%), `A` (25%) | Require `MemorySaver` + `thread_id`, cap clarification questions at 1–3, and allow graceful progression with recorded assumptions if answers remain brief. |
| **Over-engineering `P2` stretch goals before `P0` tests/docs pass** | `E` (10%), `G` (5%) | Gate `FR-26`/`FR-28` behind full `P0` + `P1` completion and passing offline tests. |
