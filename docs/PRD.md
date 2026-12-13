# Product Requirements Document (PRD): Talent Market Scout Agent

| Document Metadata | Value |
| --- | --- |
| **Product Name** | Talent Market Scout Agent |
| **Organization** | Joveo (AI Enablement Intern Technical Assessment) |
| **Document Path** | `docs/PRD.md` |
| **Target Branch** | `develop` |
| **Status** | Draft — Pending Review |
| **Last Updated** | 2026-12-13 |

> **Scope & Status Note:** This PRD defines the target product requirements, architectural constraints, and acceptance criteria for the Talent Market Scout Agent. As of this writing, the repository contains environment configuration (`.env.example`, `requirements.txt`), package scaffolding under `src/talent_scout/`, and API probe scripts (`scripts/probe_adzuna.py`, `scripts/probe_gemini.py`) with cached probe outputs. All application graph nodes, tools, schemas, and UI workflows described in Sections 3–8 are **planned capabilities** to be implemented in subsequent tasks, while Section 9 cites **observed probe facts** recorded on 2026-12-12.

---

## 1. Product Overview

### 1.1 Product Definition
The **Talent Market Scout Agent** is a human-in-the-loop (HITL), evidence-backed talent market research assistant built for Joveo Customer Success Managers (CSMs). Given a structured or natural-language hiring request (at minimum a job role and target geographic market), the agent executes an explicit **LangGraph** workflow that clarifies ambiguities with the user, plans and executes real-time job market searches via the **Adzuna Jobs API**, deduplicates and filters postings, extracts normalized skill and compensation signals using **Google Gemini** (`gemini-3.5-flash-lite`) with **Pydantic** structured outputs, and produces a verifiable **Talent Market Brief** in both machine-readable JSON and client-ready Markdown formats.

### 1.2 Why It Is Being Built
Joveo enables employers and staffing firms to hire faster through programmatic job advertising across multiple publishers. Before launching or optimizing a recruitment advertising campaign, Joveo CSMs must advise clients on market reality—how competitive a role is, what compensation benchmarks look like, how many competing postings are active, and which skills appear most frequently in live job descriptions. Today, gathering those answers is manual, slow, and inconsistent. This product automates the data collection, normalization, and synthesis steps while preserving human oversight and full evidence traceability.

### 1.3 Target Users and Value to Joveo CSMs
The primary users are **Joveo Customer Success Managers (CSMs)** preparing pre-campaign briefings, intake calibrations, or campaign optimization reviews with employer and staffing clients.

The agent's output is directly useful to Joveo CSMs because it:
- **Grounds client conversations in live market evidence:** Every finding carries a confidence level (`HIGH`, `MEDIUM`, or `LOW`), the count of supporting postings, and traceable posting references rather than anecdotal estimates.
- **Separates signal from noise:** Deduplicates cross-posted or repeated listings, filters out off-target titles, merges skill spelling variants, and distinguishes employer-disclosed compensation from API-predicted salary estimates.
- **Translates raw job data into actionable ad-campaign advice:** Provides a concise market summary, a standardized **Hiring Outlook** classification (`FAVOURABLE`, `COMPETITIVE`, or `HARD TO FILL`), a recommended salary band, a suggested job title, and priority skills to emphasize in the job description.
- **Keeps the CSM in the loop:** Pauses execution to ask 1–3 targeted clarifying questions when a hiring request is ambiguous, and optionally lets the CSM review or refine the search plan before external API quota is spent.

### 1.4 Decision-Support Positioning
The Talent Market Scout Agent is strictly a **decision-support and labour-market research assistant**. It is **not** an autonomous recruitment system, applicant tracking system, or automated hiring engine. It does not source, evaluate, rank, contact, or reject individual candidates, nor does it make automated hiring or budget allocation decisions. Final campaign recommendations and client communications remain under the judgment and approval of the CSM.

---

## 2. Problem Statement

### 2.1 Existing Manual Research Workflow
When a client asks a Joveo CSM to evaluate feasibility or benchmark a new requisition (for example, *"We need to hire Data Analysts in Bangalore—what salary should we post and how hard will this be to fill?"*), the CSM currently performs ad-hoc manual research:
1. Searching multiple job boards and aggregators manually across varying job title keywords.
2. Scanning dozens of listings to gauge active employer demand and recency.
3. Copying salary ranges from scattered postings into spreadsheets, often encountering missing figures, mixed pay periods (hourly vs. annual), or mixed currencies.
4. Eyeballing job descriptions to guess which technical and domain skills are most common.
5. Writing an unstructured summary email or slide deck for the client with few verifiable citations.

### 2.2 Core Problems Identified

| Problem Area | Current Manual Pain Point | How the Agent Addresses It |
| --- | --- | --- |
| **Time-consuming market research** | Manually querying job boards, reading descriptions, and compiling benchmarks takes hours per requisition. | Automates query planning, API retrieval, deduplication, skill extraction, statistical aggregation, and brief generation within a single guided workflow. |
| **Fragmented job-market information** | Relevant roles appear under varied job titles, locations, and inconsistent posting formats. | Generates structured search plans with title variants and location parameters, and executes bounded query-broadening retries when initial coverage is thin. |
| **Difficulty comparing compensation across postings** | Postings mix disclosed salaries, missing compensation, API-predicted salaries, and inconsistent pay periods or currencies. | Computes median and middle 50% (25th–75th percentile) ranges in a consistent currency and period, reports exact salary disclosure coverage, and separates predicted from disclosed salaries without inventing missing values. |
| **Difficulty identifying commonly requested skills** | Skill requirements are buried in prose and written with inconsistent naming (e.g., *PowerBI* vs. *Power BI*, *SQL* vs. *PostgreSQL*). | Uses structured LLM extraction to capture skills from posting descriptions, normalizes names, merges spelling variants, and counts each skill at most once per posting. |
| **Inconsistent evidence and research methodology** | Different CSMs apply different heuristics, sample sizes, and judgment calls, leaving claims hard to audit. | Enforces a typed LangGraph state machine, deterministic statistical calculations, confidence tagging, and Run Notes documenting queries, assumptions, and posting references. |
| **Difficulty communicating market competitiveness to clients** | Translating raw search results into a clear narrative on hiring difficulty and trade-offs is challenging without a shared taxonomy. | Produces a standardized client-ready brief featuring Joveo's three-tier Hiring Outlook (`FAVOURABLE`, `COMPETITIVE`, `HARD TO FILL`) with a one-line justification and concrete job-ad recommendations. |

