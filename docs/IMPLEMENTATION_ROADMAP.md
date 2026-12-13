# Phase-Wise Implementation Roadmap: Talent Market Scout Agent

| Document Metadata | Value |
| --- | --- |
| **Product Name** | Talent Market Scout Agent |
| **Organization** | Joveo (AI Enablement Intern Technical Assessment) |
| **Document Path** | `docs/IMPLEMENTATION_ROADMAP.md` |
| **Authoritative Sources** | Official 86-Task Assessment Checklist; `docs/PRD.md`, `docs/REQUIREMENTS_TRACEABILITY.md`, `docs/TECH_STACK.md`, `docs/APP_FLOW.md`, `docs/ARCHITECTURE.md`, `docs/STATE_SCHEMA.md`, `docs/DATA_CONTRACTS.md`, `docs/CONFIDENCE_THRESHOLDS.md`, `docs/HIRING_OUTLOOK_RULES.md`, `docs/SEARCH_SUFFICIENCY_RULES.md`, `docs/NORMALIZATION_RULES.md`, `docs/UI_DESIGN.md` |
| **Target Branch** | `develop` |
| **Status** | Active Execution Spec — **Phases 0–5 (`Tasks 1–48`) Complete; Phases 6–13 (`Tasks 49–86`) Pending** |
| **Last Updated** | 2026-12-13 |

> **Scope & Status Disclaimer:** This document aligns engineering execution strictly to the **official 86-task assessment checklist** (`Tasks 1–12` Phase 0 complete, `Tasks 13–25` Phase 1 complete, `Tasks 26–48` Phases 2–5 complete and verified offline, `Tasks 49–86` pending) grouped into **Phases 0–13** plus the unnumbered **Pre-Implementation Decision Gate**. Unimplemented future tasks remain **PENDING**, and remaining deferred items (`D-07`, `D-08`, `D-11`) retain their deferred status until their target phases (`D-01`–`D-06`, `D-09`–`D-10`, `D-12`–`D-14` are resolved). Zero live Adzuna or Gemini calls are made in verification or documentation reconciliation.

---

## 1. Purpose, Scope, and Assessment Priority Discipline

This roadmap governs execution of all remaining assessment work (`Tasks 26–86`) while preserving architectural fidelity (`PRD.md` §8, `REQUIREMENTS_TRACEABILITY.md`), strict API quota protection (`PRD.md` §9.4), and our strict two-branch Git workflow (`main` and `develop`).

### Assessment Priority Classification (`P0` / `P1` / `P2`)
Consistent with `docs/PRD.md` (§6, §13, §15) and `docs/REQUIREMENTS_TRACEABILITY.md`:
- **`P0 — Mandatory Core Requirements`:** LangGraph `StateGraph`, typed state, `MemorySaver` + `thread_id`, LangChain `@tool`, Gemini `.with_structured_output(...)` & tool calling, mandatory clarification HITL (`interrupt()` / `Command(resume=...)`), dedup/filtering, max-2 broadening, `>200` batching, deterministic Python analytics, Pydantic Sections `A`–`H` JSON/Markdown output, confidence & Joveo Hiring Outlook, robustness/edge handling, offline `pytest` suite, 2 sample runs, `README.md`, 1-page write-up, walkthrough, secret scan, and fresh-clone submission (`Phases 2–8`, `11`, `12 [Tasks 76–79]`, `13`).
- **`P1 — Recommended Enhancements`:** Minimal Streamlit UI (`Task 67`, `FR-24`), second `interrupt()` pause for search-plan approval (`Task 68`, `FR-25`), bounded malformed-output retry/fallback (`Task 70`, `FR-27`), and optional public app deployment (`Task 71`, `Deliverable 8` — recommended when feasible, non-blocking for M2), plus explicitly optional demo video (`Task 80`).
- **`P2 — Stretch Goals`:** Parallel `Send` batch analysis (`Task 69`, `FR-26` — classified as `Stretch` in `PRD.md` §6 and `REQUIREMENTS_TRACEABILITY.md`, positioned inside Phase 9 alongside additional features as a `>200`-batching optimization, distinct from Phase 10 memory) and LangGraph `Store` persistent user preferences (`Tasks 72–73`, `FR-28` / `UC-07`, `Phase 10`).

> **Anti-Scope-Creep Rule:** Core `P0` (`Tasks 26–66`, `74–79`, `81–86`) must complete and verify before Phase 9–10 work begins. Inside Phase 9, `Stretch` (`Task 69` `Send`) and `Optional` deployment (`Task 71`) must never delay required `P1` UI/HITL/repair features (`Tasks 67, 68, 70`) or Milestone M2, and Phase 10 `Stretch` (`Tasks 72–73` `Store`) remains independent of M2 and Phase 11–13 mandatory delivery.

---

## 2. Current Project Baseline

Verified directly against the workspace on branch `develop`:

| Area | Observed Baseline Status |
| --- | --- |
| **Phase 0 (`Tasks 1–12`)** | **COMPLETE** — `.venv` (`Python 3.14.2`), `requirements.txt` (79 pinned packages), `.env.example`, `.gitignore`, package scaffolding (`src/talent_scout/{config,nodes,schemas,services,tools,utils}/__init__.py`, `tests/__init__.py`), `scripts/probe_adzuna.py`, `scripts/probe_gemini.py`. |
| **Phase 1 (`Tasks 13–24`)** | **COMPLETE** — 12 specifications in `docs/`: `PRD.md`, `REQUIREMENTS_TRACEABILITY.md`, `TECH_STACK.md`, `APP_FLOW.md`, `ARCHITECTURE.md`, `STATE_SCHEMA.md`, `DATA_CONTRACTS.md`, `CONFIDENCE_THRESHOLDS.md`, `HIRING_OUTLOOK_RULES.md`, `SEARCH_SUFFICIENCY_RULES.md`, `NORMALIZATION_RULES.md`, `UI_DESIGN.md`. |
| **Phase 1 (`Task 25`)** | **COMPLETE** — `docs/IMPLEMENTATION_ROADMAP.md` approved and actively reconciled across completed Phases 2–5. |
| **Phases 2–5 (`Tasks 26–48`)** | **COMPLETE** — Config/redaction/ISO-4217 allowlist, `AgentState`, `MemorySaver` graph, HITL `interrupt()`/`Command(resume=...)`, Adzuna client/tool/broadening, and Phase 5 batching/skill extraction/normalization/demand/compensation analytics implemented with **`363` offline tests passing**. |
| **Phases 6–13 (`Tasks 49–86`)** | **PENDING** — Brief synthesis/rendering, edge-case hardening, UI, sample runs, `README.md` (`0` bytes), `samples/` (empty), write-up, and submission readiness remain pending. |
| **Adzuna Usage Ledger (`.cache/adzuna/usage.json`)** | `3` of `25` live calls used during probing (`in` Data Analyst Bangalore, `us` Software Engineer Austin, `in` Rust Developer Indore) -> **~22 live calls remaining**. |
| **Gemini Usage Ledger (`.cache/gemini/usage.json`)** | `4` live calls recorded (`1` `gemini-2.5-flash` `GoogleModelNotFoundError`; `3` successful `gemini-3.5-flash-lite` structured-output and 2-step tool probes). Exact remaining quota not assumed. |
| **Cached Offline Fixtures (`.cache/`)** | `.cache/adzuna/{in_data_analyst_bangalore,us_software_engineer_austin,in_rust_developer_indore}.json` and `.cache/gemini/{structured_output,tool_calling}.json`. |
| **Git Repository Branches** | Strictly two branches locally and on `origin`: `main` and `develop` (current `HEAD`: `develop`). |

---

## 3. Implementation Principles

1. **Offline-First Development & Testing (`NFR-06`):** Every client, Pydantic model, LangGraph edge, HITL `interrupt()`/`Command(resume=...)` flow, edge-case handler, and Streamlit screen must be built and verified offline using cached `.cache/` fixtures and mocks first. Zero live API traffic during ordinary development or `pytest` runs.
2. **Progressive Contract & Boundary Validation (`NFR-10`):** Resolve blocking pre-implementation contract updates in the Decision Gate first, define `AgentState` cleanly in `Task 27`, layer phase-specific Pydantic schemas cleanly (`HiringRequest`, `ClarityAssessment`, `SearchPlan`, `PostingRecord`, `PostingSkillExtraction`, `DemandStats`, `CompensationStats`), and validate the complete brief contract in `Task 49`.
3. **Deterministic Python Math Separated from LLM Synthesis (`NFR-02`):** Implement deduplication, filtering, normalization, demand/salary stats, confidence scoring, and qualitative hiring outlook rules deterministically in Python; restrict Gemini to planning, tool arguments, skill extraction, and prose synthesis grounded in state evidence.
4. **Core Before Additional Features (`P0` -> `P1` -> `P2`):** Lock down `Phases 2–8` (`Tasks 26–66`) with passing offline unit and HITL tests at Milestone M1 before adding Streamlit/plan-approval/deployment (`Phase 9`) or `Store` stretch memory (`Phase 10`).

---

## 4. Pre-Implementation Decision Gate *(Not an Assessment Task — No Task ID)*

Tracked decision items **`D-01`–`D-14`** are recorded explicitly below. **This gate is NOT assigned to `Task 26` or any numbered checklist task** (`Task 26` is strictly the Config loader). Deferred downstream items remain pending until their target phases.

### 4.1 Blocking Pre-Coding Decisions (Resolve & Update Specs Before Coding Affected Components)

