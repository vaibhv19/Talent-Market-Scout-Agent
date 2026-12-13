# Application Flow Specification: Talent Market Scout Agent

| Document Metadata | Value |
| --- | --- |
| **Product Name** | Talent Market Scout Agent |
| **Organization** | Joveo (AI Enablement Intern Technical Assessment) |
| **Document Path** | `docs/APP_FLOW.md` |
| **Source Specifications** | `docs/PRD.md`, `docs/REQUIREMENTS_TRACEABILITY.md`, `docs/TECH_STACK.md` |
| **Target Branch** | `develop` |
| **Status** | Draft — Pre-Implementation Baseline |
| **Last Updated** | 2026-12-13 |

> **Implementation Status Disclaimer:** This document specifies the **planned** runtime execution flow of the Talent Market Scout Agent derived strictly from `docs/PRD.md`, `docs/REQUIREMENTS_TRACEABILITY.md`, and `docs/TECH_STACK.md`. At this stage, no LangGraph `StateGraph`, nodes, tools, schemas, analytics services, or Streamlit UI have been implemented in `src/talent_scout/`. Any step detail, state field, or boundary rule not finalized in the source documents is explicitly marked **Proposed** or **Decision pending**.

---

## 1. Purpose and Scope

### 1.1 Document Purpose
This document defines the end-to-end operational flow of the **Talent Market Scout Agent**—how a Joveo Customer Success Manager's (CSM's) hiring request enters the LangGraph workflow, branches across clarity evaluation and human-in-the-loop (HITL) clarification, retrieves and filters live job postings from the Adzuna API, handles insufficient results through bounded query broadening, executes deterministic analytics and LLM synthesis, and outputs a verified **Talent Market Brief**.

### 1.2 Relationship to PRD and Architecture
- **`docs/PRD.md`** establishes *what* the agent must accept, process, and output (`FR-01`–`FR-28`, `NFR-01`–`NFR-10`, Sections `A`–`H`, and observed API constraints).
- **`docs/REQUIREMENTS_TRACEABILITY.md`** maps those requirements to planned module locations (`src/talent_scout/nodes/`, `schemas/`, `services/`, `tools/`, `graph.py`) and Joveo's evaluation rubric.
- **`docs/TECH_STACK.md`** justifies the mandated orchestration, validation, and runtime stack (LangGraph `StateGraph`, `MemorySaver`, LangChain `@tool`, Gemini `gemini-3.5-flash-lite`, Pydantic v2, Adzuna API, Streamlit).
- **`docs/APP_FLOW.md`** (this document) connects those specifications into concrete execution paths across normal, interactive-clarification, and low/zero-result scenarios.

---

## 2. Common Workflow Overview

Every request follows a shared high-level **planned** lifecycle orchestrated by a LangGraph `StateGraph` with `MemorySaver` checkpointing:

```text
Hiring request intake
  → Clarity evaluation
  → [Clarification via interrupt() / Command(resume=...) if needed]
  → Search planning
  → [Optional Search-plan approval pause (Recommended, FR-25)]
  → Adzuna job retrieval (via LangChain @tool)
  → Deduplication & relevance filtering
  → Posting sufficiency evaluation
  → [Search broadening + re-retrieval if insufficient, max 2 retries]
  → Analysis (batching if >200 postings; deterministic Python math + structured LLM skill extraction)
  → Brief generation (Pydantic validation)
  → JSON and Markdown output
```

### Planned Workflow vs. Implemented Functionality
- **Currently implemented in repository:** Only API probe scripts (`scripts/probe_adzuna.py`, `scripts/probe_gemini.py`), cached probe payloads (`.cache/`), configuration templates (`.env.example`, `requirements.txt`), empty package placeholders (`src/talent_scout/*`, `tests/__init__.py`), and planning documents (`docs/`).
- **Planned (not yet implemented):** All LangGraph workflow stages, typed state (`StateGraph`), conditional edges, `interrupt()`/`Command(resume=...)` handlers, Adzuna `@tool`, deterministic Python analytics, Pydantic brief schemas, and Streamlit UI (`FR-24`).