---

## 3. Target Users and Use Cases

### 3.1 Primary Persona: Joveo Customer Success Manager (CSM)
- **Role:** Advises employers and staffing agencies on job advertising strategy, job description optimization, compensation positioning, and realistic hiring expectations.
- **Objectives:**
  - Rapidly assess labour-market supply/demand dynamics for a client's open role and location.
  - Back up salary, title, and job-description recommendations with transparent, auditable evidence.
  - Identify data gaps (e.g., low salary disclosure or small sample size) early so client expectations are set accurately.
  - Produce a clean brief ready to share internally or adapt for client calls without reformatting raw data.
- **Expected Workflow:**
  1. Enter the client's hiring request in the web interface (role, location, and any optional seniority, work mode, currency, or context).
  2. Answer 1–3 targeted clarification questions if the request is underspecified or ambiguous (and optionally approve/edit the search plan).
  3. Review the generated Talent Market Brief in Markdown or export the structured JSON payload, inspecting confidence tags, Run Notes, and supporting posting references before sharing insights with the client.

### 3.2 Use Cases

#### UC-01: Research a Clear Hiring Request
- **Example:** `Role: Data Analyst`, `Location: Bangalore` (with optional context such as seniority or currency already provided or unambiguous).
- **Trigger:** The CSM submits a sufficiently specific hiring request containing a clear job role and target city/market.
- **Expected Agent Behaviour:**
  1. Evaluates request clarity and determines that no blocking ambiguity prevents search planning.
  2. Constructs a search plan (primary query, title variants, country/location mapping, date range, and target posting count).
  3. Invokes the Adzuna LangChain `@tool` to fetch postings, deduplicates records, filters irrelevant listings, and checks posting sufficiency.
  4. Runs skill extraction, demand and compensation calculations, insight generation, and brief synthesis.
- **Expected Outcome:** A complete, structured Talent Market Brief (JSON and Markdown) grounded in deduplicated relevant postings, with Run Notes confirming zero clarification questions were required (unless optional search-plan approval is enabled).

#### UC-02: Clarify an Ambiguous Request
- **Example:** `Role: Engineer`, `Location: Texas`.
- **Trigger:** The CSM submits a broad, underspecified, or ambiguous hiring request (e.g., generic role `"Engineer"` spanning civil, mechanical, or software disciplines, and state-level location `"Texas"` covering distinct metro markets).
- **Expected Agent Behaviour:**
  1. Clarity evaluation detects critical ambiguity that would yield noisy or unrepresentative search results.
  2. Pauses graph execution via LangGraph `interrupt()` and asks **1 to 3 targeted clarifying questions** (e.g., engineering discipline/specialization, preferred Texas metro area or statewide scope, and target seniority level).
  3. Resumes execution via `Command(resume=...)` once the CSM supplies answers, updates the state, and records both the questions and user answers in Run Notes.
- **Expected Outcome:** Execution continues seamlessly from the `MemorySaver` checkpoint without restarting from scratch, producing a focused search plan and relevant market brief aligned to the CSM's clarifications.

#### UC-03: Analyse Compensation and Salary Disclosure
- **Trigger:** Postings retrieved for a validated search contain a mix of employer-disclosed salaries, API-predicted salaries (`salary_is_predicted`), and missing salary fields.
- **Expected Agent Behaviour:**
  1. Separates postings with disclosed compensation from postings with predicted salaries or missing values.
  2. Normalizes compensation values into a consistent currency and salary period (e.g., annualized in the target or requested reporting currency).
  3. Computes the percentage of postings disclosing compensation, the median salary, and the middle 50% range (25th–75th percentile) without fabricating missing salaries.
  4. Flags reliance on predicted salaries or low disclosure rates in Compensation notes, Insights confidence tags, and Run Notes.
- **Expected Outcome:** Accurate, non-misleading compensation benchmarks that clearly distinguish disclosed pay from predicted estimates and expose sample coverage to the CSM.

#### UC-04: Identify Frequently Requested Skills
- **Trigger:** Filtered, deduplicated postings have job descriptions ready for skill analysis.
- **Expected Agent Behaviour:**
  1. Extracts technical, domain, and tool skills per posting using Gemini structured output (processing in batches when more than 200 postings are retrieved).
  2. Normalizes skill names and merges spelling/formatting variants (e.g., casing, punctuation, spacing, or standard aliases) into canonical skill labels.
  3. Counts each normalized skill at most once per posting so repetitive mentions within one description do not inflate demand counts.
- **Expected Outcome:** A ranked list of the most frequently requested skills showing normalized skill names and per-posting frequency (count and percentage of analysed postings), while noting truncation limitations if Adzuna descriptions are clipped.

#### UC-05: Assess Hiring-Market Competitiveness
- **Trigger:** Demand statistics, compensation benchmarks, employer concentration, and skill breadth have been computed for the target market.
- **Expected Agent Behaviour:**
  1. Evaluates available signals—retrieved and total market volume, posting recency, employer competition, salary disclosure/dispersion, and skill specificity—to synthesize confidence-tagged insights.
  2. Assigns exactly one Hiring Outlook classification (`FAVOURABLE`, `COMPETITIVE`, or `HARD TO FILL`) alongside a concise one-line justification grounded in the collected evidence.
- **Expected Outcome:** An evidence-backed competitiveness assessment and actionable recommendations (suggested job title, salary band, and priority skills to emphasize) tailored for client advisory.

#### UC-06: Generate a Client-Ready Market Brief
- **Trigger:** All analysis, insight generation, and recommendation steps complete successfully.
- **Expected Agent Behaviour:**
  1. Validates the complete output against the canonical Pydantic report schema.
  2. Renders both a structured JSON artifact and a clean, readable Markdown brief containing Sections A through H (Summary through Run Notes), complete with posting evidence references.
