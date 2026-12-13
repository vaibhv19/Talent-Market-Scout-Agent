# Deployment Guide: Render Free + Cloudflare DNS

This document describes the production deployment configuration for the **Talent Market Scout Agent** using a **Render Python Web Service** (targeting **Render Free**, region **`singapore`**) with **Cloudflare DNS** for `marketscout.vaibhv19.dev`.

No separate REST API or decoupled frontend is required: Render runs the existing headless Streamlit + LangGraph application (`app.py`) directly and serves the UI, WebSocket session stream (`/_stcore/stream`), and native health check (`/_stcore/health`) from one Python process.

---

## 1. Deployment Artifacts in Repository

| File | Purpose | Key Configuration |
| --- | --- | --- |
| [`render.yaml`](../render.yaml) | Render Blueprint definition | Web service `talent-market-scout`, `runtime: python`, `plan: free`, `region: singapore`, `branch: main`, `healthCheckPath: /_stcore/health` |
| [`.python-version`](../.python-version) | Python runtime pin | `3.14` (resolved by Render to latest `3.14` patch; tested locally on `3.14.2`) |
| [`.streamlit/config.toml`](../.streamlit/config.toml) | Headless Streamlit server & browser config | `[server]` (`headless = true`, `address = "0.0.0.0"`, `enableCORS = true`, `enableXsrfProtection = true`) and `[browser]` (`gatherUsageStats = false`) |
| [`requirements.txt`](../requirements.txt) | Pinned Python dependencies | UTF-8 (no BOM), `79` pinned dependencies |
| [`.env.example`](../.env.example) | Environment variable template | Documents required secrets plus retry, kill-switch, and ephemeral session/process caps |

Render start command defined in [`render.yaml`](../render.yaml):

```bash
python -m streamlit run app.py --server.port $PORT --server.address 0.0.0.0 --server.headless true --browser.gatherUsageStats false
```

Build command:

```bash
pip install --no-cache-dir -r requirements.txt
```

Health check path:

- `GET /_stcore/health` (native Streamlit HTTP endpoint verified locally to return HTTP `200` with body `ok` even when `LIVE_API_ENABLED=false`).

---

## 2. Environment Variables (Render Dashboard)

Non-secret production defaults are preconfigured in [`render.yaml`](../render.yaml). Secrets use `sync: false` in [`render.yaml`](../render.yaml) so Render prompts for them in the Dashboard without ever storing credentials in Git.

### Secrets (`sync: false` — set in Render Dashboard)

| Variable | Required in Production | Description |
| --- | --- | --- |
| `ADZUNA_APP_ID` | When `LIVE_API_ENABLED=true` | Adzuna Jobs API application ID (`SecretStr`, masked in logs/dumps) |
| `ADZUNA_APP_KEY` | When `LIVE_API_ENABLED=true` | Adzuna Jobs API application key (`SecretStr`, masked in logs/dumps) |
| `GEMINI_API_KEY` | When `LIVE_API_ENABLED=true` | Google Gemini API key (`SecretStr`, redacted by `SecretRedactingFilter`) |
| `APP_ACCESS_CODE` | Yes (fail-closed) | Shared passcode required in the Streamlit sidebar (`Access Passcode`) before live runs execute unless `ALLOW_UNAUTHENTICATED_PUBLIC_RUNS=true` |

### Preconfigured / Optional Variables (`render.yaml` & `.env.example`)

