# UI/UX Design Specification: Talent Market Scout Agent

| Document Metadata | Value |
| --- | --- |
| **Product Name** | Talent Market Scout Agent |
| **Organization** | Joveo (AI Enablement Intern Technical Assessment) |
| **Document Path** | `docs/UI_DESIGN.md` |
| **Target UI Stack** | Streamlit (`streamlit==1.68.0`, `FR-24` — Recommended) |
| **Authoritative Sources** | `docs/PRD.md`, `docs/REQUIREMENTS_TRACEABILITY.md`, `docs/TECH_STACK.md`, `docs/APP_FLOW.md`, `docs/ARCHITECTURE.md`, `docs/STATE_SCHEMA.md`, `docs/DATA_CONTRACTS.md`, `docs/CONFIDENCE_THRESHOLDS.md`, `docs/HIRING_OUTLOOK_RULES.md`, `docs/SEARCH_SUFFICIENCY_RULES.md`, `docs/NORMALIZATION_RULES.md` |
| **Target Branch** | `develop` |
| **Status** | Draft — Pre-Implementation UI/UX Specification |
| **Last Updated** | 2026-12-13 |

> **Scope & Implementation Status Disclaimer:** This document defines the complete planned UI/UX specification for the Streamlit frontend (`FR-24`). At this stage, no Streamlit screens, LangGraph nodes, or UI helpers have been implemented in `src/talent_scout/`. Where interface behavior depends on unresolved upstream decisions (such as exact predicted-salary display policy, generic soft-skill persistence, or LangGraph `Store` preference schemas), those dependencies are explicitly documented in **Section 14** rather than silently finalized here.

---

## 1. Design Principles

The **Talent Market Scout Agent** is a **recruiter and Joveo Customer Success Manager (CSM) market-intelligence decision-support workspace**—not a candidate job board and not an autonomous hiring system. Adapting the human-centered product philosophy exemplified by Elip AI (`tryelip.ai` — specifically plain-English explainability, conversational intent over rigid form sprawl, zero cold-start friction, and signal clarity) to a B2B workforce-intelligence context without adopting any external branding or layout assets yields five core UI principles:

1. **Explain the "Why" Behind Every Signal ("Good Insights Have Reasons"):**
   - Never show a bare rating (`COMPETITIVE`, `HARD TO FILL`, `MEDIUM`) or a bare number without immediately explaining what evidence supports it. Every insight pairs its finding with a confidence badge, supporting posting count, and traceable Adzuna references (`FR-18`, `NFR-03`).
2. **Intent-First Intake Over Overwhelming Filter Forms:**
   - Let a CSM express a hiring need concisely—either in plain language or with minimal structured fields (`Role`, `Location`, optional qualifiers)—rather than forcing 15 upfront dropdowns (`FR-01`). Trigger targeted `1`–`3`-question clarification only when ambiguity genuinely blocks accurate research (`FR-02`, `FR-03`).
3. **Explicit Human Control Before Consequential Actions:**
   - The interface never silently guesses critical parameters or spends limited Adzuna quota without transparent visibility. Mandatory clarification (`FR-03`/`FR-04`) and Recommended pre-fetch search-plan review (`FR-25`) make pauses, query edits, and cancellation unmistakable.
4. **Honest Separation of Fact, Inference, and Limitation:**
   - Visually and textually distinguish observed employer-disclosed compensation from Adzuna predicted estimates, Adzuna index totals (`api_total_count`) from deduplicated analysed postings (`filtered_postings`), and LLM prose synthesis from deterministic Python calculations (`NFR-02`, `NORMALIZATION_RULES.md`).
5. **Restrained Editorial Clarity (Zero Decorative Clutter):**
   - Treat the final output like a client-ready intelligence briefing document, not a generic SaaS metric dashboard. Every component, chart, badge, and expander must answer a concrete CSM question.

---

## 2. Visual Direction and Design Tokens

### 2.1 Aesthetic Direction
- **Character:** Calm, institutional B2B research workstation—high typographic hierarchy, crisp hairline separation, generous whitespace, tabular numerical alignment, and muted semantic status accents.
- **Explicit Anti-Cliché Rules (Strictly Prohibited):**
  - No purple/blue hero gradients, neon glows, glassmorphism blurs, or floating decorative orbs/blobs.
  - No pill-tag proliferation or boxing every single paragraph into identical rounded cards.
  - No emoji characters in navigation, headings, status tags, or buttons.
  - No robot/brain/sparkle AI illustrations, fake customer testimonials, fabricated logos, or invented benchmark stats.
  - No gratuitous donut charts, 3D visuals, or meaningless single-number KPI tiles unrelated to workflow tasks.

### 2.2 Design Tokens

| Token Group | Token Name | Value / Specification | Usage Rule |
| --- | --- | --- | --- |
| **Background Canvas** | `--bg-canvas` | `#F7F8FA` (Cool off-white stone) | Main Streamlit workspace background. |
| **Surface / Paper** | `--bg-surface` | `#FFFFFF` | Active brief document area, review panels, tables. |
| **Subtle Surface** | `--bg-subtle` | `#F1F3F6` | Sidebar background, secondary tables, code/JSON preview, expanders. |
| **Ink Primary** | `--text-primary` | `#111827` | Headings, body copy, metric numerals (`>= 12:1` on white). |
| **Ink Secondary** | `--text-secondary` | `#4B5563` | Captions, axis labels, provenance sub-notes (`>= 7:1` on white). |
| **Ink Muted** | `--text-muted` | `#6B7280` | Footnotes, timestamps (`>= 4.6:1` on white — passes WCAG AA). |
| **Border Hairline** | `--border-default` | `#D1D5DB` / `#E5E7EB` | Section dividers, table rules, restrained `1px` panel borders. |
| **Primary Accent** | `--accent-primary` | `#1D4ED8` (Deep Institutional Blue) | Primary CTA buttons, active step markers, outbound posting links. |
| **Primary Hover** | `--accent-hover` | `#1E40AF` | Primary button hover/focus fill. |
| **Status: Positive / High / Favourable** | `--status-positive-fg` / `--bg` | `#166534` on `#DCFCE7` (border `#86EFAC`) | `HIGH` confidence, `FAVOURABLE` outlook, `completed` status. |
| **Status: Warning / Medium / Competitive** | `--status-warn-fg` / `--bg` | `#92400E` on `#FEF3C7` (border `#FCD34D`) | `MEDIUM` confidence, `COMPETITIVE` outlook, data-limitation callouts. |
| **Status: Alert / Low / Hard to Fill** | `--status-alert-fg` / `--bg` | `#991B1B` on `#FEE2E2` (border `#FCA5A5`) | `LOW` confidence, `HARD TO FILL` outlook, `failed` diagnostics. |
| **Status: Info / Degraded** | `--status-info-fg` / `--bg` | `#1E3A8A` on `#DBEAFE` (border `#93C5FD`) | HITL review prompts, broadening notices, neutral context banners. |
| **Radius** | `--radius-sm` / `--radius-md` | `4px` (badges/inputs), `6px` (panels) | Tight, crisp corners; avoid bloated pill/card radii (`16px+`). |
| **Elevation** | `--shadow-none` / `--shadow-xs` | Hairline `1px` borders preferred; max `0 1px 2px rgba(17,24,39,0.05)` | No heavy drop shadows or floating card illusions. |