- **Expected Outcome:** The CSM can read the brief directly in the web interface, download/copy the Markdown brief for client communication, or consume the JSON payload programmatically.

#### UC-07: Remember User Preferences Across Separate Sessions *(Stretch Goal)*
- **Trigger:** A CSM sets or demonstrates recurring preferences (such as preferred reporting currency, default market/country, brief tone/detail level, or whether to review search plans) and later starts a new session/thread.
- **Expected Agent Behaviour:**
  1. Persists non-sensitive user preferences in **LangGraph `Store`** across conversation threads.
  2. Retrieves stored preferences at the start of a new run to pre-populate optional defaults while allowing per-run overrides.
- **Expected Outcome:** Returning CSMs avoid re-entering recurring preferences across separate sessions, while Run Notes transparently record which stored defaults were applied.

---

## 4. Product Inputs

### 4.1 Input Fields

| Field | Description | Required | Notes / Handling |
| --- | --- | --- | --- |
| **Role** | Job title or requested occupation | **Yes** | Primary occupation query (e.g., `"Data Analyst"`, `"Senior Backend Engineer"`). |
| **Location** | City, state or geographical market | **Yes** | Geographic target used to resolve country endpoint and location filter (e.g., `"Bangalore"`, `"Austin, TX"`). |
| **Seniority** | Junior, mid-level, senior, etc. | No | Optional level qualifier used to refine search terms and filter off-level postings. |
| **Work mode** | Remote, hybrid or on-site | No | Optional workplace constraint incorporated into query planning or relevance filtering where supported. |
| **Currency** | Preferred reporting currency | No | Optional output currency preference (e.g., `INR`, `USD`); defaults to the target market's native currency if omitted. |
| **Additional requirements** | Optional hiring context | No | Free-text context such as domain/industry, required tech stack, contract type, or client constraints. |

### 4.2 Clarification Process for Incomplete or Ambiguous Requests
When an input request is missing critical context or contains broad ambiguity that could distort market benchmarks (such as a generic role title like `"Engineer"`, an overly broad region like `"Texas"` or `"India"`, or conflicting constraints):
- The agent's clarity-evaluation step routes execution to a human-in-the-loop clarification node powered by LangGraph `interrupt()`.
- The agent must formulate **between 1 and 3 targeted questions** designed specifically to resolve the ambiguity affecting search scope, compensation interpretation, or relevance filtering (avoiding generic or redundant questionnaires).
- Graph execution suspends cleanly via `MemorySaver` checkpointing until the user submits answers via `Command(resume=...)`.
- All clarification questions asked and user answers received are preserved in the state and surfaced in Section H (Run Notes) of the final brief.

---

## 5. Product Outputs

The agent's primary deliverable is a **Talent Market Brief** available in **both structured JSON and readable Markdown** formats. Every brief must contain the following eight sections:

### A. Summary
- A concise **2 to 3 sentence** executive overview describing the overall state of the talent market for the requested role and location, grounded in observed demand, compensation, and outlook findings.

### B. Demand and Volume
- **Number of relevant postings analysed:** Exact count of unique, relevance-filtered postings included in the analysis (distinct from raw API total `count`, which may also be noted separately for market scale context).
- **Posting recency:** Date distribution or age window of analysed postings (e.g., oldest/newest `created` timestamps or share posted within recent windows).
- **Top hiring employers:** Ranked list of companies with the highest posting counts in the analysed sample (excluding empty/unknown company placeholders where appropriate, while noting missing employer fields if prevalent).

### C. Compensation
- **Salary median:** Median annualized compensation figure computed strictly from valid compensation records.
- **Middle 50% salary range:** 25th percentile to 75th percentile compensation range.
- **Percentage of postings disclosing compensation:** Explicit disclosure rate (differentiating employer-disclosed salaries from API-predicted salaries where applicable).
- **Consistent currency and salary period:** All reported figures normalized to a single declared currency and pay period (e.g., annual salary), with normalization assumptions or exclusions documented.
- **Data integrity constraint:** Missing salaries must never be fabricated; predicted salaries (`salary_is_predicted`) must be distinguished from disclosed salaries.

### D. Skills
- **Most frequently requested skills:** Ranked list of top skills extracted from analysed postings.
- **Frequency by posting:** Posting count and/or percentage of analysed postings requesting each skill.
- **Normalized skill names & merged spelling variants:** Canonical skill labels with spelling, punctuation, and casing variants merged (e.g., `"PowerBI"` / `"Power BI"` -> `"Power BI"`).
- **Per-posting uniqueness rule:** Each normalized skill is counted **at most once per posting** regardless of how many times it appears inside a single job description.

### E. Insights
A collection of evidence-backed market insights. Every insight item **must** contain:
- **Finding:** Clear, specific analytical statement about the market.
- **Confidence tag:** `HIGH`, `MEDIUM`, or `LOW` (per Section 10).
- **Number of supporting postings:** Integer count of analysed postings backing the finding.
- **Evidence or supporting posting references:** Traceable posting identifiers, titles/companies, or URLs/references from the analysed dataset so a CSM can audit or cite the source.

### F. Recommendations
Actionable guidance tailored for the Joveo CSM and client:
- **Suggested job title:** Primary title grounded in clarified `effective_role` (supporting recurring equivalent title context may be noted without silently altering role, specialization, or seniority; scalar schema preserved per `Decision D-14`).
- **Recommended salary band:** Evidence-based `P25–P75` target compensation range in consistent currency/period grounded strictly in at least `3` verified employer-disclosed, closed-range records (or exact `"Insufficient disclosed salary data"` below `3`, never predicted pay, per `D-05`, `D-10`, `D-14`).
- **Skills to emphasize in the job description:** Up to `5` priority normalized **technical** skills ranked descending from observed market frequency (excluding generic soft skills per `D-03` and permitting `[]` in zero-posting mode, per `D-14`).

### G. Hiring Outlook
- **Classification:** **Exactly one** of Joveo's three standardized classifications:
  - `FAVOURABLE`
  - `COMPETITIVE`
  - `HARD TO FILL`