---

## 3. Scenario A — Clear Hiring Request

### Scenario Input
- **Role:** `Data Analyst`
- **Location:** `Bangalore`
- **Seniority:** `Mid-level`
- **Work mode:** `Not specified`
- **Currency:** `INR`
- **Additional requirements:** `None`

### Step-by-Step Execution Flow
1. **Request enters the graph (`FR-01`):** The hiring request is captured via the intake step into typed graph state (`Role="Data Analyst"`, `Location="Bangalore"`, `Seniority="Mid-level"`, `Currency="INR"`, optional `Work mode` unset). *(Optional stretch `FR-28`: if LangGraph `Store` preference persistence is implemented, stored CSM defaults may pre-populate omitted preferences without overriding explicit inputs.)*
2. **Clarity evaluation determines actionability (`FR-02`):** The clarity evaluator determines that the role and location are sufficiently specific. Location resolution maps Bangalore to the India Adzuna endpoint (`country="in"`), with seniority and reporting currency already provided.
3. **Workflow skips clarification interrupt:** Because no critical ambiguity blocks search planning, conditional routing bypasses the HITL clarification node (`interrupt()` is not triggered for clarification), and Run Notes record that zero clarification questions were asked.
4. **Search plan is generated (`FR-05`):** The search-planning step produces a Pydantic-validated `SearchPlan` specifying the primary query (`"data analyst"`), relevant title variants, resolved geographic target (`country="in"`, `where="Bangalore"`), recency/date window, and target posting count. *(If Recommended feature `FR-25` is enabled, execution may pause here via `interrupt()` for optional CSM approval/modification of the plan before calling Adzuna.)*
5. **Adzuna tool is called using model-determined arguments (`FR-06`, `FR-07`, `FR-08`):** The job-fetching step binds the Adzuna LangChain `@tool` to Gemini (`gemini-3.5-flash-lite`), allowing the model to determine tool-call arguments aligned with the `SearchPlan`. The `@tool` executes HTTP `GET` request(s) to the Adzuna API.
6. **Results are deduplicated and filtered (`FR-09`, `FR-10`):** Retrieved postings are deduplicated by posting `id` and normalized `(title, company, location)` keys, and off-target or irrelevant records (e.g., mismatched role or location) are filtered out. The funnel counts (API total `count` vs. fetched vs. deduplicated vs. filtered) are recorded in state for Run Notes.
7. **Sufficiency is evaluated (`FR-11`):** Conditional routing checks whether the number of unique, relevant postings meets the sufficiency criterion *(exact numerical threshold: **Decision pending** per `PRD` §16.3)*. Assuming sufficiency is met, no broadening retries are triggered.
8. **Analysis and brief generation proceed (`FR-13`–`FR-20`):**
   - If more than 200 relevant postings are retained, skill extraction routes through bounded batches (`FR-13`, with optional `Send` parallel fan-out under Stretch `FR-26`). Otherwise, extraction runs directly in standard batch/single pass.
   - Gemini extracts skills via `.with_structured_output(...)` (`FR-14`); deterministic Python services normalize skill names, merge spelling variants, and count each skill at most once per posting (`FR-15`).
   - Deterministic Python analytics calculate demand volume, posting recency, top employers (`FR-16`), and compensation benchmarks—median, middle 50% (25th–75th percentile), disclosure percentage, and disclosed-vs-predicted breakdown (`FR-17`)—in `INR`.
   - Brief synthesis generates executive summary (`A`), confidence-tagged insights (`E`) with posting references, recommendations (`F`), one Joveo Hiring Outlook classification (`G`: `FAVOURABLE`, `COMPETITIVE`, or `HARD TO FILL`) with a one-line justification, and full Run Notes (`H`).