---

## 3. Typography, Spacing, Color, Borders, and Component Conventions

### 3.1 Typography & Spacing Scale
- **Font Stack:** Clean sans-serif UI (`"Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif`) for prose and labels; monospace (`"JetBrains Mono", "Consolas", monospace`) strictly for `posting_id`, ISO currency/country codes, query signatures, and raw JSON preview.
- **Numerical Alignment:** Enforce `font-variant-numeric: tabular-nums` on all salary benchmarks, percentages, and posting counts so columns align vertically.
- **Type Scale:**
  - Page / Brief Title (`H1`): `24px` (`1.5rem`), weight `600`, tight tracking.
  - Major Section Heading (`H2`, Sections `A`–`H`): `18px` (`1.125rem`), weight `600`, separated by crisp horizontal rules (`1px solid #E5E7EB`).
  - Subsection / Panel Title (`H3`): `15px` (`0.9375rem`), weight `600`.
  - Body / Insight Finding: `14px`–`15px`, weight `400`, line-height `1.55`.
  - Provenance Caption / Audit Metadata: `12.5px` (`0.78rem`), `#4B5563`.
- **Spacing Rhythm (`8px` grid):** `8px` tight gap (label to control), `16px` standard vertical spacing (between controls/insights), `24px`–`32px` major section separation. Content reading column constrained cleanly (`max-width: 960px` centered) so text lines remain comfortable (`60–75` characters per line).

### 3.2 Reusable Component Conventions (Streamlit-Compatible)
- **Inline Semantic Badges (`st.markdown(..., unsafe_allow_html=True)` restrained CSS):** Compact uppercase `4px`-radius rectangular labels with explicit border and high-contrast text:
  - Confidence tags: `CONFIDENCE: HIGH`, `CONFIDENCE: MEDIUM`, `CONFIDENCE: LOW`.
  - Outlook tags: `OUTLOOK: FAVOURABLE`, `OUTLOOK: COMPETITIVE`, `OUTLOOK: HARD TO FILL`.
  - Provenance tags: `SOURCE: EMPLOYER-DISCLOSED`, `SOURCE: ADZUNA PREDICTED`, `SOURCE: UNKNOWN METADATA`, `ORIGIN: LLM SYNTHESIS`.
- **Action Button Hierarchy:**
  - **Primary (`type="primary"`):** One clear forward action per screen (`Run Market Scout`, `Submit Clarifications & Continue`, `Approve Plan & Fetch Postings`).
  - **Secondary (`type="secondary"`):** Supportive/export actions (`Download Markdown`, `Download JSON`, `Edit Request`, `New Search`).
  - **Cancel / Destructive Exit (`type="secondary"` with warning confirmation or subtle link-style placement):** `Cancel Search (Spend 0 API Calls)` during `search_approval`.
- **Table & Missing-Data Rules:** Missing numeric values (`median_salary is None`, `oldest_posting_at is None`) render explicitly as `Unavailable` or `Insufficient data`—**never** as `0` or `$0`.

---

## 4. Navigation and Overall Application Structure

Instead of a multi-tab boilerplate dashboard, the app uses a **single focused progressive workspace** backed by a slim utility sidebar (`FR-24`):

```text
+-----------------------------------------------------------------------------------+
| SIDEBAR (260px collapsible)      | MAIN WORKSPACE (max-width ~960px centered)     |
|----------------------------------|------------------------------------------------|
| Talent Market Scout              | [Stage Stepper: Intake > Clarify > Plan >     |
| Decision-Support Research Agent  |  Fetch > Market Brief]                         |
|                                  |------------------------------------------------|
| [+ New Search / Reset]           |                                                |
|                                  |  ACTIVE STAGE CONTAINER                        |
| RUN CONTROLS                     |  - Stage 1: Hiring Request Intake              |
| [ ] Review search plan before    |  - Stage 2: HITL Clarification (if paused)     |
|     fetching (FR-25)             |  - Stage 3: HITL Plan Review (if enabled)      |
|                                  |  - Stage 4: Live Retrieval & Filtering Status  |
| SESSION STATUS                   |  - Stage 5: Completed / Degraded Market Brief  |
| Thread: a8f3c210                 |                                                |
| Status: awaiting_clarification   |                                                |
| Adzuna Requests: 0 this run      |                                                |
|                                  |                                                |
| SAVED PREFERENCES (FR-28 Stretch)|                                                |
| Shown only when Store enabled    |                                                |
|                                  |                                                |
| DATA ATTRIBUTION                 |                                                |
| Job postings via Adzuna Jobs API |                                                |
+----------------------------------+------------------------------------------------|
```

### Navigation Principles
- **Single-Column Reading Flow:** During intake, HITL review, or reading the final brief, only one primary stage demands attention at a time; prior stages collapse neatly into read-only context summaries (`st.expander`).
- **Completed Brief Sub-Navigation (`st.tabs`):** Once `run_status` reaches `"completed"` or `"degraded_completed"`, the brief cleanly splits into **three task-oriented tabs** rather than dumping 12 screens into one endless scroll:
  1. **`Market Brief` (Default):** Header (Outlook + Overall Confidence), `A. Summary`, `B. Demand & Volume`, `C. Compensation`, `D. Top Skills`, `E. Key Insights` (with expandable evidence), `F. Recommendations`.
  2. **`Evidence & Audit Trail`:** `H. Run Notes` (Q&A transcript, Search Expansions table, Filtering Funnel ledger, Assumptions, Data Limitations) + complete traceable Posting Evidence table (`posting_id`, `title`, `company`, `salary provenance`, outbound `redirect_url`).
  3. **`Export (JSON & Markdown)`:** Clean formatted Markdown preview (`FR-21`), strict Pydantic JSON inspector (`st.json` / `st.code`), and `Download .md` / `Download .json` buttons.