- **One-line justification:** A single concise sentence tying the chosen classification directly to the observed evidence.

### H. Run Notes
Full audit trail of the agent's execution, including:
- **Questions asked:** Any clarification questions presented to the user (or `"None"` if the request was clear).
- **User answers:** Verbatim or structured summary of responses provided via HITL resume (plus any search-plan edits if FR-25 is used).
- **Postings analysed:** Summary funnel (raw API count reported, total records fetched, duplicates removed, irrelevant records filtered, final analysed count).
- **Search expansions:** Queries executed, including any broadening retries triggered (up to 2 retries) and why.
- **Assumptions:** Currency/period normalization choices, country mapping, seniority/work-mode filtering assumptions, and applied user preferences.
- **Data limitations:** Observed caveats such as truncated job descriptions, missing salary fields, high share of predicted salaries, stale posting timestamps, or zero/low result counts.

---

## 6. Functional Requirements

Priorities follow documentation conventions: **Mandatory** (core assessment baseline), **Recommended** (strong quality/UX expectations), and **Stretch** (good-to-have capabilities).

| ID | Requirement | Description | Priority |
| --- | --- | --- | --- |
| **FR-01** | **Hiring request intake** | Accept structured and/or natural-language hiring request inputs covering `Role` and `Location` (required) plus optional `Seniority`, `Work mode`, `Currency`, and `Additional requirements`. | Mandatory |
| **FR-02** | **Request clarity evaluation** | Evaluate whether the hiring request is sufficiently specific and unambiguous to construct a valid job-market search plan. | Mandatory |
| **FR-03** | **HITL clarification via `interrupt()`** | When ambiguity or missing critical context is detected, pause graph execution using LangGraph `interrupt()` and present 1 to 3 targeted clarifying questions. | Mandatory |
| **FR-04** | **Resume execution via `Command(resume=...)`** | Resume the interrupted graph thread from its `MemorySaver` checkpoint using `Command(resume=...)`, incorporating user answers into typed state. | Mandatory |
| **FR-05** | **Search planning** | Generate a structured search plan specifying primary query, title variants, normalized location/country, date range (`max_days_old` or recency window), and target posting count. | Mandatory |
| **FR-06** | **Real job retrieval through Adzuna API** | Query live job postings from the Adzuna Jobs Search API using authenticated credentials loaded from environment variables. | Mandatory |
| **FR-07** | **Expose jobs API through a LangChain `@tool`** | Wrap Adzuna job retrieval as a typed LangChain `@tool` with clear docstrings and argument schema. | Mandatory |
| **FR-08** | **LLM-determined tool arguments** | Allow the Gemini LLM (via tool calling) to determine appropriate arguments when invoking the Adzuna search tool based on the search plan. | Mandatory |
| **FR-09** | **Deduplicate retrieved postings** | Detect and remove duplicate postings across pages or query variants using posting ID and normalized `(title, company, location)` keys. | Mandatory |
| **FR-10** | **Filter irrelevant postings** | Filter out off-target postings that do not match the requested role, seniority/domain intent, or geographic scope. | Mandatory |
| **FR-11** | **Evaluate posting sufficiency** | Check via conditional routing whether the count of unique, relevant postings meets sufficiency criteria for reliable market analysis. | Mandatory |
| **FR-12** | **Broaden searches (max 2 retries)** | When retrieved relevant postings are insufficient (or zero), execute a broadened search plan (e.g., wider title variants, broader nearby location, or relaxed date range) with a **maximum of 2 retries**. | Mandatory |
| **FR-13** | **Batch analysis for >200 postings** | Process postings in bounded batches whenever more than 200 relevant postings are retrieved so LLM context limits and latency remain controlled. | Mandatory |
| **FR-14** | **Extract skills using structured output** | Extract skills (and structured posting metadata where needed) from job descriptions using Gemini `.with_structured_output(...)` backed by Pydantic models. | Mandatory |
| **FR-15** | **Merge skill variants & count once per posting** | Normalize extracted skill names, merge spelling/casing variants, and increment each canonical skill's frequency at most once per posting. | Mandatory |
| **FR-16** | **Calculate demand statistics** | Compute analysed posting volume, API total count context, posting recency metrics, and top hiring employers using deterministic Python calculations. | Mandatory |
| **FR-17** | **Calculate compensation statistics** | Compute salary median, middle 50% (25th–75th percentile) range, disclosure percentage, and predicted-vs-disclosed breakdown in a consistent currency and period without fabricating missing salaries. | Mandatory |
| **FR-18** | **Generate confidence-tagged insights** | Synthesize market insights where every insight includes a finding, a confidence tag (`HIGH`/`MEDIUM`/`LOW`), supporting posting count, and traceable posting references. | Mandatory |
| **FR-19** | **Generate hiring recommendations** | Produce actionable recommendations (suggested job title, recommended salary band, skills to emphasize) and assign one Hiring Outlook classification (`FAVOURABLE`, `COMPETITIVE`, or `HARD TO FILL`) with a one-line justification. | Mandatory |
| **FR-20** | **Produce structured Pydantic output** | Validate the complete Talent Market Brief against a strict top-level Pydantic schema covering Sections A through H. | Mandatory |
| **FR-21** | **Render JSON and Markdown reports** | Export and display the validated market brief as both clean JSON and human-readable Markdown. | Mandatory |
| **FR-22** | **Preserve run notes and evidence references** | Record clarification Q&As, search expansions, posting counts, assumptions, data limitations, and posting IDs/links throughout the graph run and include them in the final brief. | Mandatory |
| **FR-23** | **Handle API failures and malformed LLM responses** | Catch HTTP/network errors, timeouts, empty/zero-result payloads, and LLM parsing/validation failures cleanly without crashing the application, surfacing actionable diagnostics in Run Notes or UI errors. | Mandatory |
| **FR-24** | **Support a minimal interactive web interface** | Provide a Streamlit web application where CSMs submit requests, respond to HITL interruptions/clarifications, view progress, and inspect/download Markdown and JSON briefs. | Recommended |
| **FR-25** | **Search-plan approval or modification before fetching** | Pause via `interrupt()` after search planning so the CSM can approve or modify planned title variants, location, date range, or target count prior to calling the Adzuna API. | Recommended |
| **FR-26** | **Parallel batch analysis using LangGraph `Send`** | Fan out skill-extraction/analysis batches in parallel across worker nodes using LangGraph's `Send` API and aggregate results back into typed state. | Stretch |
| **FR-27** | **Fallback or retry handling for malformed model output** | Automatically retry or invoke a repair/fallback pass with bounded attempts when structured LLM output fails Pydantic validation before degrading gracefully. | Recommended |
| **FR-28** | **Remember user preferences across runs using LangGraph `Store`** | Persist and recall CSM preferences (e.g., default reporting currency, default market, or output preferences) across separate sessions/threads via LangGraph `Store`. | Stretch |