| Variable | `render.yaml` Value | Behavior & Scope Limitations |
| --- | --- | --- |
| `APP_ENV` | `production` | Activates production fail-closed `APP_ACCESS_CODE` gate and default guard limits |
| `LOG_LEVEL` | `INFO` | Controls root logger verbosity (`CRITICAL`, `ERROR`, `WARNING`, `INFO`, `DEBUG`, `NOTSET`) |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Verified model used for downstream tool calling, skill extraction, and narrative synthesis |
| `ADZUNA_ENABLE_RETRIES` | `false` | Keeps `AdzunaClient` at `max_retries=0` (`NO_RETRY_POLICY`) across all environments (including `production`) |
| `ADZUNA_MAX_RETRIES` | unset (`None`) | Optional override (`0–5`) honored only when `ADZUNA_ENABLE_RETRIES=true` |
| `LIVE_API_ENABLED` | **`false`** *(safe hosted default)* | Safe dormant default preventing accidental external API calls; toggle temporarily to `true` in Render Dashboard for supervised testing, then return to `false` |
| `ALLOW_UNAUTHENTICATED_PUBLIC_RUNS` | unset (`false`) | Keep `false` on public hosting; fail-closed check blocks live runs whenever `APP_ACCESS_CODE` is unset |
| `MAX_LIVE_RUNS_PER_SESSION` | `2` | **Session-local cap** (`ui_session_live_runs` in `st.session_state`): applies only to one browser session and **resets to `0` on page refresh, new tab, or incognito window** |
| `MAX_LIVE_RUNS_TOTAL` | `1` | **Ephemeral process-local cap** (`_PROCESS_LIVE_RUNS` in `src/talent_scout/ui/app.py`): caps live runs within one active Python process uptime; **resets to `0` on restart, redeployment, or Render spin-down** (NOT persistent or global quota protection) |

---

## 3. Quota, Retry, & Logging Safeguards

1. **Dormant Safe Hosted Default (`LIVE_API_ENABLED=false` in `render.yaml`):**
   - With `LIVE_API_ENABLED=false`, the hosted service starts cleanly, serves the UI, and responds `HTTP 200 ok` on `/_stcore/health` with **`0` external Adzuna or Gemini calls**.
   - Any attempt to submit a search or resume a non-cancel checkpoint is blocked in [`src/talent_scout/ui/app.py`](../src/talent_scout/ui/app.py) (`"Live API execution is currently disabled (LIVE_API_ENABLED=false)."`), protecting the remaining Adzuna developer quota (~`20` calls remaining out of `25` initial calls per [`.cache/adzuna/usage.json`](../.cache/adzuna/usage.json) and `docs/ARCHITECTURE.md`).
2. **Temporary Supervised Live Execution via Render Dashboard:**
   - When you want to run a supervised live rehearsal or demo:
     1. Confirm `APP_ACCESS_CODE` is set in Render **Environment**.
     2. Edit `LIVE_API_ENABLED` in Render **Environment** from `false` to `true` and save (Render redeploys the container with `MAX_LIVE_RUNS_TOTAL=1`).
     3. Verify/run the live search while monitoring Adzuna usage (a single run with `MAX_BROADENING_RETRIES = 2` executes `1–3` Adzuna HTTP requests).
     4. **Immediately set `LIVE_API_ENABLED` back to `false`** in Render **Environment** once testing concludes—turning it back to `false` blocks all further live intake submissions and non-cancel resumes (still allowing cancellation of paused checkpoints with `0` API calls).
3. **No Automatic Adzuna Retries in Production (`ADZUNA_ENABLE_RETRIES=false`):**
   - `AdzunaClient` stays on `NO_RETRY_POLICY` (`max_retries=0`) across all environments (including `APP_ENV=production`) unless `ADZUNA_ENABLE_RETRIES=true` or explicit constructor overrides are supplied.
   - `ChatGoogleGenerativeAI` passes `max_retries=1` and bounded structured repair (`DEFAULT_STRUCTURED_REPAIR_ATTEMPTS = 1`).
4. **Fail-Closed Access Passcode (`APP_ACCESS_CODE`):**
   - `load_public_guard_settings()` ([`src/talent_scout/config/settings.py`](../src/talent_scout/config/settings.py)) requires `APP_ACCESS_CODE` whenever `APP_ENV=production` unless `ALLOW_UNAUTHENTICATED_PUBLIC_RUNS=true`.
   - Passcodes are verified in constant time via `PublicGuardSettings.verify_access_code()` (`hmac.compare_digest`) from sidebar input `Access Passcode` (`ui_access_code_input`).