---

## 5. Screen-by-Screen & Component Specifications

### 5.1 Initial Workspace / Landing State
- **Purpose:** Orient the CSM immediately to what the tool produces—an evidence-backed Talent Market Brief grounded in real job postings, deterministic analytics, and traceable citations—without marketing hype or clutter.
- **Information Displayed:** Product title, one-sentence scope statement (*"Research active job-market demand, disclosed pay benchmarks, and skill frequencies backed by Adzuna postings and deterministic analytics."*), concise Hiring Request intake form immediately ready, and **two optional one-click starter presets** (`Data Analyst — Bangalore, INR` and `Engineer — Texas` to demonstrate clear vs. ambiguous HITL paths).
- **User Actions:** Type a request directly, click a starter preset to pre-populate inputs, or toggle `Review search plan before fetching (FR-25)` in the sidebar.
- **Empty/Initial State:** Brief canvas displays no empty chart placeholders before a search is run.

### 5.2 Hiring Request Intake (`FR-01`)
- **Purpose:** Capture `HiringRequest` (`DATA_CONTRACTS.md` §2A) cleanly using natural language, structured fields, or both.
- **Information Displayed:**
  - Primary quick-input option or structured pair:
    - `Role` *(Required, text input — e.g., `"Data Analyst"` or `"Engineer"`)*
    - `Location` *(Required, text input — e.g., `"Bangalore"` or `"Texas"`)*
  - Compact horizontal row / collapsible `"Optional hiring context"` block:
    - `Seniority` *(Optional select/text: `Not specified`, `Junior`, `Mid-level`, `Senior`, `Lead/Staff`, or custom)*
    - `Work mode` *(Optional select: `Not specified`, `Remote`, `Hybrid`, `On-site`)*
    - `Preferred Currency` *(Optional ISO code: `Auto (infer from market)` or `INR`, `USD`, `GBP`, `EUR`, etc.)*
    - `Additional requirements` *(Optional concise textarea — e.g., `"SQL + BI focus, fintech domain"`)*
  - Optional `Review search plan before fetching` checkbox (pre-populated if `Store` `FR-28` enabled; default aligned with `plan_approval_enabled`).
- **Interaction & Validation States:**
  - Streamlit UI/server-side form validation executes inside the Python form handler **before** any LangGraph invocation, Gemini call, or Adzuna request (`NFR-06` quota protection): blank `Role` or blank `Location` displays an inline field error with zero API spend.
  - Submit button disables while graph invocation executes (`run_status != "initialized"`) to prevent double-submission.

### 5.3 Clarification Questions & Conversational Follow-Up (`FR-02`, `FR-03`, `FR-04`)
- **Purpose:** Pause smoothly when `clarity_evaluator` detects critical ambiguity (e.g., `"Engineer, Texas"`), collect 1–3 targeted answers, and resume the exact checkpointed thread.
- **Information Displayed:**
  - Read-only compact summary strip of original inputs (`Original Request: Engineer in Texas`) so the CSM remembers what they submitted.
  - Plain-English **Why clarification helps** callout driven directly by `AgentState.clarity_rationale` (e.g., *"‘Engineer’ spans distinct technical disciplines and ‘Texas’ includes multiple major metro markets with differing pay levels."*).
  - Numbered list of **`1` to `3` targeted questions** from `AgentState.clarification_questions`, each paired with its own clean answer input box.
  - Optional secondary expander: `"Or edit my original request fields directly"` (or ability to answer naturally inside the inputs).
- **User Actions:** Answer 1–3 questions -> click **`Continue with Answers`** (calls `Command(resume=answers)` on the same `thread_id`), or click **`Cancel & Start Over`**.
- **Edge & Error Behavior:**
  - If the CSM submits blank/terse/vague answers (e.g., `"software"`, `"anywhere in TX"`, `"not sure"`), the UI accepts them cleanly without infinite re-asking loops (single-round proposed default per `APP_FLOW.md` §4) and displays resulting assumptions transparently in the brief's `Run Notes`.

### 5.4 Search Plan Review & Human Approval (`FR-25` — Recommended)
- **Purpose:** Give the CSM explicit control over query wording, country endpoint, recency, and target posting volume **before** any Adzuna API quota is spent (`PRD` §9.4).
- **Information Displayed:**
  - Banner notice: *"Review planned Adzuna search before fetching live postings (0 API calls spent so far)."*
  - Editable / inspectable `SearchPlan` fields (`DATA_CONTRACTS.md` §2B):
    - `Primary Query` (`primary_query`)
    - `Title Variants` (`title_variants`, editable comma/line list)
    - `Country Endpoint` (`country_code`, read-only verified mapping or constrained selector with warning on unsupported markets) and `Location Filter` (`location_filter`)
    - `Recency Window` (`max_days_old` days, optional) & `Target Posting Count` (`target_posting_count`, e.g., `50`)
    - Carried filters (`seniority_filter`, `work_mode_filter`)
  - Compact `"Why these parameters"` explanation derived from `HiringRequest` + clarifications.
- **User Actions:**
  1. **`Approve & Fetch Postings` (`type="primary"`):** Submits `Command(resume={"approved": True, "edited_plan": ...})`, logging any edits to `AgentState.plan_modifications`.
  2. **`Cancel Search` (`type="secondary"`):** Submits `Command(resume={"approved": False})`, setting `plan_approved = False` and `run_status = "cancelled"` with **0 Adzuna API calls**.

### 5.5 Retrieval Progress & Search Status
- **Purpose:** Keep the CSM informed while LangGraph fetches Adzuna pages, deduplicates, extracts skills, and runs Python analytics.
- **Layout & Information Displayed:** Single calm `st.status("Running Talent Market Scout...", expanded=True)` step tracker listing deterministic milestones mapped to `AgentState.current_stage`:
  1. Request clarity check (`clarity_evaluator`)
  2. Search plan preparation (`search_planner` / `search_approval`)
  3. Retrieving Adzuna job postings (`job_fetcher` — displays live `api_requests_made`, `pages_fetched`)
  4. Deduplicating & filtering relevant postings (`post_filter` — displays unique relevant count once complete)
  5. Extracting skills (`skill_extractor` — displays `Batch X of Y` whenever `batch_mode_required=True` for `>200` postings)
  6. Computing deterministic benchmarks & synthesizing brief (`analytics`, `brief_generator`)