---

## 7. Non-Functional Requirements

| ID | Category | Requirement & Practical Acceptance Criteria | Priority |
| --- | --- | --- | --- |
| **NFR-01** | **Reliability** | The LangGraph workflow must handle transient external failures (Adzuna HTTP 429/5xx, network timeouts, Gemini errors) and zero-result queries without unhandled exceptions. **Acceptance:** Automated tests verify graceful handling of HTTP errors, timeouts, empty result sets, and HITL interrupt/resume cycles. | Mandatory |
| **NFR-02** | **Data Accuracy** | Quantitative metrics (posting counts, deduplication counts, salary median, 25th/75th percentiles, disclosure percentage, per-posting skill frequencies) must be computed deterministically in Python rather than estimated by the LLM. Missing salaries must never be imputed, and predicted salaries must be separated from disclosed salaries. **Acceptance:** Unit tests confirm deterministic math matches expected outputs on fixture datasets. | Mandatory |
| **NFR-03** | **Evidence Traceability** | Every insight in Section E and every aggregate count in Sections B–D must trace back to actual retrieved postings stored in graph state, with posting IDs/references preserved in Run Notes and Insights. **Acceptance:** Schema validation verifies non-empty evidence references and supporting posting counts for all insights (when analysed postings > 0). | Mandatory |
| **NFR-04** | **Security & API Key Management** | `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, and `GEMINI_API_KEY` must be loaded solely from environment variables / `.env` (gitignored), never hardcoded in source files, committed to Git, or leaked in logs, exceptions, Run Notes, or UI outputs. **Acceptance:** Error-redaction helpers strip credentials from exception messages; `.env` remains untracked. | Mandatory |
| **NFR-05** | **Performance** | Standard end-to-end runs (fetching up to ~50–200 postings and running structured extraction) should complete within a practical interactive timeframe for a CSM session, using batched extraction (and optionally `Send` parallelism) for >200 postings. **Acceptance:** Batching prevents single-prompt context overflow and bounds per-call latency. | Recommended |
| **NFR-06** | **API Quota Efficiency** | The agent must minimize unnecessary Adzuna and Gemini API calls through targeted search planning, deduplication before LLM extraction, capped search broadening (max 2 retries), and optional pre-fetch search-plan review. **Acceptance:** Search retry count never exceeds 2; duplicate postings are removed prior to LLM skill extraction. | Mandatory |
| **NFR-07** | **Maintainability** | Codebase must maintain clear separation of concerns across graph state/routing, nodes, LangChain tools, Pydantic schemas, deterministic analytics services, configuration, and Streamlit UI, accompanied by clear docstrings and a complete README. **Acceptance:** Modular package structure under `src/talent_scout/` with passing `pytest` suite using mocked external APIs. | Mandatory |
| **NFR-08** | **Reproducibility** | All search queries executed, clarification Q&As, retry expansions, normalization assumptions, and model configurations must be recorded in Run Notes and JSON output so a CSM or reviewer can understand how a brief was produced. **Acceptance:** Output JSON contains complete Run Notes sufficient to reconstruct query inputs and filtering funnel. | Mandatory |
| **NFR-09** | **Graceful Degradation** | When data is sparse, zero results are returned after retries, salary disclosure is 0%, or descriptions are heavily truncated, the agent must still produce a valid brief (or clear no-data advisory) marked with `LOW` confidence and explicit data limitations rather than failing or hallucinating statistics. **Acceptance:** Simulated zero-result and partial-data test runs return valid schema-compliant briefs with accurate caveats. | Mandatory |
| **NFR-10** | **Structured Validation** | All tool inputs, search plans, extracted skill records, and final brief outputs must be validated via Pydantic v2 models at module boundaries. **Acceptance:** Invalid model payloads trigger validation errors and bounded fallback/retry handling rather than silently propagating corrupt data. | Mandatory |

---

## 8. Technical Constraints

### 8.1 Mandated Technology Stack
All implementation work must conform to the following technology choices (verified against `requirements.txt` and `.env.example` in the repository):

| Component | Technology | Repository / Environment Notes |
| --- | --- | --- |
| **Language** | Python | Virtual environment configured in `.venv` |
| **Workflow orchestration** | LangGraph | `langgraph==1.3.3` |
| **LLM integration** | LangChain | `langchain==1.6.0`, `langchain-core==1.9.4`, `langchain-google-genai==4.6.0` |
| **LLM provider** | Google Gemini | Authenticated via `GEMINI_API_KEY` |
| **Configured model** | `gemini-3.5-flash-lite` | Configured via `GEMINI_MODEL=gemini-3.5-flash-lite` in `.env.example` (verified via `.cache/gemini/usage.json`) |
| **Jobs data provider** | Adzuna API | Authenticated via `ADZUNA_APP_ID` and `ADZUNA_APP_KEY` |
| **Data validation** | Pydantic | `pydantic==2.14.4` |
| **Checkpointing** | `MemorySaver` | `langgraph-checkpoint==4.3.2` |
| **Long-term memory** | LangGraph `Store` | Cross-session preference persistence (Stretch goal) |
| **Frontend** | Streamlit | `streamlit==1.68.0` |
| **Environment management** | Python `venv` + `python-dotenv` | `python-dotenv==1.2.4` |
| **Testing** | `pytest` | `pytest==9.2.0`, `pytest-mock==3.17.0` |
| **Version control** | Git + GitHub | Active working branch: `develop` |

### 8.2 Mandatory Architectural Rules
The following architectural constraints are **non-negotiable** for the LangGraph implementation:
1. **LangGraph `StateGraph` is mandatory:** The agent workflow must be built explicitly using LangGraph's `StateGraph`, not an ad-hoc loop or opaque single-chain prompt.
2. **Typed state schema is mandatory:** Graph state must use an explicit typed schema (`TypedDict` or Pydantic `BaseModel` with appropriate reducers for accumulating postings, messages, and run notes).
3. **`interrupt()` and `Command(resume=...)` are mandatory:** Human-in-the-loop pauses (clarification questions and optional search-plan approval) must use LangGraph's native `interrupt()` and `Command(resume=...)` primitives.
4. **`MemorySaver` checkpointing is mandatory:** The compiled graph must attach a `MemorySaver` checkpointer and pass thread configuration (`thread_id`) so interrupted runs persist and resume reliably.
5. **Conditional routing must be implemented in the graph:** Conditional edges must govern key control-flow branches (e.g., clear vs. ambiguous request routing, sufficient vs. insufficient postings routing with max-2 retry cap, batch processing for >200 postings).
6. **Jobs API must be exposed as a LangChain `@tool`:** Adzuna search functionality must be wrapped in a LangChain tool and invoked with LLM-determined arguments.
7. **Structured output must use Pydantic models:** Search plans, skill extraction batches, and the final Talent Market Brief must use Pydantic models for structured LLM output and validation.

---

## 9. Data Sources and Limitations

### 9.1 Primary Data Source
The **Adzuna Jobs Search API** (`https://api.adzuna.com/v1/api/jobs/{country}/search/{page}`) is the primary source of live job postings.