9. **JSON and Markdown reports are produced (`FR-20`, `FR-21`):** The complete brief is validated against the top-level Pydantic schema and rendered into both structured JSON and readable Markdown for display/download.

---

## 4. Scenario B — Ambiguous Hiring Request

### Scenario Input
- **Role:** `Engineer`
- **Location:** `Texas`
- **Seniority:** `Not specified`
- **Work mode:** `Not specified`
- **Currency:** `Not specified`

### Step-by-Step Execution Flow
1. **Request enters the graph (`FR-01`):** Intake populates typed graph state with broad role `"Engineer"` and state-level location `"Texas"`, leaving seniority, work mode, and currency unspecified.
2. **Clarity evaluator identifies missing critical information (`FR-02`):** Clarity evaluation detects high-impact ambiguity: `"Engineer"` spans distinct disciplines (software, civil, mechanical, electrical, etc.), and `"Texas"` covers multiple major metro labour markets (e.g., Austin, Dallas, Houston) with differing pay scales and demand profiles. Searching immediately would return noisy, mixed-discipline benchmarks.
3. **Graph pauses through LangGraph `interrupt()` (`FR-03`):** Conditional routing sends execution to the clarification step, which invokes LangGraph's native `interrupt()` primitive. Graph state is checkpointed in `MemorySaver` under the session's `thread_id`.
4. **Between 1 and 3 targeted questions are presented (`FR-03`, `PRD` §4.2):** The interrupt payload surfaces **1 to 3** specific questions targeting only the ambiguities needed to scope the search.
   - *Illustrative examples (not hardcoded fixed prompts):*
     1. *"Which engineering discipline or specialization should we research (e.g., Software Engineer, Mechanical Engineer, Civil Engineer)?"*
     2. *"Should we focus on a specific Texas metro area (such as Austin, Dallas, or Houston) or evaluate Texas statewide?"*
     3. *"What target seniority level (e.g., Junior, Mid-level, Senior) should we benchmark?"*
5. **User supplies answers:** In the UI (Streamlit) or CLI runner, the CSM reviews the questions and submits responses.
6. **Graph resumes through `Command(resume=...)` (`FR-04`):** The caller invokes the compiled graph with the same `thread_id` and `Command(resume=<user_answers>)`.
7. **Answers are merged into graph state (`FR-04`, `FR-22`):** The clarification step merges the CSM's answers into typed state (updating effective role specialization, location scope, and optional qualifiers) and records both the **questions asked** and **user answers** for Section `H` (Run Notes).
8. **Search planning and retrieval continue (`FR-05`–`FR-21`):** Execution proceeds to search planning using the clarified parameters, invokes the Adzuna `@tool`, deduplicates/filters postings, evaluates sufficiency, runs analysis, and generates the JSON and Markdown brief.

### Clarification Robustness & State Rules
- **Handling short or vague answers (`RTM` §2B):** If the CSM provides terse, partial, or still-vague answers (e.g., `"software"`, `"anywhere in Texas"`, or `"not sure"`), the agent must not crash or enter an infinite clarification loop. It accepts the partial refinement, selects a reasonable default scope (e.g., querying `"software engineer"` across `"Texas"` with a standard market scope), and logs the fallback explicitly under **Assumptions** in Run Notes.
- **Re-asking limits (**Proposed / Decision pending**):** `PRD` §4.2 establishes `1` to `3` questions per clarification pause. Whether a follow-up second `interrupt()` is ever permitted for unusable answers or whether clarification is strictly capped at **1 clarification round** (**Proposed**) is **Decision pending** (see Section 10). Under no circumstances may the graph loop indefinitely on clarification.
- **Recording assumptions when sufficient clarity cannot be obtained (`FR-22`, `NFR-08`):** Any unresolved ambiguity after user input (e.g., statewide `"Texas"` kept broad, or missing seniority) must be documented in Run Notes (`Assumptions` and `Data limitations`) and reflected in insight confidence tags (`MEDIUM` or `LOW`).
- **Preserving state through `MemorySaver` and `thread_id` (`PRD` §8.2):** Every invocation passes a consistent `RunnableConfig` containing `thread_id`. `MemorySaver` snapshots pre-interrupt state in RAM so `Command(resume=...)` resumes cleanly at the interrupted node without re-executing earlier nodes. Note that `MemorySaver` is in-memory only; if the host process restarts, the thread checkpoint is lost.