- **Constraint:** No animated progress theater or fake percentage estimates when exact durations are unknown.

### 5.6 Search Expansion & Insufficient-Results Handling (`FR-11`, `FR-12`)
- **Purpose:** Make search broadening transparent rather than hidden behind unexplained delays or unexpected locations/titles.
- **Information Displayed:**
  - Whenever `retry_count > 0` or `analysis_mode != "normal"`, surface a restrained **Search Sufficiency & Expansion Banner** above Section `A` and full attempt rows in Section `H` (`SearchExpansion` table):
    - Exact reason broadening ran (e.g., *"Initial search returned `6` unique relevant postings (below the proposed sufficiency target of `10`)."* — referencing `SEARCH_SUFFICIENCY_RULES.md`).
    - Exact sequence executed (`Attempt 0` initial -> `Attempt 1` Retry 1 recency/qualifiers/safe synonyms -> `Attempt 2` Retry 2 parent-role/geography expansion if unlocked), explicitly showing which essential constraints remained locked.
    - Hard-cap notice (`Maximum 2 broadening retries reached`) if results remained sparse (`1–9`) or zero (`0`).

### 5.7 Talent Market Brief Workspace (`Sections A–H`)
- **Layout & Hierarchy:**
  - **Top Context Header:** `Role` + `Location` (`effective_role`, `effective_location`), UTC generation timestamp (`generated_at`), `analysis_mode` indicator (explicit badge when `"degraded_sparse"` or `"degraded_zero"`), and top-level `overall_confidence` badge.
  - **Section `A` — Executive Summary:** Clean 2–3 sentence prose block (`summary`), clearly subtitled as synthesized market overview grounded in Sections `B`–`D`.
  - Followed sequentially by **Section `G` (Hiring Outlook & Confidence Snapshot)** cleanly paired near the top for executive CSM triage, then **Section `B` (Demand & Volume)**, **Section `C` (Compensation)**, **Section `D` (Skill Demand)**, **Section `E` (Evidence-Backed Insights)**, and **Section `F` (Hiring Recommendations)**.
  - **Section `H` (Run Notes & Provenance)** + **Posting Evidence Table** in the `Evidence & Audit Trail` tab (with an inline summary strip + quick link at the bottom of `Market Brief` so nothing is hidden).

### 5.8 Hiring Outlook (`G`) & Confidence Presentation (`CONFIDENCE_THRESHOLDS.md`, `HIRING_OUTLOOK_RULES.md`)
- **Layout:** Split 2-column executive callout (`2:1` ratio on desktop, stacked on mobile):
  - **Left (Hiring Outlook):**
    - Verbatim classification badge: `FAVOURABLE`, `COMPETITIVE`, or `HARD TO FILL`.
    - Verbatim one-line `hiring_outlook_justification` (preserving LOW-confidence directional caveats whenever confidence is `LOW`, never claiming candidate scarcity from posting counts alone).
  - **Right (Evidence Confidence):**
    - `overall_confidence` tag (`HIGH`, `MEDIUM`, or `LOW`) derived deterministically per `docs/CONFIDENCE_THRESHOLDS.md`.
    - Concise numeric breakdown (`ConfidenceFactors`): Analysed unique postings (`evidence_quantity`), Disclosed salary share (`salary_disclosure_pct`), Truncated descriptions (`description_truncated_pct`), and expandable `consistency_note` + core-dimension aggregation explanation.
    - **Truncation Confidence Caps Rendered Explicitly:** Whenever `description_truncated_pct >= 90.0%`, skill confidence (and thus conservative overall brief confidence) is capped at `LOW`; for `70.0% <= description_truncated_pct < 90.0%`, skill confidence is capped at maximum `MEDIUM`; below `70.0%`, no truncation-based cap applies.
- **Explainability Safeguard:** If `analysis_mode != "normal"` or `overall_confidence == "LOW"`, display an unmissable top-of-brief warning strip explaining why conclusions are directional only.

### 5.9 Skill Demand Analysis (`D`)
- **Purpose:** Show CSMs which skills employers request most frequently and which raw variants were normalized (`FR-15`).
- **Information Displayed:**
  - Subtitle clarification: *"Frequency counted at most once per unique analysed posting (`FR-15`). High frequency indicates common employer demand—not proven candidate scarcity."*
  - **Ranked Skill Demand Visual & Table:** Clean horizontal bar chart + synchronized table (`skill_name`, `posting_count`, `posting_share_pct`, and `merged_variants` shown inline on hover/expand so `"PowerBI"` + `"power-bi"` -> `"Power BI"` is auditable).
  - **Truncation Warning Strip:** Whenever `description_truncated_pct >= 70.0%` (such as the `94%`–`100%` snippet truncation observed in baseline Adzuna probes), render an inline warning explaining that `70.0%`–`89.9%` truncation caps skill confidence at `MEDIUM` and `>= 90.0%` truncation caps it at `LOW` (while `< 70.0%` applies no truncation cap).
  - **Separated Soft Skills & Ambiguity Notes (`Decision D-03 Option A`):** Keep generic soft skills (`AgentState.normalized_soft_skill_counts` / `TalentMarketBrief.soft_skills`) strictly separate from the primary technical skill chart and table (`TalentMarketBrief.skills`). When `soft_skills` is non-empty, present it separately (e.g., in a secondary non-technical subsection or collapsible expander below technical skills) and never mix generic soft skills into primary technical rankings; continue surfacing quarantined ambiguous-acronym or normalization warnings in `Run Notes / Data Limitations`.
- **Empty / Degraded State:** In `degraded_zero`, omit chart and display `"0 relevant postings analysed — skill extraction skipped."`