5. **Ephemeral Session-Local vs. Process-Local Accounting (Not Persistent/Global):**
   - **Per-session (`ui_session_live_runs`):** Stored in `st.session_state`; bypassed cleanly by reloading the tab or opening a new browser session.
   - **Per-process (`_PROCESS_LIVE_RUNS`):** Guarded by `_PROCESS_GUARD_LOCK` within a single Python process uptime (`render.yaml` sets `MAX_LIVE_RUNS_TOTAL=1`). It does **not** persist across Render restarts, redeployments, or `15`-minute idle spin-downs, and each worker/replica maintains a separate counter. Do not rely on `MAX_LIVE_RUNS_TOTAL` as a durable global quota across restarts—keep `LIVE_API_ENABLED=false` outside supervised sessions.
   - **Exception-path & HITL accounting details:**
     - Clean HITL pauses (`interrupted=True` at `clarification` or `search_approval`), cancellations (`run_status="cancelled"`), and confirmed pre-API validation/configuration failures (`_resolve_runner()` `ConfigError`/`LLMConfigurationError` or `current_stage="intake"` validation failures) release the reserved `_PROCESS_LIVE_RUNS` slot and do not increment `ui_session_live_runs`.
     - If an unexpected runtime `Exception` escapes `start_run()` or `resume_run()` after potentially executing billable API calls, `_PROCESS_LIVE_RUNS` **is retained** and `ui_session_live_runs` is incremented so errors mid-run cannot release slots and replay billable requests.
     - **Default HITL Gemini usage inspection:** In the default compiled graph (`build_default_runner()` -> `build_graph()`), `request_intake`, `clarity_evaluator`, `clarification`, `search_planner` (uses deterministic `search_planner_node` with `structured_llm=None`), and `search_approval` make **`0` Gemini calls and `0` Adzuna calls**. Consequently, pausing, revising, or cancelling before approving retrieval spends `0` Adzuna and `0` Gemini calls under default wiring. *(Caveat: if `make_search_planner_node(structured_llm=...)` is explicitly wired in custom callers with an LLM planner, planning before `search_approval` would make an unmetered LLM call before release; also `search_planner` fatal errors such as unsupported countries are treated conservatively after entering `start_run()`/`resume_run()`.)*