| ID | What Needs Deciding | Why It Matters | Blocks Initial Coding? | Affected Phase(s) & Task(s) | Can Defer Safely? |
| --- | --- | --- | --- | --- | --- |
| **D-01** | **Extend `PostingRecord.salary_period` to all six periods — RESOLVED — User approved** (`hourly`, `daily`, `weekly`, `monthly`, `annual`, `unknown`; `"annual"` canonical, not `"yearly"`) | Prevents schema/validation conflicts between `PostingRecord` ingestion and `NORMALIZATION_RULES.md` salary conversion. | **Resolved — User approved** — `DATA_CONTRACTS.md` (§2C), `NORMALIZATION_RULES.md` (§2.3), and `UI_DESIGN.md` (§14) updated with all six values (`"annual"` canonical). | `Phase 4` (`Task 37` Adzuna mapping), `Phase 5` (`Task 48` Salary stats), `Phase 6` (`Task 49` Brief schemas) | **Resolved before `Phase 4/5`** — specs updated for `Task 37`, `Task 48`, and `Task 49`. |
| **D-02** | **Complete offline ISO-4217 currency allowlist — RESOLVED — User approved** (static local ISO-4217 alphabetic allowlist in `src/talent_scout/config/currencies.py`; format regex alone is insufficient) | Guarantees currency validation rejects invalid codes like `"XYZ"` offline with **zero** third-party currency dependencies or external API/FX lookups (`NORMALIZATION_RULES.md` §2.2, `TECH_STACK.md` §2.1). | **Resolved — User approved** — `TECH_STACK.md` (§2.1), `NORMALIZATION_RULES.md` (§2.2, §5, §8), and `src/talent_scout/config/currencies.py` implement the frozen static ISO-4217 allowlist (`ISO_4217_ALLOWLIST_VERSION`). | `Phase 2` (`Task 26` Config loader), `Phase 5` (`Task 48` Salary stats) | **Resolved before `Phase 2`** — static allowlist implemented in `Task 26` (`currencies.py`) and consumed in `Task 48` (`compensation.py`). |
| **D-03** | **Soft-skill persistence vs. normalization-boundary omission — RESOLVED (Option A: Separate persisted soft-skill bucket)** | Prevents `count_normalized_skills()` (`soft_skills` bucket) from lacking a valid state/brief destination (`NORMALIZATION_RULES.md` §5.1). | **Resolved (Option A)** — `STATE_SCHEMA.md` (`normalized_soft_skill_counts`), `DATA_CONTRACTS.md` (`TalentMarketBrief.soft_skills`), and `NORMALIZATION_RULES.md` updated with strict technical/soft separation. | `Phase 2` (`Task 27` Typed graph state), `Phase 5` (`Task 46` Skill merging), `Phase 6` (`Task 49`), `Phase 9` (`Task 67` Web UI) | **Resolved before `Task 27`** — specs updated for `Task 27`, `Task 46`, and `Task 49`. |
| **D-04** | **Pagination & fetch-cap policy — RESOLVED — User approved (Option A)** (`target_posting_count=50`, `results_per_page=50`, max `1` page per retrieval attempt, no automatic pagination) | Controls Adzuna request consumption per run so development & live samples never exhaust quota (`~22` remaining calls); additional retrieval happens only through explicitly bounded search broadening. | **Resolved — User approved (Option A)** — `IMPLEMENTATION_ROADMAP.md`, `DATA_CONTRACTS.md` (§2B), `SEARCH_SUFFICIENCY_RULES.md` (§10.2), `ARCHITECTURE.md` (§9), and `APP_FLOW.md` (§10) updated. | `Phase 4` (`Task 36` Search plan, `Task 37` Adzuna client, `Task 40` Fetch node, `Task 42–43`), `Phase 5` (`Task 44`) | **Resolved before `Phase 4`** — specs aligned for `Tasks 36–40` & `44`. |

### 4.2 Implementation-Time & Deferred Stretch Decisions

| ID | What Needs Deciding | Why It Matters | Blocks Initial Coding? | Affected Phase(s) & Task(s) | Can Defer Safely? |
| --- | --- | --- | --- | --- | --- |
| **D-05** | **Single-bound salary inclusion policy — RESOLVED — User approved** (**Closed salary ranges only** for primary compensation statistics: both `salary_min` and `salary_max` must be present and valid) | Prevents distorted point estimates from open-ended single bounds. **Distinction:** Incomplete single-bound or no-bound postings are still **retained faithfully in the posting dataset** (`PostingRecord`), never fabricating missing bounds, while excluding them from `median_salary`, `p25_salary`, `p75_salary`, and IQR calculations. | **Resolved — User approved** — `IMPLEMENTATION_ROADMAP.md`, `DATA_CONTRACTS.md`, and `NORMALIZATION_RULES.md` aligned. | `Phase 5` (`Task 48` Salary stats), `Phase 7` (`Task 61`) | **Resolved before `Phase 5` (`Task 48`) — User approved**. |
| **D-06** | **Percentile calculation method — RESOLVED — User approved** (**Pure-Python linear interpolation**) | Standardizes `p25_salary`, `median_salary`, and `p75_salary` deterministically (`pos = (n - 1) * (pct / 100.0)` over sorted values; $n=0 \implies \text{None}$, $n=1 \implies x_1$; no NumPy/Pandas added solely for percentiles; tested across odd/even sizes, small samples, duplicates, boundary percentiles). | **Resolved — User approved** — `IMPLEMENTATION_ROADMAP.md`, `NORMALIZATION_RULES.md`, `TECH_STACK.md`, `ARCHITECTURE.md`, and `REQUIREMENTS_TRACEABILITY.md` aligned. | `Phase 5` (`Task 48` Salary stats) | **Resolved before `Phase 5` (`Task 48`) — User approved**. |
| **D-07** | **Clarification re-ask round cap** (`1` round proposed vs. bounded multi-round follow-up for unusable answers) | Prevents infinite clarification loops while clarifying UX on terse replies (`APP_FLOW.md` §4). | No | `Phase 3` (`Tasks 32–35`), `Phase 7` (`Task 60`) | **Yes** — defer until `Phase 3` (`Tasks 33–35` coding). |
| **D-08** | **Search-plan approval default (`Task 68` / `FR-25`)** (`plan_approval_enabled=False` in `STATE_SCHEMA` vs. `True` default in UI/interactive runs) | Balances uninterrupted execution vs. protecting remaining Adzuna quota. | No | `Phase 9` (`Task 67` Web UI, `Task 68` Second pause) | **Yes** — defer until `Phase 9` (`Tasks 67–68`). |
| **D-09** | **Broadening location hierarchy & synonym strategy — RESOLVED — User approved (Option A: Purely Deterministic Curated Tables + Deterministic Constraint Parsing)** (`LOCATION_EXPANSION_HIERARCHY` within same `country_code`, `SAFE_ROLE_SYNONYMS` for Retry 1, `PARENT_DISCIPLINE_MAP` for Retry 2, deterministic `EssentialConstraints`, max `2` broadening retries, **no Gemini fallback**, **no speculative location or role expansion**) | Governs `Retry 1` & `Retry 2` query expansion behavior (`SEARCH_SUFFICIENCY_RULES.md`). **Rationale & trade-offs:** Guarantees zero extra Gemini latency/quota and 100% deterministic, offline-testable broadening; trade-off is that unlisted niche titles or smaller locations stop early cleanly rather than generating speculative expansions. | **Resolved — User approved (Option A)** — `IMPLEMENTATION_ROADMAP.md` and `SEARCH_SUFFICIENCY_RULES.md` aligned; canonical Task 43 implementation in `broadening.py` & `filtering.py`. | `Phase 4` (`Task 36` Search plan, `Task 41` Filtering, `Task 43` Broaden search), `Phase 7` (`Task 58`) | **Resolved in `Phase 4` (`Task 43`) — User approved (Option A)**. |
| **D-10** | **Predicted salary display policy — RESOLVED — User approved** (**Predicted salaries must remain excluded from primary salary statistics**) | Ensures algorithmic estimates (`salary_is_predicted=True`, `92%` in US Austin probe) never enter primary `median_salary`, `p25_salary`, `p75_salary`, or IQR calculations or mix into employer-disclosed distributions; retained separately for auditing/counts/coverage (`explicit labelling mandatory if ever displayed separately later`). | **Resolved — User approved** — `IMPLEMENTATION_ROADMAP.md`, `DATA_CONTRACTS.md`, `NORMALIZATION_RULES.md`, and `UI_DESIGN.md` aligned. | `Phase 5` (`Task 48`), `Phase 7` (`Task 61`), `Phase 9` (`Task 67`) | **Resolved before `Phase 5` (`Task 48`) — User approved**. |
| **D-11** | **LangGraph `Store` preference schema (`FR-28`)** (`InMemoryStore` vs. persistent backend, namespace & session key) | Required for cross-thread preference persistence without leaking across users. | No | `Phase 10` (`Tasks 72–73` Persistent user preferences) | **Yes (Stretch)** — defer completely until `Phase 10` (`Tasks 72–73`) after `P0` + `P1` pass. |
| **D-12** | **Confidence calibration — RESOLVED — User approved** (conjunctive gates: `HIGH >=30` & `>=70%` & strong; `MEDIUM >=10` & `>=40%` & >=moderate; `LOW` otherwise; deterministic skill `>=50%`/`>=25%` & demand `>=70%`/`>=40%` consistency rules; IQR/median `0.50`/`1.00`; truncation `>=90%` LOW / `70–89.9%` max MEDIUM; `(predicted+unknown)/salary_available > 0.25` max MEDIUM; overall `HIGH` iff all 3 core dimensions `HIGH`, `MEDIUM` when `>=2/3` core dimensions `MEDIUM`/`HIGH` and `>=10` postings; one-way narrative downgrade only) | Guarantees deterministic, audit-ready `MarketInsight.confidence` and `overall_confidence` tags without LLM confidence inflation (`CONFIDENCE_THRESHOLDS.md` retains post-validation recalibration distinct from official Joveo corporate standards). | **Resolved — User approved** — `CONFIDENCE_THRESHOLDS.md`, `PRD.md` (§10.1, §16.1), `DATA_CONTRACTS.md`, `REQUIREMENTS_TRACEABILITY.md`, and `IMPLEMENTATION_ROADMAP.md` aligned. | `Phase 6` (`Task 51` Insights & confidence), `Task 49` | **Resolved before `Phase 6` (`Tasks 49, 51`) — User approved**. |
| **D-13** | **Hiring outlook signal derivation & classification — RESOLVED — User approved** (deterministic observed-sample thresholds for `demand_pressure`, `employer_competition`, `skill_specialization_signal`, disclosed-only `compensation_pressure`, 6-condition `has_positive_evidence_of_abundance`, and preserved `HARD TO FILL` / `COMPETITIVE` / `FAVOURABLE` precedence; zero postings remain `COMPETITIVE`; no external salary benchmarks) | Enables 100% deterministic `OutlookSignals` computation from Phase 5 stats while clarifying signals reflect the observed posting sample (and employer competition vs. candidate competition) rather than actual labour supply (`HIRING_OUTLOOK_RULES.md`). | **Resolved — User approved** — `HIRING_OUTLOOK_RULES.md`, `PRD.md` (§11.1, §16.2), `DATA_CONTRACTS.md`, `REQUIREMENTS_TRACEABILITY.md`, and `IMPLEMENTATION_ROADMAP.md` aligned. | `Phase 6` (`Task 53` Hiring outlook) | **Resolved before `Phase 6` (`Task 53`) — User approved**. |
| **D-14** | **Hiring recommendation evidence policies — RESOLVED — User approved** (`recommended_salary_band`: min `3` closed-range disclosed records in consistent currency/period using `P25–P75`, below `3` returns exact `"Insufficient disclosed salary data"`, transparent equal-bound reporting if `P25 == P75`; `suggested_job_title`: clarified `effective_role` primary without silently changing scope, scalar schema preserved; `skills_to_emphasize`: max `5` technical skills descending by `posting_count` from `TalentMarketBrief.skills`, soft skills excluded per `D-03`, `[]` allowed in `degraded_zero`) | Prevents thin-sample salary band fabrication (`D-05`, `D-10`), title drift, and ungrounded or soft-skill-contaminated JD recommendations (`PRD` §5F). | **Resolved — User approved** — `DATA_CONTRACTS.md` (§2F, §3), `PRD.md` (§5F), `REQUIREMENTS_TRACEABILITY.md`, and `IMPLEMENTATION_ROADMAP.md` aligned. | `Phase 6` (`Tasks 49, 52` Brief & recommendations) | **Resolved before `Phase 6` (`Tasks 49, 52`) — User approved**. |