### 5.10 Compensation Analysis (`C`)
- **Purpose:** Present normalized salary benchmarks without concealing missing, predicted, or excluded pay records (`FR-17`, `NORMALIZATION_RULES.md`).
- **Information Displayed:**
  - **Benchmark Band Display (only when verified disclosed salaries exist):**
    - Headline verified figures: `25th Percentile (P25)`, `Median (P50)`, `75th Percentile (P75)` in consistent `reporting_currency` and normalized `salary_period` (e.g., `INR / annual`), accompanied by a minimal horizontal range indicator (`P25 --- [Median] --- P75`).
  - **Compensation Provenance Breakdown (Mandatory on every brief with `> 0` postings):**
    - Clean segmented bar + exact count ledger showing total analysed postings partitioned cleanly into:
      1. `Employer-Disclosed` (`disclosed_salary_count`, `disclosure_pct`)
      2. `Adzuna Predicted` (`predicted_salary_count`, `predicted_share_pct`)
      3. `Unknown Classification` (`unknown_classification_salary_count`)
      4. `No Salary Listed` (`total_postings_analysed - salary_available_count`)
    - Separate callout count for `Unknown Pay Period Excluded` (`unknown_period_excluded_count`) and `Currency Mismatches Excluded` (surfaced inside `salary_basis_note`).
  - **Plain-English `salary_basis_note`:** Always rendered directly below the compensation numbers so predicted-heavy markets (such as `92%` predicted in Austin) or `0%` verified disclosure never masquerade as employer budgets.
- **Missing / Degraded State:** When `median_salary is None` (zero verified disclosed salaries with known period and compatible currency), replace benchmark figures cleanly with `"Insufficient verified employer-disclosed salary data"`—never display `0`, never fabricate ranges, and never silently substitute predicted salaries (`NORMALIZATION_RULES.md` §2.7).

### 5.11 Recommendations (`F`) & Supporting Insights/Evidence (`E`)
- **Section `F` (Recommendations):** Clean three-part actionable card-free layout (`border-left` accent strip):
  1. `Suggested Job Title` (`suggested_job_title`)
  2. `Recommended Salary Band` (`recommended_salary_band` — explicitly showing `"Insufficient disclosed salary data"` when missing)
  3. `Priority Skills to Emphasize` (`skills_to_emphasize` — crisp clean text list/inline tags, empty advisory in `degraded_zero`)
- **Section `E` (Market Insights & Traceable Evidence):**
  - Rendered as an ordered list of scannable blocks. Every insight displays:
    - Confidence badge (`HIGH` / `MEDIUM` / `LOW`) + `Supporting Postings: N of M analysed`
    - Clear **Finding** prose
    - Collapsible **`View N supporting posting reference(s)` (`st.expander`)** listing `posting_id`, `title`, `company`, and clickable outbound `redirect_url` (opened in a new tab).

### 5.12 Warnings, Limitations, & Data Provenance (`H`)
- **Filtering Funnel Visual Ledger (`DemandStats` + `RunNotes`):** Crisp 5-step horizontal metric/funnel strip showing:
  `Adzuna Total Count (Index Context)` -> `Raw Fetched` -> `- Duplicates Removed` -> `- Irrelevant Filtered` -> `= Analysed Unique Postings`
  with an explicit caption reminding CSMs never to treat raw Adzuna `api_total_count` (`count`) as analysed volume (`PRD` §9.3).
- **Full Audit Subsections in `Evidence & Audit Trail` Tab:**
  1. `Clarification Questions & User Answers` (verbatim/structured, or `"None — request sufficiently clear"`)
  2. `Search Queries & Broadening Expansions` (table of `SearchExpansion`: `attempt`, `query`, `location_filter`, `strategy`, `reason`, `results_returned`)
  3. `Normalization & Scope Assumptions` (currency inference notes, alias map version, vague-answer defaults, applied preferences)
  4. `Data Limitations & Warnings` (description truncation %, missing/predicted salaries, excluded currency/period counts, batch extraction warnings)
  5. `Data Source Attribution`: Explicit Adzuna Jobs API citation and posting `redirect_url` links.

### 5.13 Error and Degraded-Result States
All failure and degraded states preserve `NFR-01` / `NFR-04` / `NFR-09` (no unhandled Python tracebacks, strict credential redaction):
- **`degraded_sparse` (`1`–`9` postings after max 2 retries):** Full brief renders with amber/red top notice (*"Sparse market sample (`N` relevant postings after 2 broadening attempts). All insights are tagged LOW confidence and should be treated as directional only."*).
- **`degraded_zero` (`0` postings after max 2 retries):** Renders schema-valid no-data advisory brief: `0` postings analysed, empty skills/employers lists, `Insufficient data` compensation note, `LOW` confidence, and constructive next-step suggestions (e.g., try adjacent metro or check role spelling) without inventing any salary, employer, or skill metric.
- **`cancelled` (`plan_approved=False`):** Clean confirmation panel showing `0 Adzuna API calls made` and primary action `Modify Request / Start New Search`.
- **`failed` (`is_fatal_error=True`):** Calm redacted diagnostic alert identifying category cleanly:
  - Missing/invalid credentials -> *"Configuration error: required API credentials are missing or invalid. Check `.env` configuration and retry."* (never echoes keys or query secrets).
  - Unsupported country / unresolvable location -> Clear user-facing guidance before any HTTP call.
  - Transient API/LLM outage after bounded recovery -> Clear failure diagnostic with `thread_id` reference and retry button.

### 5.14 New Search / Reset Workflow
- Accessible persistently in the left sidebar (`+ New Search`) and as a secondary action at the top of terminal states (`completed`, `degraded_completed`, `cancelled`, `failed`).
- If `run_status` is mid-interrupt (`awaiting_clarification` or `awaiting_plan_approval`), requests simple inline confirmation before discarding the active `thread_id`.
- Resets run-scoped `st.session_state` fields (`thread_id` regenerated, `active_brief=None`, `pending_interrupt=None`, `run_status="initialized"`) while keeping optional `Store` user defaults (`FR-28` Stretch) untouched if enabled.

---

## 6. Main User Journey