6. **Centralized Logging & Secret Redaction:**
   - `configure_logging()` ([`src/talent_scout/config/settings.py`](../src/talent_scout/config/settings.py)) initializes UTC log formatting and attaches `SecretRedactingFilter` ([`src/talent_scout/utils/redaction.py`](../src/talent_scout/utils/redaction.py)) to the root logger and active handlers.
   - `redact_secrets()` masks `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, `GEMINI_API_KEY`, `APP_ACCESS_CODE` values/assignments and bare `AIza...` Google API key patterns.

---

## 4. Render Region, Free Tier Limits, & Local Memory Measurements

### Region Selection (`singapore` vs. `oregon`)

[`render.yaml`](../render.yaml) sets `region: singapore` (supported on `plan: free`):

- **Why `singapore`:** Streamlit renders and updates state over persistent WebSockets (`/_stcore/stream`), so interactive responsiveness depends directly on browser-to-Render RTT. For India/APAC users and supervised testing, `singapore` significantly reduces WebSocket latency compared to `oregon`. `generativelanguage.googleapis.com` uses Google Anycast routing near both regions; only US/EU-origin Adzuna backend hops are modestly closer from `oregon`. If final testing shifts primarily to US evaluators, changing `region: oregon` in `render.yaml` reverses that trade-off cleanly.

### Local Memory Measurements (Windows, Offline Verification)

Measured locally on Python `3.14.2` without making any live API calls:

- **Headless Uvicorn/Streamlit HTTP server idle (`GET /_stcore/health` -> `200 ok`, `GET /` -> `200`):** `67.57 MB` WorkingSet (`53.84 MB` PrivateMemory).
- **Full application/dependency import (`pydantic`, `httpx`, `numpy`, `pandas`, `pyarrow`, `altair`, `langgraph`, `langchain_google_genai`, `streamlit`, `talent_scout.graph`, `talent_scout.ui.app`):** `246.00 MB` WorkingSet.
- **Peak memory across `17` offline Streamlit `AppTest` workflow tests:** `283.39 MB` Peak WorkingSet (`278.79 MB` WorkingSet after completion).

> [!WARNING]
> **Windows Virtual Commit vs. Linux Cgroup RSS:**
> On Windows, importing `numpy` increases `PrivateUsage` commit reservation from `24.08 MB` to `576.60 MB` (peaking at `797.85 MB` across the UI test run), while actual resident `WorkingSetSize` remains `246.00 MB`–`283.39 MB`. Because Render Free enforces a hard **`512 MB` RAM** Linux container limit, **actual Linux cgroup memory under Render Free is not yet verified** and should be inspected in Render Metrics during smoke testing. If memory headroom proves tight under live traffic, set `OPENBLAS_NUM_THREADS=1` / `OMP_NUM_THREADS=1` or upgrade to Render Starter (`$7/month`).

### Operational Behavior on Render Free

- **15-Minute Idle Spin-Down:** Render Free spins down web services after `15` minutes without inbound traffic; the next request experiences a `30–60s` cold start.
- **Ephemeral In-Memory State:** `MemorySaver` checkpoints (paused HITL threads), `InMemoryStore` currency preferences, `.cache/adzuna/usage.json`, and `_PROCESS_LIVE_RUNS` live in container memory/ephemeral disk and reset on every restart, redeploy, or spin-down. The Streamlit UI handles lost in-memory checkpoints gracefully with a reset notice.

---

## 5. Manual Deployment Steps (Render + Cloudflare DNS)

Execute these steps only after merging approved `develop` changes into `main`:

### Step A — Create & Verify the Dormant Render Blueprint Service

1. Sign in to the Render Dashboard and click **New -> Blueprint**, connecting the repository on branch `main`.
2. Verify [`render.yaml`](../render.yaml) creates `talent-market-scout` in `singapore` (`plan: free`, `LIVE_API_ENABLED=false`, `MAX_LIVE_RUNS_TOTAL=1`).
3. When prompted for `sync: false` environment variables, enter:
   - `ADZUNA_APP_ID`
   - `ADZUNA_APP_KEY`
   - `GEMINI_API_KEY`
   - `APP_ACCESS_CODE`
4. Trigger the initial deploy and confirm build (`pip install --no-cache-dir -r requirements.txt`) and health check (`/_stcore/health` -> `200 ok`) succeed. Open the `*.onrender.com` URL and confirm the UI loads with `LIVE_API_ENABLED=false` (making `0` external API calls) and inspect **Render -> Metrics** (`< 512 MB` RAM).

### Step B — Attach `marketscout.vaibhv19.dev` in Render

1. Open **Settings -> Custom Domains -> Add Custom Domain** and enter `marketscout.vaibhv19.dev`.
2. Copy the exact `CNAME` target assigned by Render (for example `<your-service>.onrender.com`).

### Step C — Configure Cloudflare DNS (`vaibhv19.dev`)

1. Open Cloudflare Dashboard -> `vaibhv19.dev` -> **DNS -> Records**.
2. Add a `CNAME` record:
   - **Type:** `CNAME`
   - **Name:** `marketscout`
   - **Target:** `<your-render-service>.onrender.com` (exact value from Render)
   - **TTL:** `Auto`
   - **Proxy status (initial verification):** Start with **DNS only** (grey cloud) so Render completes DNS verification and TLS certificate issuance cleanly.
3. Return to Render **Settings -> Custom Domains** and click **Verify** until both DNS and TLS Certificate Issued show green.
4. *(Optional if enabling Cloudflare Proxy / orange cloud)*:
   - Set **SSL/TLS -> Overview** to **Full (strict)** (never **Flexible**).
   - Confirm **Network -> WebSockets** is **Enabled** (required for Streamlit `/_stcore/stream`).
   - Toggle the `marketscout` `CNAME` record to **Proxied** and re-verify `/_stcore/health` and UI WebSocket loading.

### Step D — Supervised Live Verification (Optional, Bounded)

1. Confirm `https://marketscout.vaibhv19.dev/_stcore/health` returns `ok` while `LIVE_API_ENABLED=false`.
2. Only when ready for a supervised live test: set `LIVE_API_ENABLED=true` in Render **Environment**, verify `APP_ACCESS_CODE` rejects invalid passcodes in the sidebar, execute your bounded run (`MAX_LIVE_RUNS_TOTAL=1`), and then **immediately set `LIVE_API_ENABLED` back to `false`**.