---

## 5. Phase-by-Phase Implementation Plan (`Phases 0–13`)

### Phase 0: Environment and Initial Verification (`Tasks 1–12`) — **COMPLETE**
- **Status:** **COMPLETE**
- **Tasks Covered:** `Tasks 1–12` *(Setup and initial verification)*.
- **Verified Baseline Artifacts:** `.venv` (`Python 3.14.2`), `requirements.txt`, `.env.example`, `.gitignore`, empty package tree (`src/talent_scout/*`, `tests/__init__.py`), `scripts/probe_adzuna.py`, `scripts/probe_gemini.py`, and `.cache/` probe snapshots + usage ledgers (`3` Adzuna calls, `4` Gemini calls).

---

### Phase 1: Planning and Specifications (`Tasks 13–25`) — **IN REVIEW (`Task 25` Incomplete)**
- **Status:** `Tasks 13–24` **COMPLETE**; `Task 25` **NOT YET COMPLETE** *(Pending review and approval of this roadmap)*.
- **Tasks Covered:** `Tasks 13–25` (`PRD`, `RTM`, `TECH_STACK`, `APP_FLOW`, `ARCHITECTURE`, `STATE_SCHEMA`, `DATA_CONTRACTS`, `CONFIDENCE_THRESHOLDS`, `HIRING_OUTLOOK_RULES`, `SEARCH_SUFFICIENCY_RULES`, `NORMALIZATION_RULES`, `UI_DESIGN`, and `IMPLEMENTATION_ROADMAP`).
- **Exit Gate to Proceed:** User approval of `Task 25` (`IMPLEMENTATION_ROADMAP.md`) plus explicit resolution of blocking Pre-Implementation Decision Gate items (`D-01`–`D-04`, updating impacted specification docs where resolved prior to dependent coding).
- **Git Checkpoint:** `docs: finalize implementation roadmap and pre-coding contract alignment` on **`develop`**. *(Do not merge to `main` yet; keep on `develop`.)*

---

### Phase 2: Configuration and Graph Foundation (`Tasks 26–30`)
- **Priority:** `Mandatory (P0)`
- **Objective:** Establish environment configuration loading, secret redaction, core typed `AgentState` + reducers, end-to-end stubbed `StateGraph`, `MemorySaver` + `thread_id` execution, and the initial request `intake` node.
- **Tasks Covered:**
  - **Task 26** — Config loader for API keys and model name
  - **Task 27** — Typed graph state
  - **Task 28** — StateGraph with stub nodes, running end to end
  - **Task 29** — Compile with MemorySaver checkpointer and thread_id
  - **Task 30** — Intake node