```mermaid
flowchart TD
    Landing["5.1–5.2 Landing & Hiring Request Intake"] --> Validate{"Streamlit UI / Server-Side Validation\n(Role & Location non-empty?)"}
    Validate -- "Invalid" --> InlineErr["Inline Form Error (0 API calls)"] --> Landing
    Validate -- "Valid" --> InvokeGraph["Invoke LangGraph (new thread_id)\n[clarity_evaluator]"]

    InvokeGraph --> InterruptCheck{"Graph Paused at\ninterrupt()?"}
    InterruptCheck -- "FR-03 Clarification Needed" --> ClarifyScreen["5.3 Render 1–3 Questions + Rationale\n(run_status = awaiting_clarification)"]
    ClarifyScreen --> ResumeClarify["Submit Answers -> Command(resume=answers)"] --> InvokeGraph

    InterruptCheck -- "FR-25 Plan Review Enabled" --> PlanScreen["5.4 Render Editable SearchPlan\n(0 Adzuna calls spent)"]
    PlanScreen -- "Approve / Edit & Approve" --> ResumePlan["Command(resume={approved: True, plan})"] --> ProgressScreen
    PlanScreen -- "Cancel Search" --> CancelPlan["Command(resume={approved: False})\n(run_status = cancelled)"] --> CancelledView["5.13 Cancelled View (0 API calls)"]

    InterruptCheck -- "No Pause (Clear & Plan Auto)" --> ProgressScreen["5.5 Retrieval & Analysis Status Tracker\n[job_fetcher -> post_filter -> analytics -> brief]"]
    ResumePlan --> ProgressScreen

    ProgressScreen --> TermCheck{"Terminal Outcome"}
    TermCheck -- "is_fatal_error=True" --> FatalView["5.13 Redacted Error State"]
    TermCheck -- "normal / degraded_sparse / degraded_zero" --> BriefView["5.7–5.12 Market Brief Workspace\n(Brief | Evidence & Audit | Export)"]
    BriefView --> Reset["5.14 + New Search (Fresh thread_id)"] --> Landing
```

### Representative Walkthrough Paths
1. **Clear Request (`Data Analyst, Bangalore, Mid-level, INR`):** Passes intake -> skips `clarification` interrupt -> optional `search_approval` pause (`FR-25`) if enabled -> shows live Adzuna retrieval (`country="in"`) and dynamic deduplication/filtering funnel -> displays `Market Brief` with verified `INR` compensation (when disclosed pay exists) and JSON/Markdown downloads. Under `CONFIDENCE_THRESHOLDS.md`, confidence depends on observed quality: truncation `>= 90%` locks confidence at `LOW`, `70%–89.9%` caps at maximum `MEDIUM`, and `< 70%` applies no truncation cap. *(For context, a historical baseline probe returned `6` duplicates removed, `52%` salary coverage, and `94%` description truncation, which under current rules would cap that sample at `LOW` confidence—those figures are probe-baseline observations, not guaranteed live outcomes.)*
2. **Ambiguous Request (`Engineer, Texas`):** Passes intake -> pauses at `clarification` (`awaiting_clarification`) showing why `"Engineer"` and `"Texas"` need refinement + 1–3 questions -> CSM enters `"Software Engineer"` and `"Austin, TX"` -> resumes exact `thread_id` via `Command(resume=...)` -> generates search plan & brief, surfacing provenance warnings whenever observed results include heavy predicted pay or high description truncation *(for context, the historical Austin baseline probe observed `92%` predicted salary records and `100%` description truncation—again a probe observation rather than a fixed runtime guarantee)*.
3. **Zero / Niche Request (`Rust Developer, Indore`):** Fetches available postings -> if `0` or insufficient, `search_broadener` logs up to `2` broadening attempts in `Run Notes` -> if still `0` after max retries, completes cleanly in `degraded_zero` mode with `LOW` confidence banner, empty skill/compensation tables, zero fabricated metrics, and actionable retry advice.

---

## 7. Interaction and State Behavior

### 7.1 `st.session_state` to LangGraph Checkpoint Synchronization
Because Streamlit re-runs the Python script top-to-bottom on every click (`TECH_STACK.md` §5), the UI layer must treat **`AgentState` (inside `MemorySaver`) as the single source of truth** for workflow data and store only lightweight UI controller state in `st.session_state`:

| `st.session_state` Key | Type | Purpose |
| --- | --- | --- |
| `ui_thread_id` | `str` (UUID4) | Passed as `{"configurable": {"thread_id": ui_thread_id}}` on every `invoke` / `resume` (`PRD` §8.2). |
| `ui_run_status` | `str` | Mirrors `AgentState.run_status` (`initialized`, `awaiting_clarification`, `awaiting_plan_approval`, `running`, `completed`, `degraded_completed`, `cancelled`, `failed`). |
| `ui_interrupt_payload` | `dict \| None` | Holds active LangGraph `interrupt()` payload (`questions`, `rationale` OR proposed `SearchPlan`) while awaiting user input. |
| `ui_last_result` | `dict \| None` | Snapshot of terminal state outputs (`market_brief`, `brief_json`, `brief_markdown`, `demand_stats`, `compensation_stats`, `run_notes`, `errors`) rendered stably across Streamlit export button clicks. |
| `ui_plan_approval_enabled` | `bool` | Syncs optional `FR-25` pre-fetch review toggle into `request_intake` (`AgentState.plan_approval_enabled`). |

### 7.2 Rerun Safety & Export Persistence
- **Clicking `Download .md` or `Download .json`:** Streamlit triggers a full script rerun when download buttons are clicked. Storing `brief_markdown` and `brief_json` in `st.session_state["ui_last_result"]` guarantees exports work instantaneously **without** re-invoking LangGraph or hitting Adzuna/Gemini again (`NFR-06`).
- **`MemorySaver` RAM Lifetime Guard:** On Streamlit reload/server restart, if `ui_thread_id` points to a lost RAM checkpoint, the UI detects missing checkpoint state gracefully, informs the CSM (*"Your previous in-memory session expired after an app restart; start a fresh search below"*), and resets cleanly instead of raising a `KeyError` or blank screen.

---

## 8. Human Approval Interactions

| Gate | Requirement | Trigger Condition | What UI Renders | Allowed User Actions | Resulting State / Graph Effect |
| --- | --- | --- | --- | --- | --- |
| **Gate 1: Request Clarification** | `FR-03`, `FR-04` *(Mandatory)* | `clarity_evaluator` sets `is_request_clear=False`. | `clarity_rationale`, `1`–`3` numbered questions, original request strip, clean text inputs. | Answer questions (even concisely) & submit; OR Cancel / Reset. | Calls `Command(resume=answers)`; merges clarifications/assumptions into `AgentState`; logs Q&As in `Run Notes`. |
| **Gate 2: Search-Plan Approval** | `FR-25` *(Recommended)* | `plan_approval_enabled=True` after `search_planner`. | Full editable `SearchPlan` (`primary_query`, `title_variants`, `country_code`, `location_filter`, `max_days_old`, `target_posting_count`) + zero-API-spend notice. | **Approve** (`approved=True`), **Edit & Approve** (modified plan), or **Cancel Search** (`approved=False`). | Approve -> calls `job_fetcher`; edits logged in `plan_modifications`; Cancel -> sets `plan_approved=False`, `run_status="cancelled"`, exits to `END` with **0 Adzuna calls**. |

