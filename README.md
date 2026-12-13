# Talent Market Scout Agent

[![Live Demo](https://img.shields.io/badge/Live_Demo-marketscout.vaibhv19.dev-1D4ED8)](https://marketscout.vaibhv19.dev)
[![Hosting](https://img.shields.io/badge/Hosting-Render_Free_(Singapore)-46E3B7)](https://talent-market-scout-eijn.onrender.com)
[![DNS & TLS](https://img.shields.io/badge/DNS_%26_HTTPS-Cloudflare-F38020)](https://marketscout.vaibhv19.dev)
[![Live APIs](https://img.shields.io/badge/Hosted_Live_APIs-Disabled_by_Default_(LIVE__API__ENABLED%3Dfalse)-6B7280)](docs/DEPLOYMENT.md)

A human-in-the-loop (HITL), evidence-backed talent market research assistant built with **LangGraph**, **LangChain**, **Google Gemini**, **Pydantic v2**, **Adzuna Jobs API**, and **Streamlit** for Joveo Customer Success Managers (CSMs).

- **Live Demo (Official Custom Domain):** [https://marketscout.vaibhv19.dev](https://marketscout.vaibhv19.dev) *(Cloudflare DNS + verified HTTPS)*
- **Render Fallback URL:** [https://talent-market-scout-eijn.onrender.com](https://talent-market-scout-eijn.onrender.com) *(Render Free, Singapore)*

> **Authoritative Deployment & Project Status (`main` @ `bd8dddb`):** The public Streamlit workspace is live on **Render Free** (`Singapore`) behind **Cloudflare DNS/HTTPS** ([`https://marketscout.vaibhv19.dev`](https://marketscout.vaibhv19.dev)), alongside completed core HITL workflows, deterministic analytics, LangGraph `Store` preference persistence, the `522`-test offline suite, Phase 11 sample briefs (**Tasks 74–75** under `samples/`), fresh-clone verification (**Task 82**), and **Task 71** public UI verification. Because the service runs on Render Free, idle instances spin down after `~15` minutes of inactivity (`30–60s` cold starts on wake). Live external API execution on the hosted deployment is currently disabled by default (`LIVE_API_ENABLED=false`) to conserve Adzuna quota, and controlled live execution requires enabling it temporarily in Render plus entering the shared sidebar **Access Passcode** (`APP_ACCESS_CODE`).

---

## Table of Contents

- [1. Overview & Problem Statement](#1-overview--problem-statement)
- [2. Key Capabilities](#2-key-capabilities)
- [3. Architecture & Execution Flow](#3-architecture--execution-flow)
- [4. Technology Stack](#4-technology-stack)
- [5. Repository Structure](#5-repository-structure)
- [6. Prerequisites](#6-prerequisites)
- [7. Installation & Environment Setup](#7-installation--environment-setup)
- [8. `.env.example` Configuration](#8-envexample-configuration)
- [9. How to Run the Application](#9-how-to-run-the-application)
- [10. CLI Usage](#10-cli-usage)
- [11. Streamlit UI Usage](#11-streamlit-ui-usage)
- [12. Human-in-the-Loop Workflows](#12-human-in-the-loop-workflows)
- [13. Adzuna & Gemini Integration](#13-adzuna--gemini-integration)
- [14. Search Planning & Bounded Broadening](#14-search-planning--bounded-broadening)
- [15. Skill Extraction & Market Analytics](#15-skill-extraction--market-analytics)
- [16. Structured Talent Market Brief Output](#16-structured-talent-market-brief-output)
- [17. Evidence, Confidence Levels & Run Notes](#17-evidence-confidence-levels--run-notes)
- [18. JSON & Markdown Exports](#18-json--markdown-exports)
- [19. LangGraph Store Preference Persistence](#19-langgraph-store-preference-persistence)
- [20. Testing & Verification Commands](#20-testing--verification-commands)
- [21. Security & API Quota Safeguards](#21-security--api-quota-safeguards)
- [22. Technical & Data Limitations](#22-technical--data-limitations)

---

## 1. Overview & Problem Statement

Before launching or optimizing programmatic job advertising campaigns, Joveo CSMs frequently need to advise clients on labour-market conditions for a target requisition (for example, *"Data Analyst in Bangalore"* or *"Engineer in Texas"*). Doing this manually across job boards creates recurring bottlenecks:

- **Time-consuming manual collection:** Querying job boards, scanning descriptions, and assembling spreadsheets takes hours per requisition.
- **Noisy, fragmented listings:** Duplicate postings, off-target titles, inconsistent skill naming (e.g., `PowerBI` vs. `Power BI`), and varied location granularity obscure real demand.
- **Compensation ambiguity:** Job postings mix employer-disclosed pay, API-predicted salary estimates, missing figures, multiple pay periods (hourly vs. annual), and differing currencies.
- **Weak auditability:** Ad-hoc notes make it difficult to cite exact posting counts, source links, or confidence caveats during client conversations.

**Talent Market Scout Agent** automates retrieval, normalization, deterministic statistical analysis, and brief synthesis inside an explicit LangGraph workflow while keeping the CSM in control of ambiguity resolution and pre-retrieval search approval.

> **Decision-Support Boundary:** This system is strictly a labour-market research and campaign decision-support assistant. It does not source, score, rank, contact, or reject individual candidates, nor does it make autonomous hiring or budget decisions.

---

## 2. Key Capabilities

- **Explicit LangGraph `StateGraph` Orchestration:** Typed 65-field `AgentState` ([`state.py`](src/talent_scout/schemas/state.py)) with replay-safe reducers and `MemorySaver` checkpointing keyed by `thread_id` ([`graph.py`](src/talent_scout/graph.py)).
- **Two Human-in-the-Loop (HITL) Gates:**
  - **Clarification Interrupt (`clarification`):** Pauses via `interrupt()` with 1–3 targeted questions when a role or location is ambiguous, resumes via `Command(resume=...)`, and logs non-fabricating fallbacks for vague or no-preference answers.
  - **Optional Search Plan Approval (`search_approval`):** Pauses before any Adzuna HTTP call so the user can inspect, edit, approve, or cancel the generated `SearchPlan`.
- **Quota-Safe Adzuna Retrieval:** LangChain `@tool` (`search_adzuna_jobs`) bound via `.bind_tools(...)`, pre-validated offline across 19 supported Adzuna country endpoints, and capped at 1 page (`<= 50` results) per attempt.
- **Deterministic Filtering & Bounded Broadening:** Removes duplicates and off-target postings, checks sufficiency (`>= 10` unique relevant postings), and performs at most `2` deterministic broadening retries before falling back cleanly to `degraded_sparse` (`1–9`) or `degraded_zero` (`0`).
- **Structured LLM Extraction & Pure-Python Analytics:** Uses Gemini structured output (`with_structured_output(..., include_raw=True)`) with deterministic `>200`-posting chunking (`batch_size=50`), disjoint technical vs. soft skill normalization, and pure-Python compensation/demand math.
- **Evidence-Grounded Market Briefs (Sections A–H):** Produces synchronized JSON and Markdown briefs (`TalentMarketBrief`) with deterministic `HIGH`/`MEDIUM`/`LOW` confidence, `FAVOURABLE`/`COMPETITIVE`/`HARD TO FILL` hiring outlook, verified `redirect_url` evidence, and transparent `RunNotes`.
- **Cross-Thread Preference Persistence:** Optional LangGraph `InMemoryStore` integration remembers explicitly supplied ISO-4217 reporting currency preferences per `user_id` across sessions.
- **Interactive Streamlit Workspace:** Single-thread HITL intake, stage stepper, Altair charts, evidence audit table, and one-click `.json` / `.md` downloads ([`app.py`](app.py), [`src/talent_scout/ui/app.py`](src/talent_scout/ui/app.py)).

---

## 3. Architecture & Execution Flow

The workflow is compiled in [`src/talent_scout/graph.py`](src/talent_scout/graph.py) using `build_graph()` and `compile_graph()`.

```text
START
  │
  ▼ (optional when Store is attached)
[preference_loader] ──► [request_intake]
                             │ (fatal intake error -> END)
                             ▼
                     [clarity_evaluator]
                        │           │
         (ambiguous)    │           │ (clear)
                        ▼           │
                 [clarification]    │
                  (interrupt/resume)│
                        └─────┬─────┘
                              ▼
                      [search_planner]
                         │          │
   (plan_approval_enabled│=True)    │ (plan_approval_enabled=False)
                         ▼          │
                 [search_approval]  │
                  (interrupt/resume)│
                         │ (cancelled -> END)
                         └────┬─────┘
                              ▼
                        [job_fetcher] ◄────────────────────┐
                              │                            │
                              ▼                            │
                        [post_filter]                      │
                  ┌───────────┼───────────┐                │
     (sufficient) │  (<10 &   │           │ (<10 after     │
                  │ retries<2)│           │  max retries)  │
                  ▼           ▼           ▼                │
          [skill_extractor] [search_broadener]             │
                  ▲           │  └─────────────────────────┘
                  │           │ (early stop with >=1 posting)
                  │           ├──► [skill_extractor]
                  │           │ (early stop with 0 postings)
                  │           ▼
                  │    [brief_generator] ◄── (0 postings from post_filter)
                  ▼           ▲
             [analytics] ─────┘
                  │
                  ▼
          [report_renderer]
                  │
                  ▼ (optional when Store is attached)
          [preference_saver] ──► END
```

### Key Architectural Boundaries

- **Checkpointing:** `compile_graph()` uses LangGraph's `MemorySaver` configured with `JsonPlusSerializer(allowed_msgpack_modules=ALLOWED_CHECKPOINT_MSGPACK_MODULES)` so all checkpointed Pydantic v2 contracts serialize cleanly without arbitrary pickle deserialization.
- **Deterministic Math vs. LLM Reasoning:** All counts, deduplication, percentiles, confidence tags, hiring outlook labels, and evidence verification execute in pure Python (`src/talent_scout/services/`). Gemini is scoped strictly to tool-argument invocation (`job_fetcher`), structured skill extraction (`skill_extractor`), optional search planning, and 2–3 sentence summary drafting (`summary.py`, with a deterministic fallback if unavailable or invalid).

---

## 4. Technology Stack

Verified against [`requirements.txt`](requirements.txt) and `.venv` (`Python 3.14.2`):

| Component | Package / Version | Role in Repository |
| --- | --- | --- |
| **Language** | Python `3.14.2` *(locally verified; `>= 3.12` via `requirements.txt`)* | Core runtime for graph nodes, analytics, UI, and tests |
| **Workflow Orchestration** | `langgraph==1.3.3`, `langgraph-checkpoint==4.3.2`, `langgraph-prebuilt==1.1.3` | `StateGraph`, conditional edges, `interrupt()` / `Command(resume=...)`, `MemorySaver`, `InMemoryStore` |
| **LLM & Tool Integration** | `langchain==1.6.0`, `langchain-core==1.9.4`, `langchain-google-genai==4.6.0`, `google-genai==3.9.0` | `@tool` binding, `ChatGoogleGenerativeAI`, `.with_structured_output(..., include_raw=True)` |
| **Default LLM Model** | `gemini-3.5-flash-lite` (configurable via `GEMINI_MODEL`) | Tool calling, structured skill extraction, summary generation |
| **Live Jobs Data Source** | Adzuna Jobs API via `requests==2.34.2` | Live job posting search across 19 supported country endpoints |
| **Schema Validation** | `pydantic==2.14.4`, `pydantic_core==2.50.5` | Strict runtime validation for intake, `SearchPlan`, extractions, and `TalentMarketBrief` |
| **Web Frontend** | `streamlit==1.68.0`, `altair==6.4.0`, `pandas==3.1.2` | Interactive CSM workspace, charts, audit tables, and downloads |
| **Configuration & Security** | `python-dotenv==1.2.4` | `.env` loading with `SecretStr` settings and centralized secret redaction |
| **Testing** | `pytest==9.2.0`, `pytest-mock==3.17.0` | Offline unit, integration, HITL, and Streamlit `AppTest` verification |

> **Note on Dependencies:** `requirements.txt` also pins `numpy==2.5.5`, `tenacity==9.1.4`, `Jinja2==3.1.6`, and other transitive ecosystem packages, but compensation percentiles intentionally use pure-Python R-7 linear interpolation (`src/talent_scout/services/compensation.py`) and Markdown rendering uses deterministic Python string formatting (`src/talent_scout/services/renderer.py`).

---

## 5. Repository Structure

```text
Talent Market Scout Agent/
├── app.py                              # Root Streamlit entrypoint (`streamlit run app.py`)
├── pytest.ini                          # Pytest configuration (`pythonpath = src`, `testpaths = tests`)
├── render.yaml                         # Render Free (Singapore) Blueprint configuration
├── requirements.txt                    # Pinned Python dependencies (79 packages, UTF-8)
├── .env.example                        # Non-secret environment variable template
├── .gitignore                          # Excludes .env, .venv, .cache/, __pycache__/, *.py[cod]
├── .python-version                     # Render/Python runtime version pin (`3.14`)
├── .streamlit/
│   └── config.toml                     # Headless server & light theme configuration for Streamlit UI
├── data/
│   └── reference/
│       ├── list-one.xml                # Official SIX ISO-4217 List One XML snapshot
│       └── list-one.metadata.json      # Snapshot metadata & SHA-256 verification
├── docs/                               # Architecture, PRD, contracts, rules, deployment & roadmap specs
│   ├── APP_FLOW.md
│   ├── ARCHITECTURE.md
│   ├── CONFIDENCE_THRESHOLDS.md
│   ├── DATA_CONTRACTS.md
│   ├── DEPLOYMENT.md
│   ├── HIRING_OUTLOOK_RULES.md
│   ├── IMPLEMENTATION_ROADMAP.md
│   ├── NORMALIZATION_RULES.md
│   ├── PRD.md
│   ├── REQUIREMENTS_TRACEABILITY.md
│   ├── SEARCH_SUFFICIENCY_RULES.md
│   ├── STATE_SCHEMA.md
│   ├── TECH_STACK.md
│   └── UI_DESIGN.md
├── samples/                            # Saved Phase 11 live sample Market Briefs (Tasks 74–75)
│   ├── data_analyst_bangalore.json     # Task 74 clear-request sample (JSON)
│   ├── data_analyst_bangalore.md       # Task 74 clear-request sample (Markdown)
│   ├── engineer_texas_hitl.json        # Task 75 HITL sample (clarified to Software Engineer, Austin, TX; JSON)
│   └── engineer_texas_hitl.md          # Task 75 HITL sample (Markdown)
├── scripts/
│   ├── probe_adzuna.py                 # Controlled Adzuna API probe (dry-run by default)
│   └── probe_gemini.py                 # Controlled Gemini API probe (dry-run by default)
├── src/
│   └── talent_scout/
│       ├── graph.py                    # StateGraph topology, routing, MemorySaver & resume helpers
│       ├── config/
│       │   ├── currencies.py           # Offline ISO-4217 currency allowlist & country defaults
│       │   └── settings.py             # Pydantic Settings loader with SecretStr & redaction
│       ├── nodes/                      # LangGraph nodes (intake, clarity, HITL, fetch, filter, analytics, brief, store hooks)
│       ├── prompts/                    # Gemini structured prompts (skill extraction & brief summary)
│       ├── schemas/                    # Pydantic v2 contracts & AgentState TypedDict/reducers
│       ├── services/                   # Deterministic domain services, LLM repair, runner, renderer, Store
│       ├── tools/                      # AdzunaClient HTTP client/normalizer & search_adzuna_jobs @tool
│       ├── ui/                         # Streamlit controller, components, and CSS/HTML styles
│       └── utils/                      # Shared record helpers & regex/secret redaction utilities
└── tests/
    ├── fixtures/                       # Offline Adzuna & Gemini JSON fixtures
    ├── integration/                    # Graph routing, HITL interrupt/resume, Store & E2E mocked tests
    ├── ui/                             # Streamlit AppTest offline UI tests
    └── unit/                           # Unit tests for config, schemas, analytics, tools, repair, etc.
```

*(Note: `samples/engineer_texas_hitl.{json,md}` preserves the Phase 11 HITL run where `"Engineer"` in `"Texas"` was clarified via HITL `interrupt()` / `Command(resume=...)` to `"Software Engineer"` in `"Austin, TX"`, with `"Senior"` captured as user context—not enforced as a retrieval filter.)*

---

## 6. Prerequisites

- **Python:** [`.python-version`](.python-version) pins `3.14` (matching Render deployment; no `pyproject.toml` or `setup.py` is used), and the pinned dependency set in [`requirements.txt`](requirements.txt) requires **Python `>= 3.12`** (established by `numpy==2.5.5` requiring `>=3.12`, while `langgraph==1.3.3`, `langchain==1.6.0`, `langchain-google-genai==4.6.0`, `google-genai==3.9.0`, and `streamlit==1.68.0` require `>=3.11`). Locally verified on **Python `3.14.2`**.
- **OS / Shell:** Tested on Windows with Windows PowerShell 5.1 (commands below use PowerShell syntax).
- **API Credentials (only required for live runs, not for offline tests):**
  - **Adzuna Jobs API:** `ADZUNA_APP_ID` and `ADZUNA_APP_KEY` from [developer.adzuna.com](https://developer.adzuna.com/).
  - **Google Gemini API:** `GEMINI_API_KEY` with access to `gemini-3.5-flash-lite` (or your configured `GEMINI_MODEL`).

---

## 7. Installation & Environment Setup

Run the following commands from the repository root in **Windows PowerShell**:

```powershell
# 1. Create a virtual environment
python -m venv .venv

# 2. Activate the virtual environment
.\.venv\Scripts\Activate.ps1

# 3. Install pinned dependencies
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 4. Create your local .env file from .env.example (never commit .env)
Copy-Item .env.example .env
```

Edit `.env` and replace the placeholder credential values with your own keys before running live workflows in Streamlit.

---

## 8. `.env.example` Configuration

The template in [`.env.example`](.env.example) defines all environment variables loaded by [`load_settings()`](src/talent_scout/config/settings.py):

```dotenv
# Adzuna Jobs API
ADZUNA_APP_ID=your_app_id
ADZUNA_APP_KEY=your_app_key
ADZUNA_ENABLE_RETRIES=false
# ADZUNA_MAX_RETRIES=0

# Google Gemini
GEMINI_API_KEY=your_gemini_api_key
GEMINI_MODEL=gemini-3.5-flash-lite

# Application & Logging
APP_ENV=development
LOG_LEVEL=INFO

# Public Deployment Safeguards (optional locally; hosted render.yaml sets LIVE_API_ENABLED=false)
LIVE_API_ENABLED=true
# APP_ACCESS_CODE=your_demo_passcode
# ALLOW_UNAUTHENTICATED_PUBLIC_RUNS=false
# MAX_LIVE_RUNS_PER_SESSION=2
# MAX_LIVE_RUNS_TOTAL=5
```

| Variable | Required | Default | Notes |
| --- | --- | --- | --- |
| `ADZUNA_APP_ID` | Yes (live runs) | — | Stored as `SecretStr`; masked in logs/errors |
| `ADZUNA_APP_KEY` | Yes (live runs) | — | Stored as `SecretStr`; masked in logs/errors |
| `ADZUNA_ENABLE_RETRIES` | No | `false` | Explicit opt-in for automatic Adzuna HTTP retries across all environments (including `production`) |
| `ADZUNA_MAX_RETRIES` | No | `None` | Maximum retry attempts (`0–5`) honored only when `ADZUNA_ENABLE_RETRIES=true` |
| `GEMINI_API_KEY` | Yes (live runs) | — | Stored as `SecretStr`; masked in logs/errors and by `SecretRedactingFilter` |
| `GEMINI_MODEL` | No | `gemini-3.5-flash-lite` | Verified working model for structured output and tool calling |
| `APP_ENV` | No | `development` | Enables fail-closed `APP_ACCESS_CODE` gate and default live-run caps when set to `production` |
| `LOG_LEVEL` | No | `INFO` | Validated against `CRITICAL`, `ERROR`, `WARNING`, `INFO`, `DEBUG`, `NOTSET` |
| `LIVE_API_ENABLED` | No | `true` locally (`false` in `render.yaml`) | Safe dormant default (`false`) on Render; toggle to `true` temporarily in Render Dashboard for supervised testing, then return to `false` |
| `APP_ACCESS_CODE` | Yes (`production`) | `None` | Shared sidebar passcode (`SecretStr`); fail-closed in `production` unless `ALLOW_UNAUTHENTICATED_PUBLIC_RUNS=true` |
| `ALLOW_UNAUTHENTICATED_PUBLIC_RUNS` | No | `false` | Must remain `false` for gated public hosting |
| `MAX_LIVE_RUNS_PER_SESSION` | No | `2` (`production`), `None` otherwise | **Session-local** cap (`ui_session_live_runs`); resets on browser reload or new tab |
| `MAX_LIVE_RUNS_TOTAL` | No | `5` (`production`; `1` in `render.yaml`), `None` otherwise | **Ephemeral process-local** cap (`_PROCESS_LIVE_RUNS`); resets on restart, redeploy, or Render spin-down (NOT persistent or global) |

For Render Free (`singapore`) + Cloudflare DNS deployment instructions (`render.yaml`, `.python-version`, `.streamlit/config.toml`, and `marketscout.vaibhv19.dev`), see [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md).

---

## 9. How to Run the Application

### Public Hosted Application (Render + Cloudflare)

- **Official URL:** [https://marketscout.vaibhv19.dev](https://marketscout.vaibhv19.dev)
- **Render Fallback URL:** [https://talent-market-scout-eijn.onrender.com](https://talent-market-scout-eijn.onrender.com)

The live deployment runs on **Render Free** (`Singapore`) behind **Cloudflare DNS** (`main` commit `bd8dddb`). Expect a `30–60s` cold start after `15` minutes of inactivity, and note that `LIVE_API_ENABLED=false` is set by default so the public UI loads safely with zero external API spend until an authorized operator enables live runs and supplies the sidebar **Access Passcode** (`APP_ACCESS_CODE`). See [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) for deployment details.

### Launch the Streamlit Web UI (Local)

From the repository root in Windows PowerShell:

```powershell
.\.venv\Scripts\streamlit.exe run app.py
```

Or via module execution:

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py
```

External API clients (`AdzunaClient` and `ChatGoogleGenerativeAI`) are instantiated **lazily** on the first valid search submission—merely launching the UI consumes zero API quota.

### Programmatic Execution (`TalentMarketScoutRunner`)

For Python scripts or test harnesses, [`TalentMarketScoutRunner`](src/talent_scout/services/runner.py) manages graph compilation, `thread_id` execution, HITL resumes, and artifact export:

```python
from pathlib import Path
from talent_scout.config.settings import load_settings
from talent_scout.services.llm import create_bound_adzuna_model, create_gemini_chat_model
from talent_scout.services.memory_store import create_preference_store
from talent_scout.services.runner import TalentMarketScoutRunner, export_brief_artifacts

settings = load_settings()
bound_model, adzuna_tool = create_bound_adzuna_model(settings)
runner = TalentMarketScoutRunner(
    bound_model=bound_model,
    adzuna_tool=adzuna_tool,
    skill_extractor_llm=create_gemini_chat_model(settings),
    brief_generator_llm=create_gemini_chat_model(settings),
    store=create_preference_store(),
)

result = runner.start_run(
    thread_id="example-thread-001",
    user_id="csm-demo",
    raw_request={
        "role": "Data Analyst",
        "location": "Bangalore",
    },
    initial_overrides={"plan_approval_enabled": True},
)
```

---

## 10. CLI Usage

**No interactive workflow CLI entrypoint is implemented.** Commands such as `python -m talent_scout` or CLI flags for running market briefs do not exist in this repository.

The only CLI scripts provided are two controlled diagnostic probe utilities under `scripts/`:

- [`scripts/probe_adzuna.py`](scripts/probe_adzuna.py) — Defaults to **dry-run mode** (reads existing `.cache/adzuna/*.json` files or prints planned endpoints without making HTTP calls). Pass `--live` only if you intentionally want to execute uncached Adzuna API requests.
- [`scripts/probe_gemini.py`](scripts/probe_gemini.py) — Defaults to **dry-run mode** (reads `.env` for `GEMINI_MODEL` and checks `.cache/gemini/` without making API calls). Pass `--live` only if you intentionally want to execute uncached Gemini API calls.

---

## 11. Streamlit UI Usage

[`app.py`](app.py) launches the workspace defined in [`src/talent_scout/ui/app.py`](src/talent_scout/ui/app.py) and [`src/talent_scout/ui/components.py`](src/talent_scout/ui/components.py):

1. **Hiring Request Intake:**
   - Required fields: **Role** and **Location**.
   - Optional fields: **Seniority** (`Not specified`, `Junior`, `Mid-level`, `Senior`, `Lead/Staff`), **Work mode** (`Not specified`, `Remote`, `Hybrid`, `On-site`), **Currency** (3-letter ISO-4217 code), and **Additional requirements** (up to 2,000 characters).
   - Blank Role or Location is blocked client-side before any graph run or API call.
2. **Utility Sidebar:**
   - Displays current workflow status badge (`Ready`, `Processing`, `Waiting for Input`, `Awaiting Plan Review`, `Completed`, `Cancelled`, `Error`).
   - **Review search plan before fetching** checkbox (enabled by default; toggles `plan_approval_enabled`).
   - **New Search** reset button (requires confirmation if a HITL interrupt is currently paused).
3. **Stage Stepper & HITL Screens:**
   - Renders `Intake -> Clarify -> Plan -> Fetch & Analyse -> Market Brief` progress.
   - Displays clarification question forms or the editable Search Plan Review card when paused.
4. **Completed Brief Workspace (3 Tabs):**
   - **Market Brief:** Header badges (`analysis_mode`, `overall_confidence`, `hiring_outlook`), Section A summary, Section B demand metrics & top employers Altair bar chart, Section C salary P25–Median–P75 range bar + provenance chart, Section D top technical skills Altair chart + separate expandable soft skills table, Section E insights with confidence/supporting-count badges and expandable posting references, Section F recommendations, and inline Section H summary strip.
   - **Evidence & Audit Trail:** Full retrieval funnel (`Adzuna Index Total -> Raw Fetched -> - Duplicates -> - Irrelevant -> = Analysed`), clarification Q&As, search expansions table, assumptions, limitations/warnings, Adzuna attribution, API request count, and a searchable table of all `filtered_postings` with clickable links.
   - **Export (JSON & Markdown):** One-click **Download Markdown (.md)** and **Download JSON (.json)** buttons plus formatted previews.

---

## 12. Human-in-the-Loop Workflows

### 1. Ambiguity Clarification (`clarification`)

- [`clarity_evaluator.py`](src/talent_scout/nodes/clarity_evaluator.py) evaluates intake requests deterministically offline.
- Requests missing discipline specificity (e.g., generic `"Engineer"`, `"Developer"`, `"Analyst"`, `"Manager"`) or using broad/placeholder locations (e.g., `"Texas"`, `"India"`, `"Remote"`, `"Anywhere"`) set `is_request_clear=False` and generate **1–3 targeted questions**.
- [`clarification.py`](src/talent_scout/nodes/clarification.py) pauses execution with LangGraph `interrupt()` and resumes via `Command(resume=...)` on the same `thread_id`.
- **Single-round cap & vague-answer safety:** Clarification asks at most `1` round (`MAX_CLARIFICATION_ROUNDS = 1`). Phrases like `"I don't know"`, `"not sure"`, or `"no preference"` are classified cleanly (`vague`, `no_preference`, `partial`, `meaningful`), trigger non-fabricating fallback assumptions logged in `clarification_assumptions`, and prevent infinite re-asking loops.

### 2. Pre-Fetch Search Plan Approval (`search_approval`)

- Enabled by default in the Streamlit UI (`plan_approval_enabled=True`) and configurable in `AgentState`.
- [`search_approval.py`](src/talent_scout/nodes/search_approval.py) pauses via `interrupt()` **after** `search_planner` and **before** `job_fetcher` (`0` Adzuna calls spent).
- The user can:
  - **Approve** the plan as proposed.
  - **Edit** `primary_query`, `title_variants`, `location_filter`, `max_days_old`, `results_per_page` (`1–50`), `work_mode_filter`, or `seniority_filter`—while `country_code` remains read-only and `EssentialConstraints` (locked role keywords, locked location, locked work mode) are strictly enforced. *(Note: `seniority` / `seniority_filter` is retained as planning and recommendation title-variant context rather than sent as an Adzuna HTTP query parameter or enforced in `post_filter`.)*
  - **Cancel** the run cleanly (`run_status="cancelled"`), consuming zero Adzuna API calls.

---

## 13. Adzuna & Gemini Integration

### Adzuna Jobs API (`src/talent_scout/tools/`)

- [`location_resolver.py`](src/talent_scout/services/location_resolver.py) maps normalized locations offline to the **19 supported Adzuna endpoints** (`at`, `au`, `be`, `br`, `ca`, `ch`, `de`, `es`, `fr`, `gb`, `in`, `it`, `mx`, `nl`, `nz`, `pl`, `sg`, `us`, `za`) before any network call. Unsupported countries (e.g., Ireland) fail cleanly offline with `0` API calls.
- [`adzuna_client.py`](src/talent_scout/tools/adzuna_client.py) enforces D-04 bounds (`page == 1`, `1 <= results_per_page <= 50`), normalizes Adzuna records into `PostingRecord` (mapping pay periods to `hourly`, `daily`, `weekly`, `monthly`, `annual`, or `unknown`, flagging `description_truncated`), and tracks transient vs. non-transient errors.
- [`adzuna_tool.py`](src/talent_scout/tools/adzuna_tool.py) exposes `search_adzuna_jobs` as a typed LangChain `@tool` validated by `AdzunaSearchToolInput`.
- [`job_fetcher.py`](src/talent_scout/nodes/job_fetcher.py) prompts the bound Gemini model to emit exactly one `search_adzuna_jobs` call per attempt, verifies `country_code` consistency and D-04 bounds before execution, and stores raw batches under deterministic `retrieval_key`s (`r0_q0_p1`, etc.).

### Google Gemini (`src/talent_scout/services/llm.py`)

- Instantiates `ChatGoogleGenerativeAI` with `max_retries=1` (no hidden automatic retries) and `timeout=60.0`s.
- Structured outputs use `.with_structured_output(..., include_raw=True)` paired with `invoke_structured_with_repair()`:
  1. First attempts zero-cost local JSON/fence salvage (`_attempt_local_json_salvage`) if raw text contains a single valid schema object.
  2. Falls back to bounded LLM repair (`DEFAULT_STRUCTURED_REPAIR_ATTEMPTS = 1`, `MAX_STRUCTURED_REPAIR_ATTEMPTS = 2`).
  3. On unrecoverable parsing or quota errors, skill extraction marks affected batch postings as `extraction_status="failed"` and summary generation falls back to `build_deterministic_summary_fallback()` rather than crashing or fabricating data.

---

## 14. Search Planning & Bounded Broadening

1. **Planning (`search_planner.py`):** Produces a D-04-validated `SearchPlan` targeting up to `50` postings on `page=1`.
2. **Deduplication & Filtering (`post_filter.py`):**
   - Deduplicates postings deterministically across retrieval batches.
   - Filters irrelevant listings against role relevance and `EssentialConstraints`.
3. **Sufficiency Check (`sufficiency.py`):**
   - Evaluates `len(filtered_postings) >= 10` (`SUFFICIENCY_MIN_POSTINGS = 10`). Raw `api_total_count` never satisfies sufficiency.
4. **Bounded Broadening (`search_broadener.py`):**
   - Strictly capped at **`MAX_BROADENING_RETRIES = 2`**:
     - **Retry 1 (`retry_count == 0`):** Relaxes optional `max_days_old`, strips unlocked seniority modifiers, or applies curated `SAFE_ROLE_SYNONYMS` within the exact requested location and `country_code`.
     - **Retry 2 (`retry_count == 1`):** Expands geography one tier outward via `LOCATION_EXPANSION_HIERARCHY` within the same `country_code` (e.g., `Indore -> Madhya Pradesh`, `Bangalore -> Karnataka`, `Austin -> Texas`) and/or widens to a same-discipline parent role (`PARENT_DISCIPLINE_MAP`), never weakening locked constraints or repeating an already-executed query signature.
   - If unique relevant postings remain `< 10` after broadening:
     - `1–9` postings -> `analysis_mode="degraded_sparse"` (`overall_confidence="LOW"`).
     - `0` postings -> `analysis_mode="degraded_zero"` (`overall_confidence="LOW"`, skips `skill_extractor` and `analytics`, routes directly to `brief_generator`).

---

## 15. Skill Extraction & Market Analytics

- **Batching (`batching.py`):** When `len(filtered_postings) <= 200`, all postings are extracted in a single batch (`batch_mode_required=False`). When `> 200`, postings are partitioned deterministically into chunks of `50` (`DEFAULT_EXTRACTION_BATCH_SIZE = 50`) and processed sequentially.
- **Skill Normalization (`skill_normalization.py`):**
  - Uses curated, module-load-verified disjoint maps (`EXACT_SKILL_ALIASES`, `FOLDED_SKILL_ALIASES`, `AMBIGUOUS_SKILL_TOKENS`, `GENERIC_SOFT_SKILL_ALIASES`).
  - Prevents false merges (e.g., `Java` vs. `JavaScript`, `React` vs. `React Native`, `C` vs. `C++` vs. `C#`, `SQL` vs. `PostgreSQL`) and quarantines ambiguous short tokens (`tf`, `ts`, `pm`, `pg`, bare `go`).
  - Counts each canonical skill **at most once per unique posting** and separates generic soft skills (`soft_skills`) from technical skills (`skills`).
- **Demand Analytics (`demand_analytics.py`):** Computes `analysed_postings_count`, retrieval funnel counts, oldest/newest posting timestamps, `30`-day recent posting share, normalized top employers (up to `10`), and description-truncation percentage.
- **Compensation Analytics (`compensation.py` & `currencies.py`):**
  - Validates currency codes offline against the SIX Group ISO-4217 List One snapshot (`data/reference/list-one.xml`, version `six-list-one-2026-09-17`).
  - Performs **zero FX conversion**; isolates mismatched currencies cleanly.
  - Normalizes verified known periods (`annual`, `monthly`, `weekly`, `daily`, `hourly`) and excludes `unknown` pay periods from numeric benchmarks.
  - Restricts primary `p25_salary`, `median_salary`, `p75_salary`, and IQR (computed via pure-Python R-7 linear interpolation) strictly to **closed-range** (`salary_min` and `salary_max` present and valid) **employer-disclosed** (`salary_is_predicted=False`) records. Adzuna-predicted and unknown-provenance salaries are tracked separately and never mixed into disclosed benchmarks.

---

## 16. Structured Talent Market Brief Output

[`TalentMarketBrief`](src/talent_scout/schemas/brief.py) enforces cross-section invariants across **Sections A–H**:

| Section | Field(s) | Description & Invariants |
| --- | --- | --- |
| **Header** | `role`, `location`, `generated_at`, `analysis_mode`, `overall_confidence` | UTC timestamp, mode (`normal` / `degraded_sparse` / `degraded_zero`), overall confidence |
| **A. Summary** | `summary` | Grounded 2–3 sentence executive summary (LLM with deterministic fallback) |
| **B. Demand & Volume** | `demand_and_volume` (`DemandStats`) | Analysed count, separate `api_total_count`, funnel counts, recency, top employers |
| **C. Compensation** | `compensation` (`CompensationStats`) | Currency/period, disclosed vs. predicted counts, P25/median/P75 when available |
| **D. Skills** | `skills`, `soft_skills` | Technical skill frequencies and separately reported soft skills |
| **E. Key Insights** | `insights` (`list[MarketInsight]`) | Findings with `confidence`, `supporting_postings_count <= analysed_postings_count`, and `evidence_references` |
| **F. Recommendations** | `recommendations` (`HiringRecommendations`) | `suggested_job_title`, `recommended_salary_band` (requires `>= 3` disclosed closed-range records, else `"Insufficient disclosed salary data"`), and `<= 5` technical `skills_to_emphasize` |
| **G. Hiring Outlook** | `hiring_outlook`, `hiring_outlook_justification` | Deterministic `FAVOURABLE`, `COMPETITIVE`, or `HARD TO FILL` + single-line justification |
| **H. Run Notes** | `run_notes` (`RunNotes`) | Questions/answers, funnel summary, `search_expansions`, `assumptions`, `data_limitations`, Adzuna attribution |

---

## 17. Evidence, Confidence Levels & Run Notes

- **Deterministic Confidence (`confidence.py`):** Evaluates conjunctive (`AND`) gates across evidence quantity, coverage, and dimension consistency:
  - `< 10` supporting postings or `degraded_*` mode forces `LOW` confidence.
  - Description truncation `>= 90.0%` forces skill confidence to `LOW`; `70.0%–89.9%` caps skill confidence at `MEDIUM`.
  - Compensation confidence is capped at `MEDIUM` when `(predicted + unknown_classification) / salary_available > 25%`, and falls to `LOW` when verified disclosed closed-range postings are `< 10` (or `weak` dispersion).
  - Any narrative confidence override is strictly one-way **downgrade-only**.
- **Evidence Traceability (`evidence.py`):** Every `EvidenceReference` is verified against `filtered_postings`; fabricated IDs or drifted titles/companies/`redirect_url`s are stripped or restored from source postings with warnings, and explicit Adzuna attribution is enforced in `RunNotes`.

---

## 18. JSON & Markdown Exports

- [`renderer.py`](src/talent_scout/services/renderer.py) produces synchronized `brief_json` (`brief.model_dump_json(indent=2)`) and `brief_markdown` (Sections A–H with Markdown-escaped text and tables) from the validated `TalentMarketBrief`.
- [`export_brief_artifacts()`](src/talent_scout/services/runner.py) writes `<slug>.json` and `<slug>.md` (where `<slug>` is built from `role` and `location`, e.g., `data_analyst_bangalore`; for Task 75, the UI export `software_engineer_austin_tx.{json,md}` was saved under `samples/` as `engineer_texas_hitl.{json,md}` to match [`docs/IMPLEMENTATION_ROADMAP.md`](docs/IMPLEMENTATION_ROADMAP.md)).
- In the Streamlit UI, the **Export (JSON & Markdown)** tab provides direct download buttons for both formats.

---

## 19. LangGraph Store Preference Persistence

Implemented via [`memory_store.py`](src/talent_scout/services/memory_store.py) and [`preference_hooks.py`](src/talent_scout/nodes/preference_hooks.py):

- When compiled with a `BaseStore` (such as `InMemoryStore` in `build_default_runner()`), `preference_loader` and `preference_saver` wrap the workflow.
- **Explicit Identity Isolation:** Requires a validated non-empty `user_id` in `configurable.user_id`; never falls back to a shared `"default_user"` bucket.
- **Strict Scope:** Persists only explicitly supplied, ISO-4217-validated reporting `currency` under namespace `("talent_scout", "user_preferences", <user_id>)`, key `"defaults"`.
- **Non-Overriding Recall:** Subsequent threads for the same `user_id` pre-populate `currency` only when omitted in the new request and log the applied preference in `applied_preferences`; explicit request currencies always take precedence.

---

## 20. Testing & Verification Commands

All automated tests run **100% offline** using local JSON fixtures (`tests/fixtures/`) and mocks (`pytest-mock`), consuming zero Adzuna or Gemini quota.

Run the full test suite from the repository root in Windows PowerShell:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

> **Important:** Invoke Pytest via `.\.venv\Scripts\python.exe -m pytest` rather than bare `.\.venv\Scripts\pytest.exe`. `pytest.ini` configures `pythonpath = src`, and `tests/integration/test_plan_approval.py` imports a shared helper from `tests.integration.test_hitl_mocked_e2e`, which requires the repository root on `sys.path` (automatic with `python -m pytest`).

Targeted offline test suites:

```powershell
# Unit tests only
.\.venv\Scripts\python.exe -m pytest tests\unit -q

# Integration & HITL tests only
.\.venv\Scripts\python.exe -m pytest tests\integration -q

# Streamlit UI AppTest suite only
.\.venv\Scripts\python.exe -m pytest tests\ui -q
```

Verified full-suite result on `develop`: **`522 passed in 36.37s`** (`0` failures, `0` skipped).

Safe dry-run diagnostic probe commands (no live API calls unless `--live` is explicitly passed):

```powershell
.\.venv\Scripts\python.exe scripts\probe_adzuna.py
.\.venv\Scripts\python.exe scripts\probe_gemini.py
```

---

## 21. Security & API Quota Safeguards

- **Credential Protection:**
  - `.env` and `.cache/` are excluded by [`.gitignore`](.gitignore).
  - [`Settings`](src/talent_scout/config/settings.py) wraps API credentials in Pydantic `SecretStr`.
  - [`graph.py`](src/talent_scout/graph.py) rejects secret/credential keys (`api_key`, `app_id`, `app_key`, `secret`, `password`, `token`, etc.) inside `RunnableConfig.configurable` so secrets are never checkpointed.
  - [`redaction.py`](src/talent_scout/utils/redaction.py) and `llm.py` scrub configured secrets, URL query credentials (`app_id=`, `app_key=`, `api_key=`, `key=`), headers, and bare Google API key patterns from logs, warnings, and exceptions.
- **Adzuna API Quota Protection:**
  - Single-page D-04 retrieval cap (`page == 1`, `results_per_page <= 50`), `MAX_BROADENING_RETRIES = 2`, automatic Adzuna HTTP retries disabled across all environments (including `APP_ENV=production`) unless `ADZUNA_ENABLE_RETRIES=true`, and the pre-fetch `search_approval` gate (`Review search plan before fetching`) protect against unintended API calls.
  - Hosted defaults in [`render.yaml`](render.yaml) set `LIVE_API_ENABLED=false` (dormant safe mode until temporarily enabled in the Render Dashboard for supervised testing and returned to `false` afterward), fail-closed `APP_ACCESS_CODE` verification, session-local caps (`ui_session_live_runs`, reset on reload/new tab), and an ephemeral process-local cap (`_PROCESS_LIVE_RUNS`, `MAX_LIVE_RUNS_TOTAL=1` in `render.yaml`, reset on restart/redeploy/spin-down).
  - Controlled probe scripts ([`scripts/probe_adzuna.py`](scripts/probe_adzuna.py) and [`scripts/probe_gemini.py`](scripts/probe_gemini.py)) default to dry-run mode and require `--live` for uncached requests.

---

## 22. Technical & Data Limitations

- **In-Memory State, Store, & Run Counters:** `MemorySaver` checkpoints, `InMemoryStore` preferences, and `_PROCESS_LIVE_RUNS` (`MAX_LIVE_RUNS_TOTAL`) all live in process RAM. Restarting the Python/Streamlit process, redeploying, or a Render Free `15`-minute idle spin-down resets paused threads, stored currency defaults, and `_PROCESS_LIVE_RUNS` (the UI handles expired sessions with a reset notice); `ui_session_live_runs` is session-local and resets on browser reload or a new tab. Neither counter provides persistent global quota protection across restarts.
- **Render Free Memory Margin:** Measured locally on Windows without live calls, headless Streamlit starts at `67.57 MB` WorkingSet (`/_stcore/health`), full module import reaches `246.00 MB` WorkingSet, and `17` offline UI workflow tests peak at `283.39 MB` WorkingSet (`797.85 MB` Windows `PrivateUsage` commit due mainly to `numpy` virtual buffer reservation). Actual Linux cgroup memory under Render Free's `512 MB` limit must be confirmed in Render Metrics after initial deployment.
- **Truncated Adzuna Descriptions:** Observed Adzuna snippets cap around 500 characters (`94%–100%` truncated in initial probes), which limits skill recall and triggers deterministic confidence caps (`>= 90% -> LOW`, `70%–89.9% -> <= MEDIUM`).
- **Predicted Compensation Prevalence:** Some markets return mostly `salary_is_predicted` estimates (e.g., `92%` in the cached Austin probe). Because predicted estimates are excluded from primary benchmarks, disclosed salary bands may report `"Insufficient disclosed salary data"`.
- **No Currency FX Conversion:** Mixed-currency postings are isolated rather than converted via exchange rates.
- **Supported Markets:** Pre-call country resolution supports only the 19 `SUPPORTED_ADZUNA_COUNTRY_CODES` markets (`at`, `au`, `be`, `br`, `ca`, `ch`, `de`, `es`, `fr`, `gb`, `in`, `it`, `mx`, `nl`, `nz`, `pl`, `sg`, `us`, `za`).
- **Adzuna Development Quota:** Live Adzuna developer tiers carry strict call limits; live testing should be deliberate and keep `Review search plan before fetching` enabled.

---

For full Render + Cloudflare DNS setup instructions, see [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).