---

## 5. Scenario C — Insufficient or Zero Results

### Illustrative Case (Observed Baseline Probe)
In `scripts/probe_adzuna.py`, the query **`Role: Rust Developer`**, **`Location: Indore`** (`country="in"`) returned **`API count = 0`** and **`0 retrieved records`**. In a live agent run, a niche query or restrictive location/filter combination produces zero or very few relevant postings after deduplication and filtering.

### Step-by-Step Execution Flow
1. **Initial search returns no results or insufficient postings:** After `SearchPlan` execution via the Adzuna `@tool`, the initial payload contains `0` records (as observed in the `Rust Developer, Indore` probe) or too few records once off-target postings are removed.
2. **Deduplication and filtering happen before sufficiency evaluation (`FR-09`, `FR-10`, `FR-11`):** Even when raw results are non-zero, deduplication (by `id` and normalized `(title, company, location)`) and relevance filtering always execute *before* checking sufficiency so inflated duplicate counts never create false sufficiency.
3. **Conditional routing sends the workflow to search broadening (`FR-11`, `FR-12`):** Seeing `relevant_count` below the sufficiency threshold (and `retry_count < 2`), the conditional edge routes to the search-broadening step rather than proceeding directly to analysis.
4. **Search broadening modifies the search strategy:** The broadening step relaxes query constraints according to the approved broadening order *(exact order **Decision pending** per `PRD` §16.3; illustrative strategies include broader/adjacent title variants such as `"Systems Engineer"` / `"Backend Developer"`, nearby/broader regional location expansion, or wider posting-recency windows)*. Each expansion is logged under **Search expansions** in Run Notes.
5. **Maximum of two broadening retries (`FR-12`, `NFR-06`):** A `retry_count` guard in typed state enforces a hard cap of **`2` broadening retries** (at most 1 initial search + 2 broadened retries) to prevent infinite loops and protect Adzuna's limited development quota.
6. **Sufficiency is checked again after each retrieval (`FR-11`):** Each broadened search invokes the Adzuna `@tool`, merges new postings into state, deduplicates/filters again, and re-evaluates sufficiency.
7. **If sufficient results become available, proceed to analysis:** As soon as unique relevant postings meet the sufficiency threshold (on retry 1 or retry 2), conditional routing transitions to skill extraction, deterministic analytics, and brief generation, noting the search expansion in Run Notes.
8. **If results remain insufficient after the retry limit, continue with graceful degradation (`FR-12`, `FR-23`, `NFR-09`):** Once `retry_count == 2` and results remain sparse or `0` (such as if broadened searches around `Rust Developer, Indore` still yield little or no matching data—no hypothetical retry counts are assumed here), the workflow stops retrying and routes to brief generation in degraded/low-data mode rather than failing with an exception or fabricating postings.
9. **Final brief discloses limitations and uses appropriately low confidence (`NFR-09`, `PRD` §10):**
   - Insights are tagged **`LOW`** confidence (thin or absent evidence).
   - Compensation and skill sections report only observed records (or explicitly state that insufficient/no posting data was found without inventing salaries or skills).
   - Section `G` (Hiring Outlook) and Section `H` (Run Notes) explicitly document the zero/low posting volume, the 2 broadening attempts executed, and resulting data limitations.

---

## 6. Conditional Routing Rules

All routing decisions below are grounded in `docs/PRD.md` and `docs/REQUIREMENTS_TRACEABILITY.md`:

| Decision Point | Condition | Next Destination | Limit / Notes |
| --- | --- | --- | --- |
| **Clear vs. ambiguous request (`FR-02`, `FR-03`)** | Clarity evaluator flags critical ambiguity or missing scope; **else** request is actionable. | Clarification node (`interrupt()`) **else** Search planning node. | Presents **1–3** targeted questions (`FR-03`). |
| **Clarification completion (`FR-04`)** | User supplies answers via `Command(resume=...)` and answers are merged into state (**Proposed:** single round). | Search planning node. | Exact re-ask policy for unusable answers is **Decision pending**; infinite loops prohibited. |
| **Search-plan approval (`FR-25`, Recommended)** | Optional pre-fetch review toggle is enabled; **else** auto-proceed. | Plan approval (`interrupt()`) **else** Adzuna job retrieval (`@tool`). | Recommended `P1` gate conserving Adzuna API quota. |
| **Sufficient vs. insufficient postings (`FR-11`, `FR-12`)** | `unique_relevant_count >= sufficiency_threshold`; **else** insufficient and `retry_count < 2`. | Analysis pipeline **else** Search broadening node. | Exact `sufficiency_threshold` is **Decision pending** (`PRD` §16.3). |
| **Broadening retry limit (`FR-12`)** | `retry_count >= 2` and postings remain insufficient or `0`. | Analysis / Brief generation (graceful degradation path). | Hard maximum of **2** broadening retries (`FR-12`). |
| **Normal vs. `>200` posting batch analysis (`FR-13`, `FR-26`)** | `unique_relevant_count > 200`; **else** `<= 200`. | Batched skill extraction (or `Send` parallel fan-out under Stretch `FR-26`) **else** standard skill extraction. | Exact batch chunk size is **Decision pending** (`PRD` §16.4). |
| **Successful analysis vs. graceful degradation (`FR-23`, `NFR-09`)** | Valid postings & model outputs available; **else** `0` postings, `0%` salary data, or bounded LLM/API failure after retries. | Full Brief generation **else** Degraded / low-confidence Brief generation (or clean diagnostic error if fatal). | Never fabricate missing salaries, skills, or postings; downgrade confidence to `LOW`. |

---

## 7. Error and Edge-Case Paths

The table below defines expected workflow behavior per `docs/PRD.md` (§9, §14, `FR-23`, `NFR-01`, `NFR-04`, `NFR-09`). All behaviors represent **planned** design requirements; none are currently implemented.

| Edge Case / Error | Expected Graceful Behavior |
| --- | --- |
| **Zero results (`count = 0`)** | Triggers bounded query broadening (up to 2 retries). If still `0` after retries, proceeds to graceful-degradation brief generation reporting `0` postings analysed, `LOW` confidence, explicit data limitations in Run Notes, and zero fabricated statistics. |
| **Unsupported country** | Country/location resolution (`Decision pending`, `PRD` §16.6) checks supported Adzuna country codes before calling the API. If the target market is unsupported or unresolvable, the agent informs the user clearly (or asks clarification / stops cleanly with diagnostic Run Notes) rather than sending invalid endpoint requests. |
| **Vague clarification answers** | Accepts partial/terse answers without crashing, applies documented default assumptions in search planning, logs assumptions in Section `H` (Run Notes), and avoids unbounded re-asking. *(Exact re-ask cap: **Decision pending**.)* |
| **Missing salary fields** | Computes median and 25th–75th percentiles strictly over records with valid compensation (`FR-17`), reports exact disclosure percentage, states `"Insufficient disclosed salary data"` when absent, and never interpolates or fabricates salaries (`NFR-02`). |
| **Predicted salaries (`salary_is_predicted="1"`)** | Distinguishes Adzuna-predicted salaries from employer-disclosed salaries (`PRD` §9.3), reports predicted share explicitly in Section `C` and Run Notes, and reflects reliance on predicted estimates in insight confidence tags. |
| **Truncated descriptions** | Extracts available skills from snippet text (`~500` chars observed in probes), documents truncation prevalence in Section `H` (Run Notes), and lowers confidence (`MEDIUM`/`LOW`) rather than claiming exhaustive skill coverage. |
| **Duplicate postings** | Removes duplicates by posting `id` and normalized `(title, company, location)` prior to employer counts, salary math, and skill extraction (`FR-09`), recording removed duplicate counts in Run Notes funnel. |
| **API rate limits and timeouts** | HTTP 429/5xx, network errors, and request timeouts are caught in the Adzuna tool/client (`FR-23`), secrets are redacted before logging/display (`NFR-04`), and either bounded retry (if safe/configured) or graceful error reporting surfaces in Run Notes / UI without crashing. |
| **Gemini quota errors** | Catches Gemini rate-limit, quota, or model-availability errors (`FR-23`, `NFR-01`), logs redacted diagnostics, and halts/degrades cleanly without exposing `GEMINI_API_KEY` or crashing Streamlit. |
| **Malformed structured output** | `.with_structured_output(..., include_raw=True)` catches parsing or Pydantic `ValidationError` (`FR-23`). Recommended `FR-27` adds bounded retry/repair fallback before falling back to graceful degradation / deterministic partial output. |