**Strict Anti-Autonomy Rule:** Neither gate may be bypassed automatically after a timer or hidden inside an unlabelled modal; execution remains suspended at `interrupt()` until explicit CSM submission.

---

## 9. Data Visualization and Evidence Presentation Rules

1. **Skill Demand Chart (Section `D`):**
   - **Chart Type:** Sorted horizontal bar chart (`Altair` or native Streamlit horizontal chart) paired with tabular counts (`posting_count`, `posting_share_pct`).
   - **Rule:** Maximum top `10`–`15` technical skills visible initially (with `"Show all extracted skills"` expander if more exist) so visual density stays restrained. X-axis strictly represents **unique postings (`0` to `analysed_postings_count`)**—never total raw mention count.
2. **Compensation Provenance & Benchmark Visuals (Section `C`):**
   - **Salary Coverage Breakdown:** Compact horizontal stacked bar (`Disclosed` vs. `Predicted` vs. `Unknown Classification` vs. `No Salary Listed`) with exact integer labels so high predicted shares (e.g., `92%`) are impossible to overlook.
   - **Salary Band Visual:** Clean 1D min-to-max / P25–Median–P75 range marker rendered **strictly when verified disclosed salaries exist (`disclosed_salary_count >= 1` with known period and currency)**; completely hidden (replaced by insufficient-data notice) when `median_salary is None`.
3. **Evidence Traceability Rules (Section `E` & Funnel):**
   - Every insight must display `Supporting Postings: K / N` and at least one verifiable posting link/reference when `supporting_postings_count > 0`.
   - Filtering funnel explicitly separates `Adzuna Index Total (api_total_count)` from `Analysed Postings (filtered_postings)` visually (caption + distinct muted styling on `api_total_count`) so raw uncleaned counts are never mistaken for analysed data.

---

## 10. Empty, Loading, Warning, and Error States

| State Type | Trigger | Visual Treatment & Exact User Messaging Direction |
| --- | --- | --- |
| **Empty (Initial)** | `run_status == "initialized"` | Clean intake screen + optional starter examples; no empty metric cards or placeholder charts. |
| **Loading (Active Run)** | `run_status == "running"` | `st.status` progressive stage checklist displaying `current_stage`, `api_requests_made`, `pages_fetched`, and `skill_batches_completed/total`. |
| **Warning (Degraded Sparse)** | `analysis_mode == "degraded_sparse"` (`1`–`9` postings) | Info/warning top banner (`#FEF3C7`): discloses exact sample size, max-2 retries, `LOW` confidence lock, and directional interpretation rule. |
| **Warning (Zero Results)** | `analysis_mode == "degraded_zero"` (`0` postings) | Clear advisory panel (`#FEF3C7`/`#DBEAFE` neutral-amber): reports `0` relevant postings after retries, explains broadening tried, displays `LOW` confidence advisory brief with zero fabricated stats. |
| **Warning (Data Caveats)** | Truncation `>= 70%`, predicted share `> 25%`, `0%` disclosed pay, vague clarification answers | Inline contextual caption next to affected section (e.g., Skills or Compensation) + consolidated list in Section `H` (`Data limitations`). |
| **Cancelled (User)** | `run_status == "cancelled"` (`plan_approved=False`) | Neutral confirmation (`#DBEAFE`): confirms search stopped before Adzuna retrieval (`0` API calls used) and provides `New Search / Revise Inputs`. |
| **Error (Fatal / Redacted)** | `run_status == "failed"` / `is_fatal_error=True` | Restrained alert (`#FEE2E2`): shows redacted diagnostic summary (`errors`), actionable next step (check `.env`, change unsupported country, retry later), `thread_id`, and zero secret leakage or stack-trace dumps. |

---

## 11. Accessibility and Responsive Behavior

- **Color Contrast & Non-Color Encoding:** All text meets WCAG 2.1 AA (`>= 4.5:1` body, `>= 3:1` large UI boundaries). Confidence (`HIGH`/`MEDIUM`/`LOW`) and Outlook (`FAVOURABLE`/`COMPETITIVE`/`HARD TO FILL`) always render **explicit uppercase text words** alongside tinted backgrounds—never color dots alone.
- **Keyboard & Focus Visibility:** Preserve clear high-contrast `:focus-visible` outlines (`2px solid #1D4ED8`) across Streamlit inputs, checkboxes, expanders, tabs, and buttons; never disable outlines.
- **Semantic Structure:** Strict heading order (`H1` brief title -> `H2` Sections `A`–`H` -> `H3` subsections) for screen-reader navigation.
- **Responsive Layout (`Desktop >= 1024px` vs. `Tablet/Mobile < 768px`):**
  - Sidebar auto-collapses below Streamlit's narrow-viewport threshold (`~768px`).
  - `st.columns` metrics and Outlook/Confidence splits limit to `2`–`3` columns max so they stack gracefully vertically on narrow screens without clipped labels or horizontal scrolling.
  - Wide audit tables (`SearchExpansion` and `PostingEvidence`) use `use_container_width=True` with concise column labels (`ID`, `Title`, `Company`, `Salary`, `Link`) so mobile horizontal scroll stays clean when needed.

---

## 12. Streamlit (`1.68.0`) Implementation Considerations

1. **Strict Presentation-Only UI Boundary (`src/talent_scout/ui/`):**
   - Streamlit code must invoke a compiled LangGraph runner service (`run_or_resume_scout(...)`) and render returned `AgentState` / `TalentMarketBrief` data. UI files must **never** call Adzuna (`requests`), call Gemini (`ChatGoogleGenerativeAI`), parse `.env` keys directly, or re-implement salary/skill calculations (`NFR-02`, `NFR-07`).
2. **Script Rerun Discipline:**
   - Wrap multi-field intake (`5.2`), clarification answers (`5.3`), and `SearchPlan` edits (`5.4`) inside **`st.form(...)`** blocks so typing into individual inputs does not trigger expensive full-script reruns or accidental graph invocations on every keystroke.
3. **Interactive Status & Streaming:**
   - Use **`st.status(..., expanded=True)`** driven by `graph.stream(..., stream_mode="updates")` (when supported in runner) to update stage labels cleanly without custom React components or polling timers.
4. **Native Widget Coverage (Zero Unsupported Dependencies):**
   - Fully implementable with pinned `requirements.txt` packages: `streamlit==1.68.0`, `altair==6.4.0` (optional clean 2D bar chart in Section `D`, or native `st.bar_chart`), and standard CSS via minimal `st.markdown` styling—requiring **zero** new npm/React build pipelines or external UI libraries.