### 9.2 Observed API Probe Findings
On 2026-12-12, controlled baseline probes were executed via `scripts/probe_adzuna.py` (cached under `.cache/adzuna/`, `results_per_page=50`). The probes yielded the following **observed empirical findings**:

| Probe Market & Query | API Total `count` | Retrieved Records | Salary Coverage (`salary_min` & `salary_max`) | Predicted Salary Records (`salary_is_predicted="1"`) | Duplicate Extra Records (Normalized Title + Company + Location) | Descriptions Appearing Truncated |
| --- | --- | --- | --- | --- | --- | --- |
| **India — Data Analyst, Bangalore** (`country=in`) | 634 | 50 | 52% (26/50) | 0% (0/50) | 6 extra records across 5 duplicate groups (44 unique) | 94% (47/50; max length 500 chars) |
| **USA — Software Engineer, Austin** (`country=us`) | 2,437 | 50 | 100% (50/50) | 92% (46/50) | 0 extra records (50 unique) | 100% (50/50; min/median/max length 500 chars) |
| **India — Rust Developer, Indore** (`country=in`) | 0 | 0 | N/A | N/A | N/A | N/A |

Additional observations from the cached probe payloads:
- In the Bangalore probe, posting `created` dates ranged from `2019-06-05` to `2026-12-12`, and `contract_type` was missing in 94% (47/50) of records.
- In the Austin probe, `contract_type` was missing in 94% (47/50) and `contract_time` was missing in 48% (24/50) of records.

> **Important Caveat:** These figures are **observed probe results** from specific sample queries on 2026-12-12, **not** permanent characteristics of every Adzuna API response across all markets, roles, or time windows.

### 9.3 Engineering Implications
These probe findings directly dictate six mandatory design requirements for the agent:
1. **Missing salaries must not be invented:** Because disclosed salary coverage can be partial (e.g., 52% in Bangalore) or absent, the agent must compute salary statistics strictly over available salary records, report the exact disclosure rate, and never impute missing compensation.
2. **Predicted salaries must be distinguished from disclosed salaries:** In markets like the US, Adzuna may return 100% salary coverage where 92% of records are algorithmically predicted (`salary_is_predicted="1"`). The brief must separate or clearly flag predicted vs. employer-disclosed salaries so CSMs do not present model estimates as employer-posted budgets.
3. **Truncated descriptions limit skill extraction accuracy:** Adzuna descriptions in the probes were capped at 500 characters and truncated 94%–100% of the time. Skills appearing later in a full job posting may be missing from the snippet. The agent must document this limitation in Run Notes and factor description completeness into confidence assessments rather than claiming exhaustive skill coverage.
4. **Duplicate postings must be removed:** The Bangalore probe contained 6 duplicate records among 50 results. Deduplication by ID and normalized `(title, company, location)` must run before employer counts, salary statistics, or skill frequencies are calculated.
5. **Zero-result searches must be handled gracefully:** Niche role/location combinations (e.g., `Rust Developer, Indore`) can return `count=0`. The graph must trigger bounded query broadening (up to 2 retries) and, if still empty, produce a clear, honest low-volume / no-data brief instead of crashing or fabricating insights.
6. **API-reported total counts must not be confused with retrieved or analysed postings:** Adzuna's `count` field (e.g., 634 or 2,437) reflects the total matching index count, whereas only paginated, deduplicated, and relevance-filtered records (e.g., 44–50+ postings) are actually analysed. Section B and Section H must keep these two numbers distinct.

### 9.4 Adzuna Development API Quota Constraints
Development and verification operate under a strict Adzuna API budget:
- **Initial quota:** 25 API calls.
- **Calls consumed during initial probing:** Approximately 3 calls (recorded in `.cache/adzuna/usage.json`).
- **Remaining quota at the time of documentation:** Approximately 22 API calls.
- **Development usage policy:**
  - Do not make unnecessary live Adzuna API calls during development.
  - Prefer cached probe responses, local test fixtures, and mocked API responses for unit/integration testing (`pytest`).
  - Live Adzuna API calls must be intentional and strictly necessary (such as final end-to-end verification and generating required sample runs).

---

## 10. Confidence Classification

Every analytical insight in Section E (and any overall assessment relying on evidence strength) must carry one of three standardized confidence classifications:

| Confidence Tag | Definition |
| --- | --- |
| **`HIGH`** | Strong, consistent evidence across many postings. |
| **`MEDIUM`** | Partial or mixed evidence; conclusions require caveats. |
| **`LOW`** | Thin evidence; conclusions are directional only. |