- **Prerequisites:** Phase 1 complete (`Task 25` complete); `D-02` **RESOLVED — User approved** (static offline ISO-4217 allowlist in `src/talent_scout/config/currencies.py`); `D-03` **RESOLVED (Option A)** (`STATE_SCHEMA.md` `normalized_soft_skill_counts` ready for `Task 27`).
- **Expected Modules:** `src/talent_scout/config/settings.py`, `src/talent_scout/utils/redaction.py`, `src/talent_scout/schemas/state.py`, `src/talent_scout/schemas/request.py`, `src/talent_scout/nodes/request_intake.py`, `src/talent_scout/graph.py`.
- **Offline-First & API Protection:** Config unit tests load dummy test keys via monkeypatch/env overrides without reading `.env` secrets or making any HTTP/LLM calls; stubbed `StateGraph` runs completely offline end-to-end.
- **Acceptance Criteria & Phase DoD:**
  1. `Task 26`: Missing `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, or `GEMINI_API_KEY` raises clear redacted errors; `GEMINI_MODEL` parameterizes cleanly; offline currency allowlist (`D-02`) loads cleanly.
  2. `Task 27`–`29`: Typed `AgentState` with replay-safe reducers compiles into `StateGraph` with `MemorySaver()` and persists thread checkpoints across distinct `thread_id` values.
  3. `Task 30`: Intake node validates `HiringRequest` (`Role`, `Location`, optional fields) and rejects blank required inputs cleanly.
- **Verification:** `tests/unit/test_config.py`, `tests/unit/test_state_and_reducers.py`, `tests/integration/test_stub_graph_memorysaver.py` (all 100% offline).
- **Git Checkpoint:** Commit on **`develop`** (`feat: add config loader, typed state, MemorySaver graph skeleton, and intake node`). **Remain on `develop`.**

---

### Phase 3: Human-in-the-Loop Clarification (`Tasks 31–35`)
- **Priority:** `Mandatory (P0)`
- **Objective:** Implement Gemini-powered clarity assessment, conditional ambiguity routing, native LangGraph `interrupt()` for `1–3` clarification questions, `Command(resume=...)` state resumption, and graceful vague-answer fallback.
- **Tasks Covered:**
  - **Task 31** — Clarity assessment
  - **Task 32** — Conditional edge for clarity
  - **Task 33** — Interrupt to ask the user
  - **Task 34** — Resume using Command
  - **Task 35** — Handle vague or incomplete clarification answers
- **Prerequisites:** Phase 2 (`Tasks 26–30`); resolve `D-07` (clarification round cap) before finalizing conditional re-ask logic.
- **Expected Modules:** `src/talent_scout/schemas/clarity.py`, `src/talent_scout/prompts/clarity.py`, `src/talent_scout/services/llm.py` *(offline-mockable wrapper)*, `src/talent_scout/nodes/clarity_evaluator.py`, `src/talent_scout/nodes/clarification.py`.
- **Offline-First & API Protection:** Develop and test `clarity_evaluator` using mocked `ChatGoogleGenerativeAI.with_structured_output(...)` fixtures covering clear (`Data Analyst, Bangalore`) and ambiguous (`Engineer, Texas`) cases—zero live Gemini calls.
- **Acceptance Criteria & Phase DoD:**
  1. Clear requests bypass `interrupt()` via conditional edge (`Task 32`).
  2. Ambiguous requests pause via `interrupt()` surfacing `1–3` targeted questions (`Task 33`), preserve pre-interrupt state in `MemorySaver` (`thread_id`), and resume downstream via `Command(resume=...)` without duplicate side effects (`Task 34`).
  3. Terse/vague answers (e.g., `"software"`, `"not sure"`) merge partial context, record `clarification_assumptions` in `AgentState`, and never crash or loop infinitely (`Task 35`).
- **Verification:** `tests/unit/test_clarity.py`, `tests/integration/test_clarification_hitl.py` (mocked LLM).
- **Git Checkpoint:** Commit on **`develop`** (`feat: implement clarity evaluator and HITL interrupt/resume clarification flow`). **Remain on `develop`.**

---

### Phase 4: Search Planning and Retrieval (`Tasks 36–43`)
- **Priority:** `Mandatory (P0)`
- **Objective:** Implement structured search planning with pre-call country validation, the Adzuna client with bounded retry/backoff, LangChain `@tool` binding, Gemini tool-call fetch execution, deduplication/filtering, sufficiency routing, and max-2 search broadening.
- **Tasks Covered:**
  - **Task 36** — Search plan node
  - **Task 37** — Adzuna client
  - **Task 38** — Retry with backoff
  - **Task 39** — Expose jobs API as @tool and bind it to the model
  - **Task 40** — Fetch node: model decides tool arguments, tool calls are executed
  - **Task 41** — Deduplicate and filter irrelevant postings
  - **Task 42** — Conditional routing based on sufficient postings or another fetch
  - **Task 43** — Broaden search, with a maximum of two retries
- **Prerequisites:** Phases 2–3; `D-01` (**RESOLVED — User approved**), `D-04` (**RESOLVED — User approved, Option A**), and `D-09` (**RESOLVED — User approved, Option A**: deterministic curated hierarchy, synonym/parent maps & `EssentialConstraints`, no Gemini fallback) satisfied across `Task 36`–`43`.
- **Expected Modules:** `src/talent_scout/schemas/search.py`, `src/talent_scout/schemas/posting.py`, `src/talent_scout/services/location_resolver.py`, `src/talent_scout/tools/adzuna_client.py`, `src/talent_scout/tools/adzuna_tool.py`, `src/talent_scout/nodes/search_planner.py`, `src/talent_scout/nodes/job_fetcher.py`, `src/talent_scout/services/dedup.py`, `src/talent_scout/services/filtering.py`, `src/talent_scout/services/sufficiency.py`, `src/talent_scout/nodes/post_filter.py`, `src/talent_scout/nodes/search_broadener.py`.
- **Offline-First & API Protection:**
  - `Tasks 37–40` test strictly against mocked `requests.get` / mocked Gemini `tool_calls` replaying `.cache/adzuna/*.json` (`Bangalore`, `Austin`, `Indore`).
  - `Task 38` retry/backoff logic is verified via offline mocked HTTP 429/5xx/timeout tests; **automatic retries against live Adzuna remain disabled in development** without explicit user approval (`PRD` §9.4, ~22 calls remaining).
  - Multi-page automatic pagination is disabled (`D-04` **RESOLVED — User approved, Option A**: default `target_posting_count=50`, max `1` page per retrieval attempt; additional retrieval only via bounded broadening).
- **Acceptance Criteria & Phase DoD:**
  1. Unsupported countries fail pre-validation cleanly without sending invalid HTTP requests.
  2. `@tool` schema binds to model; `job_fetcher` executes tool args, tracks `api_requests_made` vs. `pages_fetched`, and stores batches by `retrieval_key`.
  3. Bangalore fixture removes `6` duplicates -> `44` unique before sufficiency check; `retry_count` enforces `<= 2` with strict `Retry 1` / `Retry 2` separation and `EssentialConstraints` locks (`SEARCH_SUFFICIENCY_RULES.md`).
- **Verification:** `tests/unit/test_adzuna_client_retry.py`, `tests/unit/test_dedup_sufficiency.py`, `tests/integration/test_retrieval_broadening_loop.py` (all mocked/cached).
- **Git Checkpoint:** Commit on **`develop`** (`feat: add search planner, Adzuna @tool retrieval, dedup, and bounded broadening`). **Remain on `develop`.**

---

### Phase 5: Retrieval Processing and Analytics (`Tasks 44–48`)
- **Priority:** `Mandatory (P0)`
- **Objective:** Implement `>200`-posting batch routing, structured Gemini skill extraction, deterministic skill merging (`<= 1` per posting + variant audit), and deterministic demand and salary statistics.
- **Tasks Covered:**
  - **Task 44** — Batch postings when more than 200
  - **Task 45** — Extract skills per posting using structured output
  - **Task 46** — Merge batches, count skills once per posting, merge spelling variants
  - **Task 47** — Demand statistics
  - **Task 48** — Salary statistics
- **Prerequisites:** Phases 2–4; `D-01` (**RESOLVED — User approved**), `D-02` (**RESOLVED — User approved**: static offline ISO-4217 allowlist), `D-03` (**RESOLVED — Option A**), `D-05` (**RESOLVED — User approved**: closed salary ranges only for primary stats), `D-06` (**RESOLVED — User approved**: pure-Python linear interpolation), and `D-10` (**RESOLVED — User approved**: predicted salaries excluded from primary stats) satisfied before `Phase 5` (`Task 46` / `Task 48`).
- **Expected Modules:** `src/talent_scout/schemas/skills.py`, `src/talent_scout/schemas/analytics.py`, `src/talent_scout/prompts/skill_extraction.py`, `src/talent_scout/nodes/skill_extractor.py`, `src/talent_scout/services/batching.py`, `src/talent_scout/services/skill_normalization.py`, `src/talent_scout/services/demand_analytics.py`, `src/talent_scout/services/compensation.py`, `src/talent_scout/nodes/analytics.py`.
- **Offline-First & API Protection:** `Task 45` extraction tests mock Gemini `.with_structured_output(..., include_raw=True)` responses and `.cache/gemini/structured_output.json`. `Tasks 44`, `46`, `47`, `48` run 100% in-memory on cached `.cache/adzuna/*.json` and synthetic `>200` fixtures.
- **Acceptance Criteria & Phase DoD:**
  1. `>200` postings split deterministically into bounded chunks (`MAX_UNBATCHED_POSTINGS = 200`, `DEFAULT_EXTRACTION_BATCH_SIZE = 50`) and merge cleanly without losing records (`degraded_zero` skips extraction).
  2. Skill normalization enforces `SKILL_ALIAS_MAP_VERSION`, 6-pair literal + folded disjointness, soft-skill `D-03` **Option A** separation (`normalized_soft_skill_counts` kept separate from technical `normalized_skill_counts`), duplicate `posting_id` rejection/pre-merge, and `posting_count <= total_postings_analysed`.
  3. Demand & compensation compute exact Bangalore (`44` unique, `40.91%` post-dedup disclosed `18/44` [`52%` pre-dedup raw `26/50`] with `unknown` period safely excluded, `>=90%` truncated) and Austin (`>50%` / `92%` probe predicted) stats with `bool`/`NaN`/`inf` rejection, explicit > inferred currency precedence (`D-02`), `currency_mismatch_excluded` in `salary_basis_note`, closed-range disclosed-only (`D-05`, `D-10` Resolved) median/P25/P75/IQR via pure-Python linear interpolation (`D-06` Resolved), and `0`-posting safety.
- **Verification:** `tests/unit/test_batching.py`, `tests/unit/test_skill_extraction.py`, `tests/unit/test_skill_normalization.py`, `tests/unit/test_demand_analytics.py`, `tests/unit/test_compensation_analytics.py` (all 100% offline).
- **Git Checkpoints:** Committed sequentially on **`develop`** (`68bf4ef` Task 44, `61d0bcd` Task 45, `68669b0` Task 46, `5a6c396` Task 47, `b7714da` Task 48). **Remain on `develop`.**

---

### Phase 6: Brief Generation and Evidence (`Tasks 49–56`)
- **Priority:** `Mandatory (P0)`
- **Objective:** Implement Pydantic brief contracts, grounded brief synthesis (summary, confidence-tagged insights, recommendations, deterministic/grounded Hiring Outlook, full Run Notes), JSON/Markdown rendering, and strict evidence traceability + Adzuna attribution.
- **Tasks Covered:**
  - **Task 49** — Pydantic models for the final brief
  - **Task 50** — Summary generation
  - **Task 51** — Insights with confidence and posting count
  - **Task 52** — Recommendations
  - **Task 53** — Hiring outlook
  - **Task 54** — Run notes
  - **Task 55** — JSON and Markdown rendering
  - **Task 56** — Evidence traceability and Adzuna attribution
- **Prerequisites:** Phase 5 (`Tasks 44–48`); `D-01` (**RESOLVED — User approved**), `D-03` (**RESOLVED — Option A — `TalentMarketBrief.soft_skills`**), `D-05`, `D-06`, `D-10`, **`D-12`** (confidence calibration), **`D-13`** (hiring outlook signal derivation), and **`D-14`** (recommendation evidence policies) (**all RESOLVED — User approved**).
- **Expected Modules:** `src/talent_scout/schemas/brief.py`, `src/talent_scout/services/confidence.py`, `src/talent_scout/services/outlook.py`, `src/talent_scout/prompts/brief_synthesis.py`, `src/talent_scout/nodes/brief_generator.py`, `src/talent_scout/services/renderer.py`, `src/talent_scout/nodes/report_renderer.py`, `src/talent_scout/services/runner.py`.
- **Offline-First & API Protection:** `brief_generator` tests mock Gemini structured output and validate `TalentMarketBrief` against deterministic outputs from `CONFIDENCE_THRESHOLDS.md` and `HIRING_OUTLOOK_RULES.md`.
- **Acceptance Criteria & Phase DoD:**
  1. `TalentMarketBrief` validates Sections `A`–`H` strictly; `MarketInsight.confidence` follows conjunctive quantity/coverage/consistency + truncation/predicted caps (`CONFIDENCE_THRESHOLDS.md`).
  2. `hiring_outlook` selects exactly `FAVOURABLE`, `COMPETITIVE`, or `HARD TO FILL` with a single-line route-accurate justification (`HIRING_OUTLOOK_RULES.md`).
  3. All `evidence_references` (`posting_id`, `redirect_url`) trace back to `filtered_postings`, Adzuna attribution is explicit (`Task 56`), and JSON/Markdown render identically (`Task 55`).
- **Verification:** `tests/unit/test_brief_schema.py`, `tests/unit/test_confidence_outlook.py`, `tests/unit/test_renderer.py`, `tests/integration/test_brief_generation.py`.
- **Git Checkpoint:** Commit on **`develop`** (`feat: complete TalentMarketBrief synthesis, confidence/outlook rules, rendering, and traceability`). **Remain on `develop`** (proceed to Edge Cases & Quality before first `main` merge M1).

---

### Phase 7: Edge Cases and Robustness (`Tasks 57–63`)
- **Priority:** `Mandatory (P0)` (`NFR-01`, `NFR-09`, `FR-23`)
- **Objective:** Harden all runtime error, sparse/zero-result, truncation, predicted-salary, >200-batch, API failure, and LLM quota/malformed-output paths so the agent degrades gracefully or fails cleanly with redacted diagnostics.
- **Tasks Covered:**
  - **Task 57** — Handle more than 200 postings
  - **Task 58** — Handle niche roles and small locations
  - **Task 59** — Handle zero results and unsupported countries
  - **Task 60** — Handle vague requests and clarification answers
  - **Task 61** — Handle salary-data issues
  - **Task 62** — Handle API failures
  - **Task 63** — Handle LLM quota errors and malformed output
- **Prerequisites:** Phases 2–6 (`Tasks 26–56`).
- **Expected Modules:** Hardening updates across `tools/adzuna_client.py`, `services/llm.py`, `nodes/post_filter.py`, `nodes/brief_generator.py`, `services/compensation.py`, plus `tests/integration/test_edge_cases.py`.
- **Offline-First & API Protection:** All 7 robustness tasks are exercised using synthetic `>200` posting sets, `.cache/adzuna/in_rust_developer_indore.json`, mocked HTTP 429/5xx/timeouts, and corrupted/malformed Gemini mock responses—zero live API calls.
- **Acceptance Criteria & Phase DoD:**
  1. `>200` posting run batches without context overflow (`Task 57`).
  2. Sparse/niche (`1–9` postings) and `0`-result (`Indore`) queries enforce `LOW` confidence + zero fabricated stats (`Tasks 58–59`), and unsupported countries halt pre-request (`Task 59`).
  3. Vague clarification replies (`Task 60`), missing/zero/predicted/mixed-currency/unknown-period salaries (`Task 61`), Adzuna HTTP failures (`Task 62`), and Gemini quota/malformed JSON (`Task 63`) never produce unhandled tracebacks or leak secrets (`NFR-04`).
- **Verification:** `tests/integration/test_edge_cases.py` covering all scenarios `Tasks 57–63`.
- **Git Checkpoint:** Commit on **`develop`** (`fix: harden edge cases for >200 batches, zero results, salary edge cases, and API/LLM failures`). **Remain on `develop`** until Phase 8 tests & cleanup complete.

---

### Phase 8: Testing and Code Quality (`Tasks 64–66`)
- **Priority:** `Mandatory (P0)` (`NFR-07`, `Rubric E 10%`)
- **Objective:** Consolidate comprehensive unit and mocked HITL pause/resume test suites and perform thorough code cleanup (type hints, docstrings, modularity, zero dead code).
- **Tasks Covered:**
  - **Task 64** — Unit tests
  - **Task 65** — Pause/resume tests using mocked LLM
  - **Task 66** — Code cleanup
- **Prerequisites:** Phase 7 (`Tasks 57–63`).
- **Expected Modules:** `tests/unit/*`, `tests/integration/test_hitl_mocked_e2e.py`, `tests/fixtures/*` (sanitized from `.cache/`), refactored cleanups across `src/talent_scout/`.
- **Offline-First & API Protection:** Full `.venv\Scripts\pytest.exe` suite must execute 100% offline with zero network calls and zero `.cache/` ledger mutation.
- **Acceptance Criteria & Phase DoD:**
  1. All unit suites (config, redaction, schemas, reducers, dedup, sufficiency, skill norm, demand, compensation, confidence, outlook, renderer) pass `100%` offline (`Task 64`).
  2. Full graph HITL pause/resume integration tests (clear vs. ambiguous `interrupt()` -> `Command(resume=...)` -> Run Notes) pass with mocked LLM & Adzuna (`Task 65`).
  3. All modules have consistent type annotations, docstrings, clean helper extraction, and zero credential exposure (`Task 66`).
- **Verification:** Clean run of `.venv\Scripts\pytest.exe -v`.
- **Git Checkpoint:** Commit on **`develop`** (`test: complete offline unit/HITL suite and code cleanup`), then **MERGE `develop` -> `main` (Stability Milestone M1: Verified Offline `P0` Core Agent)**, then immediately return to `develop`.

---

### Phase 9: Additional Application Features (`Tasks 67–71`)
- **Priority:** `Recommended (P1)` required core (`Tasks 67, 68, 70`), `Recommended / Optional Deliverable 8` non-blocking (`Task 71`), and `Stretch (P2)` non-blocking (`Task 69` — `FR-26` `Send` per `PRD.md` §6 & `REQUIREMENTS_TRACEABILITY.md`).
- **Objective:** Build the minimal Streamlit web UI (`docs/UI_DESIGN.md`), second optional HITL pause for pre-fetch search-plan approval (`FR-25`), and bounded retry/fallback for malformed LLM output (`FR-27`); optionally layer `Stretch` `Send` parallel batch execution (`Task 69`) and platform deployment (`Task 71`) without blocking M2 completion.
- **Tasks Covered:**
  - **Task 67** — Minimal web UI *(Recommended `P1`, `FR-24`)*
  - **Task 68** — Second pause for search-plan approval *(Recommended `P1`, `FR-25`)*
  - **Task 69** — Send parallel analysis *(Stretch `P2`, `FR-26` — non-blocking for M2)*
  - **Task 70** — Retry/fallback for malformed output *(Recommended `P1`, `FR-27`)*
  - **Task 71** — Deploy the application *(Recommended `P1` / Optional `Deliverable 8` — non-blocking for M2)*
- **Prerequisites:** Phase 8 / Milestone M1 passing cleanly on `develop`/`main`; decide `D-08` (UI default for `FR-25` toggle) during `Tasks 67–68`.
- **Expected Modules:** `app.py` / `src/talent_scout/ui/{app,components,styles}.py`, `src/talent_scout/nodes/search_approval.py`, `src/talent_scout/services/llm.py` (`FR-27` bounded repair), optional `src/talent_scout/nodes/skill_worker.py` (`Task 69` `Send`), `tests/ui/test_streamlit_app.py`.
- **Offline-First & API Protection:** UI tests use `streamlit.testing.v1.AppTest` with mocked `runner.py`; `Task 68` plan approval defaults safely and allows cancelling with `0` Adzuna calls; `Task 69` (`Send`) tests run offline on `>200` mocked batches.
- **Acceptance Criteria & Phase DoD:**
  1. **M2 Blocking (`Tasks 67, 68, 70`):** Streamlit app supports intake validation (`0` API calls on blank input), clarification HITL resume, pre-fetch `SearchPlan` approve/edit/cancel (`Task 68`), tabs (`Market Brief`, `Evidence & Audit`, `Export`), `.md`/`.json` downloads (`Task 67`), and bounded malformed-output repair fallback (`Task 70`).
  2. **Non-Blocking Stretch (`Task 69`):** If implemented, `Send` parallel workers aggregate idempotently without violating `<= 1` skill per posting.
  3. **Non-Blocking Optional Deployment (`Task 71`):** App runs cleanly locally; live hosted deployment config is verified only if pursued without delaying `Phase 11` sample runs, using platform secret storage with zero committed keys.
- **Verification:** `tests/ui/test_streamlit_app.py`, `tests/integration/test_plan_approval.py`, `tests/unit/test_llm_repair.py` *(required for M2)*; `tests/integration/test_send_parallel.py` *(if `Task 69` implemented)* — all offline.
- **Git Checkpoint:** Commit on **`develop`** (`feat: add Streamlit UI, search-plan approval, and bounded output repair`), then **MERGE `develop` -> `main` (Stability Milestone M2: Verified `P0` + Core `P1` [`Tasks 67, 68, 70`] Complete; `Task 69` `Send` and `Task 71` deployment non-blocking)**, then return to `develop`.

---

### Phase 10: Persistent User Preferences — Stretch (`Tasks 72–73`)
- **Priority:** `Stretch (P2)` (`FR-28`, `UC-07`, `Deliverable 9`) — *Must not delay Phases 2–9 or Phases 11–13*
- **Objective:** Implement cross-session CSM preference persistence via LangGraph `Store` (`D-11`) and verify preferences load automatically across separate `thread_id` runs.
- **Tasks Covered:**
  - **Task 72** — Store user preferences
  - **Task 73** — Verify stored preferences in a new thread
- **Prerequisites:** Phase 9 (`M2`); resolve `D-11` (`Store` backend & namespace schema).
- **Expected Modules:** `src/talent_scout/services/memory_store.py`, `src/talent_scout/nodes/preference_hooks.py` (`preference_loader` / `preference_saver`), `tests/integration/test_store_preferences.py`, optional sidebar preferences panel in Streamlit UI (`UI_DESIGN.md` §4).
- **Offline-First & API Protection:** `Tasks 72–73` verify cross-thread persistence cleanly in offline mocked `pytest` runs (`thread_id_1` saves `currency="INR"`, `thread_id_2` recalls `currency="INR"`).
- **Acceptance Criteria & Phase DoD:** Explicit user inputs always override stored defaults; stored preferences apply safely and are logged in `RunNotes.assumptions`.
- **Verification:** `tests/integration/test_store_preferences.py` (offline multi-thread verification).
- **Git Checkpoint:** Commit on **`develop`** (`feat: add cross-session preference memory via LangGraph Store`). **Remain on `develop`.**

---

### Phase 11: Sample Runs (`Tasks 74–75`)
- **Priority:** `Mandatory (P0)` (`Deliverable 4`)
- **Objective:** Execute and save two complete end-to-end sample market briefs (Markdown + JSON) demonstrating clear execution and interactive HITL clarification against live Adzuna & Gemini APIs.
- **Tasks Covered:**
  - **Task 74** — Clear-request sample run *(e.g., `Data Analyst, Bangalore`)*
  - **Task 75** — Ambiguous-request sample run *(e.g., `Engineer, Texas` with HITL `interrupt()` / `Command(resume=...)`)*
- **Prerequisites:** Full offline pipeline + UI passing 100% tests; **EXPLICIT USER APPROVAL obtained prior to invoking live Adzuna & Gemini calls**; verify `.cache/adzuna/usage.json` budget before execution.
- **Expected Artifacts:** `samples/data_analyst_bangalore.md`, `samples/data_analyst_bangalore.json`, `samples/engineer_texas_hitl.md`, `samples/engineer_texas_hitl.json`.
- **Live API Quota Protection:**
  - Confirm remaining Adzuna quota in `.cache/adzuna/usage.json` (`~22` calls left) before each run.
  - Keep `plan_approval_enabled=True` or verify query parameters before dispatch; keep auto live retries disabled unless explicitly approved; target `<= 2–4` Adzuna calls per sample run so sufficient buffer remains for `Task 84` unseen live run rehearsal.
- **Acceptance Criteria & Phase DoD:** Both runs produce schema-valid Sections `A`–`H` JSON and Markdown outputs with accurate Run Notes, evidence citations, honest truncation/predicted caveats, and zero leaked secrets.
- **Verification:** Schema validation (`TalentMarketBrief.model_validate_json`) on both `samples/*.json` files + manual quality audit.
- **Git Checkpoint:** Commit on **`develop`** (`docs: add verified clear and ambiguous HITL sample run outputs`). **Remain on `develop`** pending final docs & submission checks.

---

### Phase 12: Documentation and Demonstration (`Tasks 76–80`)
- **Priority:** `Mandatory (P0)` (`Tasks 76–79`, `Deliverables 2, 5, 6`) + `Optional` (`Task 80`)
- **Objective:** Author `README.md`, execute the one-page technical write-up (`Task 77`) and one-page write-up completion/finalization (`Task 78`) grounded in implemented architecture & sample evidence, and prepare the 2–3 minute walkthrough (`Task 79`), plus optional demo video (`Task 80`).
- **Tasks Covered:**
  - **Task 76** — README
  - **Task 77** — One-page write-up
  - **Task 78** — One-page write-up completion/finalization
  - **Task 79** — 2–3 minute walkthrough
  - **Task 80** — Optional running demo video *(Explicitly Optional — must not block mandatory submission)*
- **Prerequisites:** Phase 11 sample runs (`Tasks 74–75`) so `README.md` and the one-page write-up document exact observed behavior, graph topology, and real sample insights.
- **Expected Artifacts:** `README.md`, `docs/TECHNICAL_WRITEUP.md`, `docs/assets/graph_topology.mmd` (exported from `StateGraph`), walkthrough script/notes (and optional video link if `Task 80` completed).
- **Offline-First & API Protection:** `Task 79`/`80` walkthroughs should rely on offline mock mode or recorded live sample artifacts unless user explicitly approves spending 1–2 buffered Adzuna calls during live demo.
- **Acceptance Criteria & Phase DoD:** Every setup/run/test command in `README.md` runs verbatim in `.venv`; write-up accurately covers graph architecture, state design, HITL, failure modes, trade-offs, and future improvements cleanly within 1 page (`5%` Rubric G).
- **Git Checkpoint:** Commit on **`develop`** (`docs: complete README, finalized one-page write-up, and demo notes`). **Remain on `develop`.**

---

### Phase 13: Submission Readiness (`Tasks 81–86`)
- **Priority:** `Mandatory (P0)` (`Deliverables 1, 3`)
- **Objective:** Perform final security/secret scan, prepare PDF export, verify fresh-clone reproducibility, finalize public GitHub links, complete offline rehearsal prep and (only with explicit user approval) rehearse one unseen live run (`Task 84`), confirm codebase walkthrough readiness (`Task 85`), and submit (`Task 86`).
- **Tasks Covered:**
  - **Task 81** — Scan for secrets and prepare PDF
  - **Task 82** — Fresh-clone verification
  - **Task 83** — Public repository and submission links
  - **Task 84** — Rehearse an unseen live run *(Offline preparation/checks separate from user-approved live execution)*
  - **Task 85** — Be able to explain every file and component
  - **Task 86** — Submit
- **Prerequisites:** Phase 12 (`Tasks 76–80`); all prior phases passing.
- **Task 84 Offline Preparation vs. Live Rehearsal Separation:**
  - *Offline Prep & Verification (`0` live calls):* Verify `.cache/adzuna/usage.json` budget, confirm clean fresh-clone execution (`Task 82`) against mocked/offline test mode, and prepare the unseen rehearsal query checklist.
  - *Live Rehearsal Execution (User Approval Gate):* Execute a single unseen live query end-to-end against Adzuna + Gemini **only after obtaining explicit user approval** confirming acceptable remaining Adzuna/Gemini quota; if live approval is not granted, do not run live calls.
- **Expected Artifacts & Checks:** Clean `git ls-files` confirming `.env`, `.venv/`, `.cache/` excluded; fresh-directory clone + `pip install -r requirements.txt` + offline `pytest` pass; compiled write-up PDF (`Task 81`); verified public GitHub repo & optional live URL (`Task 83`).
- **Acceptance Criteria & Phase DoD:** Zero secrets across entire Git history; fresh-clone offline `pytest` `100%` green; offline rehearsal checks verified cleanly and (when user-approved) unseen live rehearsal succeeds within quota; every module and design trade-off explainable cleanly.
- **Git Checkpoint:** Final polish commit on **`develop`** if needed (`chore: finalize submission verification and secret scan`), then **final MERGE `develop` -> `main` (Stability Milestone M3: Final Submission-Ready Release)** before `Task 86` Submit, keeping `main` and `develop` clean and synchronized.

---

## 6. Dependency Map & Sequencing Rationale

```mermaid
flowchart LR
    P0["Phase 0: Env & Probes\nTasks 1–12 [COMPLETE]"] --> P1["Phase 1: Specs & Roadmap\nTasks 13–24 Complete | Task 25 Review"]
    P1 --> DG{{"Pre-Impl Decision Gate\nResolve D-01..D-04 + Update Docs\n(No Task ID)"}}

    DG --> P2["Phase 2: Config, State, Graph, Intake\nTasks 26–30"]
    P2 --> P3["Phase 3: HITL Clarification\nTasks 31–35"]
    P3 --> P4["Phase 4: Search Plan & Adzuna Retrieval\nTasks 36–43"]
    P4 --> P5["Phase 5: Batching, Skills & Analytics\nTasks 44–48"]
    P5 --> P6["Phase 6: Brief Gen, Render & Evidence\nTasks 49–56"]
    P6 --> P7["Phase 7: Edge Cases & Robustness\nTasks 57–63"]
    P7 --> P8["Phase 8: Unit/HITL Tests & Cleanup\nTasks 64–66"]

    P8 --> M1{{"Milestone M1\nMerge develop -> main\nCore P0 Complete"}}
    M1 --> P9["Phase 9: Additional Features\nTasks 67–68, 70 Core P1 | 69 Stretch | 71 Opt Deploy"]
    P9 --> M2{{"Milestone M2\nMerge develop -> main\nP0 + Core P1 (67, 68, 70)"}}
    M2 --> P10["Phase 10: User Preferences Stretch\nTasks 72–73"]

    M2 --> P11["Phase 11: Controlled Live Sample Runs\nTasks 74–75 (User Approval Required)"]
    P10 -. "Optional if completed before samples" .-> P11
    P11 --> P12["Phase 12: Docs & Demo\nTasks 76–79 Mandatory | Task 80 Opt"]
    P12 --> P13["Phase 13: Submission Readiness\nTasks 81–86"]
    P13 --> M3{{"Milestone M3\nMerge develop -> main\nFinal Submission"}}
```

### Critical Architectural Sequencing Notes
1. **Unnumbered Decision Gate Precedes Code (`D-01`–`D-04` — All Resolved):** `D-01` (**RESOLVED — User approved** 6-period `PostingRecord.salary_period`), `D-02` (**RESOLVED — User approved** static offline ISO-4217 allowlist), `D-03` (**RESOLVED — Option A** separate persisted soft skills), and `D-04` (**RESOLVED — User approved, Option A** single-page `50`-posting cap, no auto-pagination) are all finalized in the specs before Phase 4 coding—and are **not** assigned to numbered checklist tasks.
2. **Progressive Schema Implementation (`Task 27` -> `Task 49`):** `Task 27` defines typed `AgentState` (`state.py`) in Phase 2 using forward-compatible contracts populated incrementally across Phase 2 (`HiringRequest`), Phase 3 (`ClarityAssessment`), Phase 4 (`SearchPlan`, `PostingRecord`), Phase 5 (`PostingSkillExtraction`, `DemandStats`, `CompensationStats`), and finalized in Phase 6 (`Task 49`: `TalentMarketBrief`).
3. **Offline First Through Phase 10, Controlled Live Traffic Only in Phase 11 & Task 84:** All Adzuna/Gemini calls in Phases 2–10 use mocks/cached `.cache/` fixtures; `Task 38` retry/backoff tests run on mocked failures without hitting live Adzuna quota.
4. **Core Before Stretch Isolation:** `Phase 10` (`Tasks 72–73` `Store`) connects cleanly after `M2` so optional stretch persistence never blocks `P0` sample runs (`Phase 11`) or mandatory documentation (`Phase 12`).

---

## 7. Complete Task-to-Phase Traceability Matrix (`Tasks 1–86`)

Every official task ID from **`1` through `86`** is represented **exactly once** below with its official classification and status:

| Task ID | Official Task Description / Scope | Phase | Priority / Classification | Status | Key Dependency | Deliverable / Acceptance Criterion |
| --- | --- | --- | --- | --- | --- | --- |
| **Task 1** | Setup & initial verification (1/12): repo initialization & baseline | Phase 0 | Mandatory (`P0`) | **COMPLETE** | — | Git repo initialized (`main`/`develop`). |
| **Task 2** | Setup & initial verification (2/12): virtual environment setup | Phase 0 | Mandatory (`P0`) | **COMPLETE** | Task 1 | Isolated `.venv` (`Python 3.14.2`). |
| **Task 3** | Setup & initial verification (3/12): dependency pinning (`requirements.txt`) | Phase 0 | Mandatory (`P0`) | **COMPLETE** | Task 2 | Pinned dependencies verified. |
| **Task 4** | Setup & initial verification (4/12): environment template & secret hygiene | Phase 0 | Mandatory (`P0`) | **COMPLETE** | Task 1 | `.env.example`, `.gitignore` protecting `.env`. |
| **Task 5** | Setup & initial verification (5/12): package & test scaffolding | Phase 0 | Mandatory (`P0`) | **COMPLETE** | Task 1 | `src/talent_scout/*` & `tests/__init__.py`. |
| **Task 6** | Setup & initial verification (6/12): credential setup verification | Phase 0 | Mandatory (`P0`) | **COMPLETE** | Task 4 | Keys configured in gitignored `.env`. |
| **Task 7** | Setup & initial verification (7/12): Adzuna probe script implementation | Phase 0 | Mandatory (`P0`) | **COMPLETE** | Tasks 3, 6 | `scripts/probe_adzuna.py` (dry-run default). |
| **Task 8** | Setup & initial verification (8/12): Adzuna baseline probes (3 markets) | Phase 0 | Mandatory (`P0`) | **COMPLETE** | Task 7 | Cached JSON payloads + `usage.json` (`3/25`). |
| **Task 9** | Setup & initial verification (9/12): Gemini probe script implementation | Phase 0 | Mandatory (`P0`) | **COMPLETE** | Tasks 3, 6 | `scripts/probe_gemini.py`. |
| **Task 10** | Setup & initial verification (10/12): Gemini structured/tool probes | Phase 0 | Mandatory (`P0`) | **COMPLETE** | Task 9 | `gemini-3.5-flash-lite` verified + `usage.json` (`4` calls). |
| **Task 11** | Setup & initial verification (11/12): probe empirical baseline capture | Phase 0 | Mandatory (`P0`) | **COMPLETE** | Tasks 8, 10 | Observed truncation/predicted/zero-result facts. |
| **Task 12** | Setup & initial verification (12/12): pre-PRD workspace readiness check | Phase 0 | Mandatory (`P0`) | **COMPLETE** | Tasks 1–11 | Clean `develop` baseline ready for specs. |
| **Task 13** | Planning & specs: Product Requirements Document (`docs/PRD.md`) | Phase 1 | Mandatory (`P0`) | **COMPLETE** | Phase 0 | Reviewed `PRD.md` (`FR-01`–`28`, `NFR-01`–`10`). |
| **Task 14** | Planning & specs: Requirements Traceability Matrix (`REQUIREMENTS_TRACEABILITY.md`) | Phase 1 | Mandatory (`P0`) | **COMPLETE** | Task 13 | 100% evaluation rubric (`A`–`G`) mapping. |
| **Task 15** | Planning & specs: Tech Stack (`docs/TECH_STACK.md`) | Phase 1 | Mandatory (`P0`) | **COMPLETE** | Task 14 | Verified dependency & trade-off justification. |
| **Task 16** | Planning & specs: Application Flow (`docs/APP_FLOW.md`) | Phase 1 | Mandatory (`P0`) | **COMPLETE** | Task 15 | Scenarios A–C & conditional routing specs. |
| **Task 17** | Planning & specs: System Architecture (`docs/ARCHITECTURE.md`) | Phase 1 | Mandatory (`P0`) | **COMPLETE** | Task 16 | Graph topology, nodes, MemorySaver lifecycle. |
| **Task 18** | Planning & specs: State Schema (`docs/STATE_SCHEMA.md`) | Phase 1 | Mandatory (`P0`) | **COMPLETE** | Task 17 | Field-by-field `AgentState` & reducers. |
| **Task 19** | Planning & specs: Data Contracts (`docs/DATA_CONTRACTS.md`) | Phase 1 | Mandatory (`P0`) | **COMPLETE** | Task 18 | Pydantic v2 model boundaries (`A`–`H`). |
| **Task 20** | Planning & specs: Confidence Thresholds (`docs/CONFIDENCE_THRESHOLDS.md`) | Phase 1 | Mandatory (`P0`) | **COMPLETE** | Task 19 | Deterministic `HIGH`/`MEDIUM`/`LOW` thresholds. |
| **Task 21** | Planning & specs: Hiring Outlook Rules (`docs/HIRING_OUTLOOK_RULES.md`) | Phase 1 | Mandatory (`P0`) | **COMPLETE** | Task 20 | `FAVOURABLE`/`COMPETITIVE`/`HARD TO FILL` rules. |
| **Task 22** | Planning & specs: Search Sufficiency Rules (`docs/SEARCH_SUFFICIENCY_RULES.md`) | Phase 1 | Mandatory (`P0`) | **COMPLETE** | Task 21 | Threshold `10` + Retry 1 / Retry 2 stage separation. |
| **Task 23** | Planning & specs: Normalization Rules (`docs/NORMALIZATION_RULES.md`) | Phase 1 | Mandatory (`P0`) | **COMPLETE** | Task 22 | Salary/skill normalization & disjoint aliases. |
| **Task 24** | Planning & specs: UI Design (`docs/UI_DESIGN.md`) | Phase 1 | Mandatory doc / `FR-24` UX spec | **COMPLETE** | Task 23 | Streamlit UI specification & HITL flows. |
| **Task 25** | Phase-wise implementation roadmap with Git workflow | Phase 1 | Mandatory (`P0`) | **COMPLETE** | Task 24 | This `docs/IMPLEMENTATION_ROADMAP.md` approved & reconciled. |
| **Task 26** | Config loader for API keys and model name | Phase 2 | Mandatory (`P0`) | **COMPLETE** | Decision Gate (`D-02` RESOLVED — User approved) + Task 25 | Typed env loader + secret redaction + offline ISO-4217 allowlist (`currencies.py`, `test_config.py`). |
| **Task 27** | Typed graph state | Phase 2 | Mandatory (`P0`) | **COMPLETE** | Decision Gate (`D-03` RESOLVED — Option A) + Task 26 | `AgentState` (`state.py`, including `normalized_soft_skill_counts`) + replay-safe reducers (`test_state_and_reducers.py`). |
| **Task 28** | StateGraph with stub nodes, running end to end | Phase 2 | Mandatory (`P0`) | **COMPLETE** | Task 27 | `StateGraph` (`graph.py`) executing offline end-to-end. |
| **Task 29** | Compile with MemorySaver checkpointer and thread_id | Phase 2 | Mandatory (`P0`) | **COMPLETE** | Task 28 | Compiled graph with `MemorySaver()` & thread isolation tests. |
| **Task 30** | Intake node | Phase 2 | Mandatory (`P0`) | **COMPLETE** | Tasks 27–29 | `request_intake` (`HiringRequest` -> initial `AgentState`). |
| **Task 31** | Clarity assessment | Phase 3 | Mandatory (`P0`) | **COMPLETE** | Task 30 | `clarity_evaluator` (`ClarityAssessment`, `1–3` questions). |
| **Task 32** | Conditional edge for clarity | Phase 3 | Mandatory (`P0`) | **COMPLETE** | Task 31 | Graph edge routing clear -> planner, ambiguous -> clarification. |
| **Task 33** | Interrupt to ask the user | Phase 3 | Mandatory (`P0`) | **COMPLETE** | Task 32 | `clarification` pauses cleanly with `interrupt()`. |
| **Task 34** | Resume using Command | Phase 3 | Mandatory (`P0`) | **COMPLETE** | Task 33 | `Command(resume=...)` restores `thread_id` & merges answers. |
| **Task 35** | Handle vague or incomplete clarification answers | Phase 3 | Mandatory (`P0`) | **COMPLETE** | Task 34 + (`D-07`) | Safe default assumptions logged without infinite re-asks. |
| **Task 36** | Search plan node | Phase 4 | Mandatory (`P0`) | **COMPLETE** | Tasks 31–35 + (`D-04` & `D-09` RESOLVED — User approved, Option A) | `search_planner` generates validated `SearchPlan` + resolves country. |
| **Task 37** | Adzuna client | Phase 4 | Mandatory (`P0`) | **COMPLETE** | Tasks 26, 36 + (`D-01` & `D-04` RESOLVED — User approved) | Offline-mockable `requests` client + `PostingRecord` mapper. |
| **Task 38** | Retry with backoff | Phase 4 | Mandatory (`P0`) | **COMPLETE** | Task 37 | Bounded HTTP retry/backoff tested on mocks (disabled on live dev). |
| **Task 39** | Expose jobs API as @tool and bind it to the model | Phase 4 | Mandatory (`P0`) | **COMPLETE** | Tasks 37–38 | Typed LangChain `@tool` bound via `.bind_tools(...)`. |
| **Task 40** | Fetch node: model decides tool arguments, tool calls are executed | Phase 4 | Mandatory (`P0`) | **COMPLETE** | Tasks 36, 39 | `job_fetcher` executes tool calls & populates `raw_retrieval_batches`. |
| **Task 41** | Deduplicate and filter irrelevant postings | Phase 4 | Mandatory (`P0`) | **COMPLETE** | Task 40 | `post_filter` removes duplicates + irrelevant rows (`44` unique baseline). |
| **Task 42** | Conditional routing based on sufficient postings or another fetch | Phase 4 | Mandatory (`P0`) | **COMPLETE** | Task 41 | Conditional sufficiency edge (`>=10` vs. broaden vs. degraded). |
| **Task 43** | Broaden search, with a maximum of two retries | Phase 4 | Mandatory (`P0`) | **COMPLETE** | Task 42 + (`D-09` RESOLVED — User approved, Option A) | `search_broadener` enforces deterministic Option A (`LOCATION_EXPANSION_HIERARCHY`, `SAFE_ROLE_SYNONYMS`, `PARENT_DISCIPLINE_MAP`, `EssentialConstraints`), strict Retry 1/2 separation, max `2` retries, and no Gemini fallback. |
| **Task 44** | Batch postings when more than 200 | Phase 5 | Mandatory (`P0`) | **COMPLETE** | Task 42 + (`D-04` RESOLVED — User approved) | Batching helper (`batching.py`) & `>200`-posting chunk splitter (`68bf4ef`). |
| **Task 45** | Extract skills per posting using structured output | Phase 5 | Mandatory (`P0`) | **COMPLETE** | Task 44 | `skill_extractor` using `.with_structured_output(..., include_raw=True)` (`61d0bcd`). |
| **Task 46** | Merge batches, count skills once per posting, merge spelling variants | Phase 5 | Mandatory (`P0`) | **COMPLETE** | Task 45 + (`D-03` RESOLVED — Option A) | Replay-safe batch merge, `skill_normalization.py` (technical vs. `soft_skills` separated), duplicate-ID guard, `<=1` per posting (`68669b0`). |
| **Task 47** | Demand statistics | Phase 5 | Mandatory (`P0`) | **COMPLETE** | Tasks 41, 46 | Deterministic `DemandStats` (`analysed_count`, recency, top employers, truncation) (`5a6c396`). |
| **Task 48** | Salary statistics | Phase 5 | Mandatory (`P0`) | **COMPLETE** | Tasks 41, 47 + (`D-01`, `D-02`, `D-05`, `D-06`, `D-10` RESOLVED — User approved) | Hardened `CompensationStats` (`compensation.py`, `analytics.py`): closed-range (`D-05`) disclosed-only (`D-10`) median/P25/P75/IQR via pure-Python linear interpolation (`D-06`), period/currency isolation (`D-01`, `D-02`), predicted split (`b7714da`). |
| **Task 49** | Pydantic models for the final brief | Phase 6 | Mandatory (`P0`) | **PENDING** | Tasks 46–48 + (`D-01` RESOLVED — User approved, `D-03` RESOLVED — Option A) | Final `TalentMarketBrief` (`Sections A–H`, optional `soft_skills`), `MarketInsight`, `RunNotes`. |
| **Task 50** | Summary generation | Phase 6 | Mandatory (`P0`) | **PENDING** | Task 49 | Grounded 2–3 sentence Section `A` executive summary. |
| **Task 51** | Insights with confidence and posting count | Phase 6 | Mandatory (`P0`) | **PENDING** | Tasks 49–50 + (`D-12` RESOLVED — User approved) | Section `E` `MarketInsight` list + `CONFIDENCE_THRESHOLDS.md` deterministic engine (`D-12`). |
| **Task 52** | Recommendations | Phase 6 | Mandatory (`P0`) | **PENDING** | Task 51 + (`D-03`, `D-05`, `D-10`, `D-14` RESOLVED) | Section `F` (`effective_role` primary title, min-3 `P25–P75` or `"Insufficient disclosed salary data"`, <=5 normalized technical skills). |
| **Task 53** | Hiring outlook | Phase 6 | Mandatory (`P0`) | **PENDING** | Task 52 + (`D-13` RESOLVED — User approved) | Section `G` verbatim outlook classification via `D-13` observed-sample signal derivation + 1-line justification. |
| **Task 54** | Run notes | Phase 6 | Mandatory (`P0`) | **PENDING** | Tasks 49–53 | Section `H` audit trail (Q&As, funnel, expansions, assumptions, limitations). |
| **Task 55** | JSON and Markdown rendering | Phase 6 | Mandatory (`P0`) | **PENDING** | Tasks 49–54 | `report_renderer` exporting valid `.json` and formatted `.md`. |
| **Task 56** | Evidence traceability and Adzuna attribution | Phase 6 | Mandatory (`P0`) | **PENDING** | Tasks 51, 54–55 | Evidence ID subset enforcement + Adzuna attribution & `redirect_url`. |
| **Task 57** | Handle more than 200 postings | Phase 7 | Mandatory (`P0`) | **PENDING** | Tasks 44–46, 55 | End-to-end synthetic `>200` batching robustness verification. |
| **Task 58** | Handle niche roles and small locations | Phase 7 | Mandatory (`P0`) | **PENDING** | Tasks 43, 51, 53 | `degraded_sparse` (`1–9`) handling with `LOW` confidence & caveats. |
| **Task 59** | Handle zero results and unsupported countries | Phase 7 | Mandatory (`P0`) | **PENDING** | Tasks 36, 43, 55 | `Indore` `0`-result `degraded_zero` brief + pre-call country blocking. |
| **Task 60** | Handle vague requests and clarification answers | Phase 7 | Mandatory (`P0`) | **PENDING** | Tasks 31–35, 54 | End-to-end vague-answer recovery & assumption logging tests. |
| **Task 61** | Handle salary-data issues | Phase 7 | Mandatory (`P0`) | **PENDING** | Task 48 | Missing/zero/NaN/inf/predicted-heavy (`92%` Austin)/unknown period/FX isolation. |
| **Task 62** | Handle API failures | Phase 7 | Mandatory (`P0`) | **PENDING** | Tasks 37–40 | Adzuna HTTP 429/5xx/timeouts & redacted diagnostics tests. |
| **Task 63** | Handle LLM quota errors and malformed output | Phase 7 | Mandatory (`P0`) | **PENDING** | Tasks 26, 45, 49 | Gemini quota/model errors & `parsing_error` clean degradation tests. |
| **Task 64** | Unit tests | Phase 8 | Mandatory (`P0`) | **PENDING** | Phases 2–7 | Complete offline `pytest` unit test suite (`tests/unit/*`). |
| **Task 65** | Pause/resume tests using mocked LLM | Phase 8 | Mandatory (`P0`) | **PENDING** | Phase 7 | Mocked graph HITL `interrupt()` + `Command(resume=...)` integration suite. |
| **Task 66** | Code cleanup | Phase 8 | Mandatory (`P0`) | **PENDING** | Tasks 64–65 | Type hints, docstrings, modularity, zero secret leaks (`M1` gate). |
| **Task 67** | Minimal web UI | Phase 9 | Recommended (`P1`) | **PENDING** | Phase 8 (`M1`) | Streamlit app per `docs/UI_DESIGN.md` + offline `AppTest`. |
| **Task 68** | Second pause for search-plan approval | Phase 9 | Recommended (`P1`) | **PENDING** | Task 67 + (`D-08`) | `FR-25` pre-fetch `interrupt()` + approve/edit/cancel (`"cancelled"`). |
| **Task 69** | Send parallel analysis | Phase 9 | **Stretch (`P2`)** *(Non-blocking)* | **PENDING** | Tasks 44, 67 | LangGraph `Send` fan-out/fan-in worker execution for `>200` batches (`FR-26`). |
| **Task 70** | Retry/fallback for malformed output | Phase 9 | Recommended (`P1`) | **PENDING** | Task 63 | Bounded validation repair loop (`FR-27`) prior to degraded fallback (`M2` core). |
| **Task 71** | Deploy the application | Phase 9 | Recommended (`P1`) / **Optional (`Deliverable 8`)** | **COMPLETE** | Tasks 67–68, 70 | Hosted Render Free (`singapore`) + Cloudflare HTTPS verified (`https://marketscout.vaibhv19.dev`, `main` @ `bd8dddb`, `LIVE_API_ENABLED=false` + secret config). |
| **Task 72** | Store user preferences | Phase 10 | **Stretch (`P2`)** | **PENDING** | Phase 9 (`M2`) + (`D-11`) | LangGraph `Store` preference save/load (`FR-28`, `UC-07`). |
| **Task 73** | Verify stored preferences in a new thread | Phase 10 | **Stretch (`P2`)** | **PENDING** | Task 72 | Cross-thread preference recall test (`thread_id_1` -> `thread_id_2`). |
| **Task 74** | Clear-request sample run | Phase 11 | Mandatory (`P0`) | **PENDING** | Phase 8/9 + **User Approval** | Live `samples/data_analyst_bangalore.{json,md}` (quota-tracked). |
| **Task 75** | Ambiguous-request sample run | Phase 11 | Mandatory (`P0`) | **PENDING** | Task 74 + **User Approval** | Live HITL `samples/engineer_texas_hitl.{json,md}` (quota-tracked). |
| **Task 76** | README | Phase 12 | Mandatory (`P0`) | **PENDING** | Phase 11 | Complete `README.md` with verified commands, architecture & `.env` setup. |
| **Task 77** | One-page write-up | Phase 12 | Mandatory (`P0`) | **PENDING** | Tasks 74–76 | One-page technical write-up (`docs/TECHNICAL_WRITEUP.md`, `Rubric G 5%`). |
| **Task 78** | One-page write-up completion/finalization | Phase 12 | Mandatory (`P0`) | **PENDING** | Task 77 | One-page write-up completion/finalization matching code & samples. |
| **Task 79** | 2–3 minute walkthrough | Phase 12 | Mandatory (`P0`) | **PENDING** | Tasks 74–78 | Rehearsed 2–3 min intake -> HITL -> tool -> brief walkthrough. |
| **Task 80** | Optional running demo video | Phase 12 | **Optional** | **PENDING** | Task 79 | Optional screen-recorded demo walkthrough video. |
| **Task 81** | Scan for secrets and prepare PDF | Phase 13 | Mandatory (`P0`) | **PENDING** | Phase 12 | Zero-secret repo scan + write-up/brief PDF bundle prepared. |
| **Task 82** | Fresh-clone verification | Phase 13 | Mandatory (`P0`) | **COMPLETE** | Task 81 | Fresh-directory `git clone` + `pip install` + offline `pytest` pass. |
| **Task 83** | Public repository and submission links | Phase 13 | Mandatory (`P0`) | **PENDING** | Tasks 71, 82 | Verified public GitHub link (`main`/`develop`) + optional deployed URL. |
| **Task 84** | Rehearse an unseen live run | Phase 13 | Mandatory (`P0`) | **PENDING** | Tasks 82–83 + **User Approval** | Offline runbook/mock prep (`0` calls) separate from user-approved live Adzuna/Gemini rehearsal. |
| **Task 85** | Be able to explain every file and component | Phase 13 | Mandatory (`P0`) | **PENDING** | Task 84 | Complete architectural/code review readiness (`M3` final merge). |
| **Task 86** | Submit | Phase 13 | Mandatory (`P0`) | **PENDING** | Tasks 81–85 | Final submission completed cleanly. |

---

## 8. Strict Two-Branch Git Workflow

The repository operates strictly with **two branches**:

| Branch | Purpose | Commit Rules |
| --- | --- | --- |
| **`develop`** | All active engineering, documentation, refactoring, bug fixes, and offline/sample testing. | Direct commits allowed using Conventional Commits (`feat:`, `fix:`, `test:`, `docs:`, `refactor:`, `chore:`). |
| **`main`** | Protected, stable, verified milestone branch for submission readiness. | Updated **strictly** via verified merges from `develop` at explicit Milestone Gates (`M1`, `M2`, `M3`). |

### Non-Negotiable Branch Prohibitions
- **NEVER** create feature branches, task-specific branches, release branches, hotfix branches, or temporary branches.
- Always resume development on **`develop`** immediately after merging `develop` -> `main`.

### Milestone Merge Strategy (`develop` -> `main`)
1. **Phases 1–7:** Commit each completed phase on `develop`. Keep `main` undisturbed until core `P0` tests pass.
2. **Milestone M1 (End of Phase 8, Tasks 26–66):** Merge `develop` -> `main` once the entire `P0` agent (`Phases 2–8`, unit tests, mocked HITL tests, cleanup) passes 100% offline.
3. **Milestone M2 (End of Phase 9, Required Core `Tasks 67, 68, 70`):** Merge `develop` -> `main` once Streamlit UI (`Task 67`), `FR-25` plan approval (`Task 68`), and `FR-27` fallback (`Task 70`) pass offline checks with zero regression to `M1`. `Task 69` (`Stretch` `Send`) and `Task 71` (optional live deployment `Deliverable 8`) are non-blocking and included only if cleanly completed without delaying core delivery.
4. **Phases 10–12:** Commit Stretch `Store` (`Tasks 72–73`), approved live sample artifacts (`Tasks 74–75`), `README.md`, and write-up (`Tasks 76–80`) on `develop`.
5. **Milestone M3 (End of Phase 13, Tasks 81–86):** Final merge `develop` -> `main` after secret scan, fresh-clone check, and final verification before `Task 86` Submit.

---

## 9. Testing and Acceptance Gates

| Gate Level | Scope | Network Policy | Passing Criterion |
| --- | --- | --- | --- |
| **Unit Gate (`Task 64` + phase-wise)** | Config, redaction, Pydantic models, reducers, dedup, sufficiency, skill norm, demand, salary, confidence, outlook, renderer | **Offline only** | 100% pass against `.cache/adzuna/*.json` baselines (`44` unique Bangalore, `92%` predicted Austin, `0` Indore) & synthetic fixtures. |
| **Integration & HITL Gate (`Task 65`, Phase 7)** | Full mocked `StateGraph` (clear, `1–3` Q&A `interrupt()`/`Command(resume=...)`, vague resume, max-2 broaden, `>200` batch, HTTP failures, malformed Gemini output) | **Offline only** | 100% pass with thread isolation & zero leaked secrets. |
| **UI Gate (`Tasks 67–68`)** | `AppTest` UI smoke checks with mocked runner | **Offline only** | Blank input blocks API invocation (`0` calls); interrupt gates resume cleanly; `.json`/`.md` downloads succeed. |
| **Controlled Live Gate (`Tasks 74–75`, `84` live step)** | Live Adzuna + Gemini execution *(strictly separate from offline prep/mock verification)* | **Explicit User Approval Required Before Every Call** | Schema-valid `TalentMarketBrief`, `usage.json` updated, budget intact (`0` live calls without prior user approval). |

---

## 10. API Quota Protection Policy (Mandatory)

### Adzuna Jobs API
- **Budget:** `25` initial calls; **`3` calls already consumed** (`~22` remaining), with **`.cache/adzuna/usage.json` as the sole source of truth**.
- **Development Discipline:** Use `.cache/adzuna/*.json` fixtures and mocked `requests` during Phases 2–10 & Phase 12–13 offline checks. **Zero live Adzuna calls** during ordinary implementation or `pytest`.
- **Execution Controls:** Every live call (`Tasks 74–75`, `84`) requires **explicit prior user approval**; live automatic retries and unnecessary pagination or repeated searches are prohibited without user authorization.

### Google Gemini (`gemini-3.5-flash-lite`)
- **Recorded History:** **`4` real Gemini calls** already recorded in `.cache/gemini/usage.json` (including `1` failed `gemini-2.5-flash` lookup); never assume unlimited or fixed remaining quota.
- **Development Discipline:** Mock `ChatGoogleGenerativeAI` and `.with_structured_output(..., include_raw=True)` responses cleanly during implementation and testing; zero probes, automatic live retries, or live calls without explicit user consent.

---

## 11. Risk Register

| Risk | Severity | Target Phase(s) | Concrete Mitigation |
| --- | --- | --- | --- |
| **Premature exhaustion of ~22 Adzuna calls** | High | Phases 4, 9, 11, 13 | Mandatory offline mocking through Phase 10; `FR-25` pre-fetch approval (`Task 68`); explicit user sign-off before `Tasks 74–75` & `84`. |
| **Scope creep from `P1`/`P2`/optional features delaying `P0` or `M2`** | High | Phases 9–10 | Enforce `M1` (`Tasks 26–66`) before Phase 9; `Task 69` (`Stretch` `Send`) and `Task 71` (optional deployment) cannot block `M2` (`Tasks 67, 68, 70`); `Tasks 72–73` (`Stretch` `Store`) stay isolated in Phase 10. |
| **Contract parity across resolved decision-gate updates (`D-01`–`D-06`, `D-09`–`D-10`, `D-12`–`D-14` resolved)** | Low | Gate -> Phases 4–6 | `D-01`, `D-02`, `D-03` (`Option A`), `D-04` (`Option A`), `D-05` (closed ranges only), `D-06` (pure-Python linear interpolation), `D-09` (`Option A`), `D-10` (predicted excluded from primary stats), `D-12` (confidence calibration), `D-13` (outlook signals), and `D-14` (recommendation policies) are all resolved and aligned in specs; maintain contract/state parity across `Tasks 36–56`. |
| **Treating 92% US predicted pay as employer budgets (`Austin` baseline)** | High | Phase 5, 6, 7, 9 | Enforce **`D-10` (`RESOLVED — User approved`)** by keeping predicted salaries excluded from primary median/P25/P75/IQR, separating disclosed vs. predicted counts, and enforcing predicted-heavy confidence caps (`>25%`). |
| **94%–100% description truncation causing overconfident skill claims** | Medium | Phases 5, 6, 9 | Deterministic truncation confidence caps (`>=90% -> LOW`, `70–89.9% -> <=MEDIUM`) & explicit UI/Run Notes disclosures. |
| **In-memory `MemorySaver` state loss on Streamlit process restart** | Low–Medium | Phase 2, 9 | Keep `ui_last_result` cleanly buffered in `st.session_state` for exports and show graceful session-expired recovery prompt. |

---

## 12. Definition of Done & Submission-Readiness Milestones

### Per-Phase Definition of Done
Every coding phase (`Phases 2–10`) is complete only when:
1. All assigned checklist task IDs in that phase satisfy their acceptance criteria with full type annotations and concise docstrings.
2. All unit/integration tests execute **100% offline** via `.venv\Scripts\pytest.exe` with `0` failures and zero live API calls.
3. Zero `.env` secrets or raw credentials appear in code, tests, logs, or outputs.
4. Changes are committed on **`develop`** using Conventional Commits (and merged to `main` strictly at Milestones `M1`, `M2`, or `M3`).

### Final Submission Milestones

| Milestone | Phases Included | Required Passing Evidence | Merge Target |
| --- | --- | --- | --- |
| **M1 — Verified Core `P0` Agent** | Phases 2–8 (`Tasks 26–66`) | Full offline `pytest` unit + mocked HITL `interrupt()`/`Command(resume=...)` + edge-case robustness suites green + clean refactored modules. | `develop -> main` |
| **M2 — Verified `P0` + Core `P1` Application** | Phase 9 (`Tasks 67, 68, 70` required; `69` `Stretch` & `71` optional non-blocking) | Streamlit UI `AppTest` (`67`), `FR-25` pre-fetch approval (`68`), and `FR-27` repair fallback (`70`) passing offline; optional `Task 69` (`Send`) and `Task 71` (deployed URL) included only if cleanly verified. | `develop -> main` |
| **M3 — Verified Live Samples & Final Submission** | Phases 10–13 (`Tasks 72–86`; `72–73` `Stretch` & `80` `Optional` non-blocking) | User-approved `samples/` (`74–75`), `README.md` (`76`), 1-page write-up (`77–78`), demo walkthrough (`79`), zero-secret scan & fresh-clone offline test (`81–82`), user-approved unseen live rehearsal (`84` after offline prep), final submission (`86`). | `develop -> main` |