---

## 8. Output Lifecycle

Once analysis and synthesis finish, the workflow produces deliverables through a strict validation and rendering pipeline (`FR-20`–`FR-22`, `PRD` §5):

1. **Structured Pydantic Market Brief (`FR-20`, `NFR-10`):**
   - The brief-generation step assembles deterministic analytics (`Sections B, C, D` metrics and `Section H` funnel counts) alongside LLM-synthesized narrative elements (`Section A` 2–3 sentence summary, `Section E` insights, `Section F` recommendations, `Section G` Hiring Outlook) into a top-level Pydantic v2 model.
   - Pydantic validation enforces required fields, `HIGH`/`MEDIUM`/`LOW` confidence literals, single Hiring Outlook selection (`FAVOURABLE`, `COMPETITIVE`, or `HARD TO FILL`) with one-line justification, and non-empty evidence references when postings > 0.
2. **JSON Output (`FR-21`):**
   - Validated Pydantic brief is serialized cleanly (`.model_dump_json(...)` / `json.dumps(...)`) for programmatic consumption, automated testing, and saved sample artifacts (`samples/*.json`).
3. **Markdown Output (`FR-21`):**
   - A deterministic renderer transforms the same validated Pydantic model into human-readable Markdown containing all eight sections (`A. Summary` through `H. Run Notes`), ensuring JSON and Markdown outputs never diverge in numbers or classifications.
4. **Run Notes and Evidence References (`FR-22`, `NFR-03`, `NFR-08`):**
   - Every insight in Section `E` carries its supporting posting count and traceable posting references (posting `id`, company/title, and/or Adzuna `redirect_url`) drawn from state.
   - Section `H` preserves clarification questions asked, user answers, the posting filtering funnel (API total `count`, fetched, deduplicated, filtered, analysed), search expansions, assumptions, and data limitations.
5. **Adzuna Attribution:**
   - Adzuna is explicitly documented as the primary job-posting data source in Section `H` (and source metadata), and retrieved posting references preserve Adzuna posting identifiers/`redirect_url` links where cited. *(Any additional UI footer or publisher-branding requirement beyond source citation and `redirect_url` preservation is **Proposed / Decision pending**.)*

---

## 9. Mermaid Flow Diagrams

### 9.1 High-Level End-to-End Workflow