### 10.1 Factors Determining Confidence
Confidence classification must depend holistically on three dimensions of the underlying evidence:
1. **Evidence Quantity:** The number of unique, relevant postings supporting the finding.
2. **Coverage:** The share of analysed postings containing the required signal (e.g., disclosed compensation coverage or non-truncated skill text).
3. **Consistency:** Agreement across postings (e.g., tight compensation interquartile range vs. wide dispersion, or clear consensus on core skills vs. fragmented requirements).

> **Engineering Baseline Status (`Decision D-12 — RESOLVED: User approved`):** Quantitative thresholds mapping `(supporting posting count, insight coverage %, consistency)`, truncation/predicted-heavy caps, and core-dimension aggregation rules are formally calibrated as approved project engineering baselines in [`docs/CONFIDENCE_THRESHOLDS.md`](docs/CONFIDENCE_THRESHOLDS.md) (distinct from official Joveo corporate standards and subject to post-validation recalibration).

---

## 11. Hiring Outlook

Section G of every Talent Market Brief must assign **exactly one** of Joveo's three standardized Hiring Outlook classifications, verbatim:

| Classification | Joveo Definition |
| --- | --- |
| **`FAVOURABLE`** | Plenty of talent relative to demand; standard pay is competitive. |
| **`COMPETITIVE`** | Many employers are chasing the same profile; pay and job-ad quality matter. |
| **`HARD TO FILL`** | Scarce talent or high demand; expect longer time-to-hire or premium pay. |

### 11.1 Evidence Grounding & Pending Calibration
- The selected Hiring Outlook classification must be explicitly supported by the observed evidence (posting volume, employer competition, salary dispersion/disclosure, skill scarcity, and any zero/low-supply signals) and accompanied by a concise **one-line justification**.
- **Engineering Baseline Status (`Decision D-13 — RESOLVED: User approved`):** Deterministic observed-sample signal-derivation rules mapping Phase 5 analytics into `OutlookSignals` (describing the observed posting sample rather than actual candidate availability, with zero external salary benchmarks) and strict precedence rules are formally documented in [`docs/HIRING_OUTLOOK_RULES.md`](docs/HIRING_OUTLOOK_RULES.md), distinct from Joveo's official qualitative definitions and subject to post-validation recalibration.

---

## 12. Non-Goals

To maintain strict scope discipline and alignment with Joveo's decision-support goal, the Talent Market Scout Agent explicitly **excludes**:
- Applicant tracking systems (ATS) or requisition lifecycle management.
- Candidate application management, pipeline tracking, or interview scheduling.
- Recruitment CRM functionality (candidate outreach, messaging, or nurture campaigns).
- Automated candidate screening, resume parsing, or candidate ranking/scoring.
- Automated hiring, shortlisting, or rejection decisions.
- Direct job application submission on behalf of candidates or automated job posting/publishing to Adzuna or other boards.
- Replacement of professional labour-market research or formal compensation consulting studies.
- Fabrication, interpolation, or guessing of missing salary figures, employer counts, or unverified market statistics.
- Scraping third-party websites or job boards whose terms of service prohibit automated scraping (all live job data must come from sanctioned APIs such as Adzuna).

---

## 13. Success Criteria

Acceptance criteria are structured directly around Joveo's technical assessment evaluation rubric:

| Evaluation Area | Weight | What Successful Completion Means |
| --- | --- | --- |
| **Graph architecture and state design** | **25%** | Clean, explicit LangGraph `StateGraph` with typed state schema and reducers; well-factored single-responsibility nodes; explicit conditional routing (ambiguity check, posting sufficiency with max-2 broadening retries, >200 batch handling); Adzuna wrapped as a LangChain `@tool` with LLM-determined arguments; `MemorySaver` checkpointing. |
| **Human-in-the-loop and robustness** | **20%** | Reliable `interrupt()` and `Command(resume=...)` flow asking 1–3 targeted clarifying questions without losing state; graceful error handling for API failures, rate limits, timeouts, zero-result queries, and malformed LLM outputs; no crashes or silent failures. |
| **Output quality** | **20%** | Client-ready, accurate market briefs containing all required Sections A–H in both JSON and Markdown; deterministic stats (median, middle 50%, disclosure %, per-posting unique skill counts); normalized skills; accurate separation of predicted vs. disclosed salaries; evidence-backed confidence tags and Joveo Hiring Outlook labels. |
| **Prompting and structured output** | **15%** | Well-engineered prompts that constrain tool calls, clarification quality, and insight synthesis without hallucination; strict Pydantic v2 structured output models for search plans, skill extraction, and final briefs; effective handling of truncated descriptions. |
| **Code quality and README** | **10%** | Modular, readable, type-annotated Python code under `src/talent_scout/`; clear unit/integration tests in `pytest` (using mocked APIs); comprehensive `README.md` covering architecture, setup, `.env` configuration, and execution instructions. |
| **Good-to-have and stretch goals** | **5%** | Implementation of high-value enhancements such as search-plan approval/modification (`interrupt()`), parallel batch processing via LangGraph `Send`, automated structured-output repair/retry fallbacks, cross-session preference memory via LangGraph `Store`, and optional live deployment. |
| **Write-up** | **5%** | Clear, concise one-page technical write-up summarizing architecture choices, trade-offs, observed Adzuna/Gemini data realities, and key learnings. |

---

## 14. Risks and Dependencies