5. **Quota-Safe Dev / Demo Testing:**
   - For manual UI walkthroughs and automated tests, keep offline fixture/mock runner injection cleanly supported in the runner boundary so UI verification does not consume the `~22` remaining Adzuna development calls (`PRD` §9.4).

---

## 13. Mapping to Relevant PRD Requirements

| UI Section / Feature | PRD / NFR Requirement(s) | Priority Classification |
| --- | --- | --- |
| **Streamlit interactive web app wrapper (`4`, `12`)** | `FR-24` | **Recommended (`P1`)** *(see Section 14 note on PRD §15.1)* |
| **Hiring Request Intake (`5.2`)** | `FR-01` (`Role`, `Location`, optional qualifiers) | **Mandatory (`P0`)** |
| **Clarification Q&A Prompt & Resume (`5.3`, `8`)** | `FR-02`, `FR-03`, `FR-04` (`interrupt()` / `Command(resume=...)`, 1–3 questions) | **Mandatory (`P0`)** |
| **Pre-Fetch Search-Plan Review & Cancel (`5.4`, `8`)** | `FR-25`, `NFR-06` | **Recommended (`P1`)** |
| **Progress Status & >200 Batch Counter (`5.5`)** | `FR-05`, `FR-06`–`FR-08`, `FR-13`, `NFR-05` (`FR-26` Stretch indicator if parallel) | **Mandatory (`P0`)** / **Stretch (`P2`)** |
| **Search Broadening & Funnel Transparency (`5.6`, `5.12`)** | `FR-09`, `FR-10`, `FR-11`, `FR-12` (max 2 retries), `FR-22` | **Mandatory (`P0`)** |
| **Market Brief Sections `A`–`H` (`5.7`–`5.12`)** | `FR-14`–`FR-20`, `NFR-02`, `NFR-03`, `NFR-08` | **Mandatory (`P0`)** |
| **JSON & Markdown Preview + Download (`4`, `5.7`)** | `FR-21` | **Mandatory (`P0`)** |
| **Degraded Sparse/Zero & Error States (`5.10`, `5.13`)** | `FR-23`, `FR-27` *(Recommended)*, `NFR-01`, `NFR-04`, `NFR-09` | **Mandatory (`P0`)** / **Recommended (`P1`)** |
| **Saved Preferences Drawer (`4` Sidebar, `5.14`)** | `FR-28`, `UC-07` | **Stretch (`P2`)** |

---

## 14. Open Design Decisions, Dependencies, and Specification Notes

The UI design cannot silently finalize rules that remain open in upstream specs. Implementation of `src/talent_scout/ui/` depends on resolving or wiring the following items cleanly:

1. **`FR-25` Search-Plan Approval Default Toggle State:** `STATE_SCHEMA.md` §2.3 initializes `plan_approval_enabled` to `False` (auto-proceed), whereas `PRD.md` §9.4 highlights pre-fetch review as an effective quota safeguard (`~22` remaining Adzuna calls). **UI dependency:** Confirm whether the Streamlit sidebar checkbox defaults to `False` (matching `STATE_SCHEMA` baseline) or `True` in interactive UI mode.
2. **Posting Sufficiency Threshold Display (`SEARCH_SUFFICIENCY_RULES.md`):** The UI expansion banner (`5.6`) displays the exact sufficiency target (`SUFFICIENCY_MIN_POSTINGS`, proposed baseline `10`) dynamically from config rather than hardcoding a UI literal.
3. **Clarification Re-Asking Cap (`APP_FLOW.md` §4 / `ARCHITECTURE.md` §8.2):** UI Stage `5.3` supports either single-round (`Proposed`) or multi-round `awaiting_clarification` checkpoints identically because it reacts to LangGraph `interrupt()` state transitions; exact round cap depends on Task 27 graph policy.
4. **Predicted Salary Display in Section `C` (`NORMALIZATION_RULES.md` §2.7 & §8):** Baseline analytics strictly exclude predicted salaries from `median_salary`, `p25_salary`, and `p75_salary` (`predicted_share_pct` and counts still display). If stakeholders later authorize a secondary predicted-only directional metric, Section `5.10` must display it strictly beneath an explicit `ADZUNA PREDICTED ESTIMATE` label, never alongside verified employer-disclosed medians.
5. **Separated `soft_skills` Bucket Presentation (`Decision D-03 Option A — Resolved`, `NORMALIZATION_RULES.md` §3.6 & `5.9`):** `AgentState.normalized_soft_skill_counts` (`STATE_SCHEMA.md`) and optional `TalentMarketBrief.soft_skills` (`DATA_CONTRACTS.md`, default `[]`) are now approved in the specifications. Section `5.9` renders primary normalized technical skills (`TalentMarketBrief.skills`) in the main ranked chart and table, presents `TalentMarketBrief.soft_skills` separately in a non-technical expander or subsection when populated (never mixed into technical rankings), and continues surfacing normalization warnings in Section `H`. Implementation remains tracked under pending Task 27 (`AgentState`) and downstream UI phases.
6. **Daily/Weekly Period Display in Section `C` (`Decision D-01 — RESOLVED: User approved`):** `PostingRecord.salary_period` supports all six canonical periods (`"hourly"`, `"daily"`, `"weekly"`, `"monthly"`, `"annual"`, `"unknown"`; `"annual"` canonical, not `"yearly"`), while normalized comparison reporting in `CompensationStats` continues displaying consistent `"annual"`, `"monthly"`, or `"hourly"` labels cleanly.
7. **LangGraph `Store` Preferences Drawer (`FR-28`, Stretch):** The sidebar `Saved Preferences` section remains hidden/omitted until `FR-28` (`Store` backend and namespace schema per `PRD` §16.7) is implemented, ensuring no dead or non-functional stretch controls appear in `P0`/`P1` releases.
8. **Pre-Existing PRD Classification Note (Preserved Unmodified):** `PRD.md` §6 (`FR-24`) and `REQUIREMENTS_TRACEABILITY.md` classify the Streamlit interface as **Recommended (`P1`)**, whereas `PRD.md` §15.1 (Deliverable 7) lists Streamlit under assessment deliverables. This design keeps the Streamlit UI modular, self-contained, and assessment-ready while respecting the `Recommended` functional priority classification.