```mermaid
flowchart TD
    Start(["User Submits Hiring Request"]) --> Intake["Hiring Request Intake (FR-01)"]
    Intake --> Clarity{"Clarity Evaluation (FR-02)"}

    Clarity -- "Ambiguous / Missing Scope" --> Clarify["Clarification Interrupt (FR-03): 1-3 Questions"]
    Clarify --> Resume["User Answers via Command(resume) (FR-04)"]
    Resume --> Plan["Search Planning (FR-05)"]

    Clarity -- "Actionable Request" --> Plan

    Plan --> Approval{"Optional Plan Approval (FR-25, Recommended)"}
    Approval -- "Review Enabled" --> ApproveWait["Plan Interrupt / Modify"]
    ApproveWait --> Fetch["Adzuna Retrieval via LangChain Tool (FR-06 to FR-08)"]
    Approval -- "Auto-Proceed" --> Fetch

    Fetch --> DedupFilter["Deduplicate and Relevance Filter (FR-09, FR-10)"]
    DedupFilter --> Sufficiency{"Sufficient Postings? (FR-11)"}

    Sufficiency -- "Insufficient and Retries < 2" --> Broaden["Search Broadening (FR-12, Max 2 Retries)"]
    Broaden --> Fetch

    Sufficiency -- "Insufficient and Retries == 2" --> DegradedCheck{"Any Relevant Postings Found?"}
    Sufficiency -- "Sufficient Postings" --> BatchCheck{"Analysed Postings > 200? (FR-13)"}

    BatchCheck -- "Yes (>200)" --> BatchExtract["Batched Skill Extraction (Stretch Send: FR-26)"]
    BatchCheck -- "No (<=200)" --> DirectExtract["Standard Skill Extraction (FR-14)"]

    BatchExtract --> NormalAnalytics["Normal Analysis: Sufficient Postings, Skill Normalization & Stats (FR-15 to FR-17)"]
    DirectExtract --> NormalAnalytics

    DegradedCheck -- "Sparse Sample (>0)" --> DegradedSparse["Degraded Analysis: Sparse Postings, Partial Stats & Low-Confidence Caveats (NFR-09)"]
    DegradedCheck -- "Zero Postings (0)" --> DegradedZero["Degraded Zero-Postings Path: Skip Extraction/Stats, Disclose Limitations (NFR-09)"]

    NormalAnalytics --> Brief["Brief Synthesis & Pydantic Validation (FR-18 to FR-20)"]
    DegradedSparse --> Brief
    DegradedZero --> Brief
    Brief --> Render["Render JSON & Markdown Reports + Run Notes (FR-21, FR-22)"]
    Render --> End(["Deliver Talent Market Brief"])
```

### 9.2 Ambiguous Request Clarification Path (Scenario B)

```mermaid
flowchart TD
    Req["Input: Role=Engineer, Location=Texas"] --> Eval{"Clarity Evaluator"}
    Eval -- "Broad Role & State-Level Location" --> SaveState["MemorySaver Checkpoints Pre-Interrupt State (thread_id)"]
    SaveState --> Pause["LangGraph interrupt(): Present 1-3 Targeted Questions"]
    Pause --> WaitUser(["Graph Suspended Waiting for CSM Input"])
    WaitUser --> UserReply["CSM Submits Answers (or Partial/Vague Reply)"]
    UserReply --> ResumeCmd["Invoke Graph with Command(resume=answers) & Same thread_id"]
    ResumeCmd --> Merge["Merge Answers into Typed State + Log Q&A in Run Notes"]
    Merge --> VagueCheck{"Answers Sufficiently Clear?"}
    VagueCheck -- "Yes" --> PlanSearch["Generate Focused SearchPlan"]
    VagueCheck -- "Still Broad / Partial (Proposed: Avoid Loop)" --> LogAssump["Record Default Assumptions in Run Notes"]
    LogAssump --> PlanSearch
    PlanSearch --> Continue(["Proceed to Adzuna Retrieval"])
```

### 9.3 Insufficient or Zero-Result Broadening Loop (Scenario C)