| Risk / Dependency | Impact | Proposed Mitigation |
| --- | --- | --- |
| **Adzuna API availability and quotas** | Free/developer tier limits or service downtime could block live job retrieval or fail during demos/testing. | Minimize calls per run via smart query planning, cap broadening retries at 2, cache/fixture sample payloads for `pytest` and demo fallback, and surface clear error messages when quotas are reached. |
| **Gemini API availability and quotas** | Model rate limits, transient 5xx errors, or deprecated model IDs could interrupt extraction or synthesis. | Parameterize `GEMINI_MODEL` via `.env` (`gemini-3.5-flash-lite`), use batched extraction to reduce request volume, implement bounded retry/backoff, and separate deterministic math from LLM calls. |
| **Incomplete job descriptions** | Adzuna descriptions capped/truncated (~500 chars in probes) omit lower-section requirements, biasing skill counts toward skills mentioned early in postings. | Document truncation prevalence in Run Notes, adjust confidence tags (`MEDIUM`/`LOW`) when descriptions are heavily truncated, and avoid claiming exhaustive skill coverage. |
| **Missing salary information** | Low disclosure rates reduce sample size for median and percentile benchmarks or leave compensation empty. | Never invent missing salaries; report exact disclosure %; downgrade compensation insight confidence when sample size is small; clearly state `"Insufficient disclosed salary data"` when absent. |
| **Predicted compensation** | High rates of `salary_is_predicted="1"` (e.g., 92% in US Austin probe) can mislead clients if treated as employer-disclosed pay. | Separate disclosed vs. predicted statistics (or clearly label predicted share), note predicted-salary reliance in Section C and Run Notes, and reflect this in confidence tags. |
| **Duplicate postings** | Repeated listings across pages or reposted ads distort employer rankings, volume, and skill frequency. | Deduplicate by posting ID and normalized `(title, company, location)` immediately after retrieval and record duplicate counts in Run Notes. |
| **Small market sample sizes** | Niche roles or smaller cities (e.g., `Rust Developer, Indore` returning 0 results) yield too few postings for statistical confidence. | Trigger conditional query broadening (up to 2 retries across title variants, nearby geography, or wider recency); tag resulting insights `LOW` confidence and clearly report sample size caveats. |
| **LLM hallucinations** | The model could invent employer names, salary numbers, or unsupported market claims. | Perform all numerical calculations in deterministic Python; enforce Pydantic schemas requiring explicit posting references and counts; instruct prompts to cite only state-grounded data. |
| **Model output validation failures** | Malformed JSON or schema mismatches from Gemini could break downstream rendering. | Use LangChain `.with_structured_output(..., include_raw=True)` with Pydantic validation, bounded retry/repair fallback (FR-27), and graceful error reporting (FR-23). |
| **API timeouts and rate limits** | Long-running batch calls or slow Adzuna/Gemini responses could hang the Streamlit UI. | Configure explicit HTTP/LLM request timeouts, use bounded batch sizes (and `Send` parallelism where implemented), apply exponential backoff for transient 429s, and display clear UI status feedback. |

---

## 15. Project Scope and Delivery

### 15.1 Deliverables Checklist

| # | Deliverable | Classification | Description |
| --- | --- | --- | --- |
| **1** | **Public GitHub repository** | Mandatory | Clean repository containing source code, tests, docs, and commit history with secrets excluded. |
| **2** | **README and setup instructions** | Mandatory | `README.md` detailing architecture diagram/overview, Python `venv` setup, `.env` setup, running Streamlit, and running `pytest`. |
| **3** | **`.env.example`** | Mandatory | Template listing required environment variables (`ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, `GEMINI_API_KEY`, `GEMINI_MODEL`, `APP_ENV`, `LOG_LEVEL`) without real secrets. *(Already present in repo.)* |
| **4** | **Two sample runs** | Mandatory | Saved sample execution outputs (under `samples/`) demonstrating end-to-end briefs—e.g., one clear request (`Data Analyst, Bangalore`) and one ambiguous/HITL request (`Engineer, Texas`)—in Markdown and JSON. |
| **5** | **One-page technical write-up** | Mandatory | Concise technical summary explaining graph design, HITL decisions, data limitations, and engineering trade-offs. |
| **6** | **Two-to-three-minute demo walkthrough** | Mandatory | Recorded or live walkthrough demonstrating intake, HITL clarification (`interrupt()` / `Command(resume=...)`), tool execution, and final brief outputs. |
| **7** | **Working application** | Mandatory | Complete LangGraph agent + Streamlit UI passing offline `pytest` verification and supporting live Adzuna + Gemini runs. |
| **8** | **Deployed application link** | Recommended | Hosted Streamlit demo URL (e.g., Streamlit Community Cloud) for evaluator access without local setup. |
| **9** | **Long-term preference memory** | Stretch Goal | Cross-session CSM preference persistence implemented using LangGraph `Store` (FR-28). |

---

## 16. Pending Design Decisions (To Be Finalized in Design / Implementation)

The following implementation details are intentionally left open at the PRD stage and must be resolved in the technical design phase before coding:

1. **Confidence Classification Thresholds (Section 10):** Resolved for implementation via **`Decision D-12`** in `docs/CONFIDENCE_THRESHOLDS.md` *(approved engineering baseline; post-validation recalibration preserved)*.
2. **Hiring Outlook Calibration Logic (Section 11):** Resolved for implementation via **`Decision D-13`** in `docs/HIRING_OUTLOOK_RULES.md` *(observed-sample deterministic derivation & precedence; no external benchmarks)*.
3. **Posting Sufficiency Threshold & Broadening Order (FR-11, FR-12):** Minimum count of relevant deduplicated postings required before triggering query broadening, and exact sequence of broadening strategies across the maximum 2 retries (e.g., title relaxation -> location expansion -> date window expansion).
4. **Pagination & Fetch Cap Policy (FR-05, FR-13):** Target number of Adzuna pages/postings fetched per standard query versus high-volume markets, and exact batch size used when >200 postings are retrieved.
5. **Currency & Salary Period Normalization Rules (Section 5C, UC-03):** Exact handling of cross-currency conversion (fixed lookup vs. FX handling vs. reporting in native currency with disclaimer) and treatment of `salary_is_predicted="1"` records in primary vs. secondary compensation metrics.
6. **Adzuna Country-Code & Location Resolution (FR-05):** Deterministic mapping vs. LLM mapping from arbitrary user locations (e.g., `"Bangalore"`, `"Texas"`, `"London"`) to Adzuna's supported country endpoints (`in`, `us`, `gb`, etc.).
7. **LangGraph `Store` Schema & Namespace (FR-28):** Key structure and user/session identifier mechanism in Streamlit for persisting CSM preferences across sessions.