```mermaid
flowchart TD
    Query["Execute SearchPlan via Adzuna Tool"] --> RawCheck["Raw Results Returned (e.g., count=0 for Rust Developer, Indore)"]
    RawCheck --> Clean["Deduplicate & Filter Irrelevant Postings (FR-09, FR-10)"]
    Clean --> CheckSuff{"Relevant Count >= Threshold? (FR-11)"}

    CheckSuff -- "Yes" --> NormalPath(["Proceed to Analysis Pipeline"])
    CheckSuff -- "No" --> RetryCheck{"retry_count < 2? (FR-12)"}

    RetryCheck -- "Yes" --> IncRetry["Increment retry_count & Log Search Expansion"]
    IncRetry --> Relax["Broaden Strategy (Order Decision Pending: Title / Location / Recency)"]
    Relax --> Query

    RetryCheck -- "No (Max 2 Retries Reached)" --> HasAny{"Any Relevant Postings Found?"}
    HasAny -- "Partial Low Sample" --> LowConf["Proceed with Low-Confidence Caveats"]
    HasAny -- "Still 0 Postings" --> ZeroBrief["Generate No-Data / Low-Confidence Brief (No Fabrication)"]
    LowConf --> FinalOut(["Output Brief + Data Limitations in Run Notes"])
    ZeroBrief --> FinalOut
```

---

## 10. Open Decisions

The following workflow parameters and edge-case policies are **not yet finalized** in `docs/PRD.md`, `docs/REQUIREMENTS_TRACEABILITY.md`, or `docs/TECH_STACK.md` and remain **Decision pending** for the technical design and implementation phases:

1. **Exact posting sufficiency threshold (`PRD` §16.3, `FR-11`):** Minimum number of deduplicated, relevant postings required before bypassing search broadening.
2. **Search-broadening strategy (`D-09` RESOLVED — User approved, Option A):** Deterministic curated broadening order across at most `2` retries (`LOCATION_EXPANSION_HIERARCHY` within same `country_code`, `SAFE_ROLE_SYNONYMS` for Retry 1, `PARENT_DISCIPLINE_MAP` for Retry 2, deterministic `EssentialConstraints`, no Gemini fallback, no speculative location/role expansion). *(Synchronized with `SEARCH_SUFFICIENCY_RULES.md` §10.1 & `IMPLEMENTATION_ROADMAP.md` §4.2.)*
3. **Confidence classification thresholds (`PRD` §10, §16.1):** Quantitative criteria (posting count, salary/description coverage %, dispersion) distinguishing `HIGH`, `MEDIUM`, and `LOW` confidence tags.
4. **Hiring Outlook calibration rules (`PRD` §11, §16.2):** Exact decision rubric or thresholds selecting `FAVOURABLE`, `COMPETITIVE`, vs. `HARD TO FILL`.
5. **Clarification re-asking & fallback limits (`Scenario B`):** Whether clarification is strictly capped at 1 `interrupt()` round (1–3 questions) or allows a bounded second round if initial user answers are completely empty/contradictory (**Proposed:** single round with documented assumptions to prevent friction/loops).
6. **Batch size (`FR-13`) & resolved pagination cap (`D-04`):** `D-04` is **RESOLVED (User approved — Option A)**: default `target_posting_count=50`, maximum `1` page per retrieval attempt, and no automatic pagination (additional retrieval via bounded broadening only). Exact batch chunk size for `>200`-posting batches remains pending.
7. **Country-code and compensation policies (`PRD` §16.5, §16.6):** `D-01` (6 salary periods), `D-02` (offline ISO-4217 allowlist), `D-05` (closed ranges only for primary stats), `D-06` (pure-Python linear interpolation), and `D-10` (predicted salaries excluded from primary stats) are **RESOLVED — User approved**; cross-currency FX conversion remains unsupported/forbidden without an approved FX source.
8. **Fallback retry count for malformed structured output (`FR-27`):** Exact number of bounded repair/retry attempts when Gemini output fails Pydantic validation before degrading cleanly.
9. **Adzuna attribution & `Store` namespace format (`FR-28`, §8):** Specific attribution wording/placement in Markdown/UI beyond source citation + `redirect_url` links, and key/namespace design for LangGraph `Store`.
