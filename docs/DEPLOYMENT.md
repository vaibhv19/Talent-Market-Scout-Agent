# Deployment Guide & Live Verification: Render Free + Cloudflare DNS

This document covers both the **verified public deployment** of **Talent Market Scout Agent** and its reproducible setup & operational configuration on **Render Free** (`singapore` region) with **Cloudflare DNS** for `marketscout.vaibhv19.dev`.

No separate REST API or decoupled frontend is required: Render runs the headless Streamlit + LangGraph application (`app.py`) directly and serves the UI, WebSocket session stream (`/_stcore/stream`), and native health check (`/_stcore/health`) from one Python process.

---

## 1. Verified Live Deployment Status (Completed)

| Item | Verified Value / State |
| --- | --- |
| **Official Public URL (Custom Domain)** | [https://marketscout.vaibhv19.dev](https://marketscout.vaibhv19.dev) |
| **Render Default Service URL** | [https://talent-market-scout-eijn.onrender.com](https://talent-market-scout-eijn.onrender.com) |
| **Hosting Provider & Plan** | Render Python Web Service (`talent-market-scout`, **Render Free**) |
| **Region** | **Singapore** (`singapore`) |
| **DNS & Edge Proxy Provider** | **Cloudflare DNS** |
| **HTTPS / TLS** | Verified; SSL certificate issued |
| **Deployed Branch & Commit** | **`main`** @ merge commit **`bd8dddb`** |
| **Public UI & Custom Domain Check** | Completed — site opens via `https://marketscout.vaibhv19.dev` and renders the Streamlit workspace cleanly |
| **Hosted Live API State** | **`LIVE_API_ENABLED=false`** (dormant safe mode; live Adzuna/Gemini execution remains disabled and untested on the hosted instance) |
| **Access Passcode Gate** | `APP_ACCESS_CODE` (`sync: false`) configured in Render; required in sidebar before live runs whenever `LIVE_API_ENABLED=true` |

> [!NOTE]
> **Scope of Hosted Verification:** Public custom-domain routing, Cloudflare HTTPS/TLS, and Streamlit UI rendering have been verified on `https://marketscout.vaibhv19.dev` while **`LIVE_API_ENABLED=false`**. No live Adzuna or Gemini calls have been executed through the hosted instance, persistent cross-restart state is not enabled, and Linux container RSS under Render Free's `512 MB` RAM limit remains unverified under a live workflow run.

---

## 2. Deployment Artifacts in Repository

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

## 3. Environment Variables (Render Dashboard)

Non-secret production defaults are preconfigured in [`render.yaml`](../render.yaml). Secrets use `sync: false` in [`render.yaml`](../render.yaml) so Render stores them in the Dashboard without ever storing credentials in Git.

### Secrets (`sync: false` — configured in Render Dashboard)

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
| `LIVE_API_ENABLED` | **`false`** *(active hosted default)* | Safe dormant default preventing external API calls; toggle temporarily to `true` in Render Dashboard for supervised testing, then return to `false` |
| `ALLOW_UNAUTHENTICATED_PUBLIC_RUNS` | unset (`false`) | Keep `false` on public hosting; fail-closed check blocks live runs whenever `APP_ACCESS_CODE` is unset |
| `MAX_LIVE_RUNS_PER_SESSION` | `2` | **Session-local cap** (`ui_session_live_runs` in `st.session_state`): applies only to one browser session and **resets to `0` on page refresh, new tab, or incognito window** |
| `MAX_LIVE_RUNS_TOTAL` | `1` | **Ephemeral process-local cap** (`_PROCESS_LIVE_RUNS` in `src/talent_scout/ui/app.py`): caps live runs within one active Python process uptime; **resets to `0` on restart, redeployment, or Render spin-down** (NOT persistent or global quota protection) |

---

## 4. Quota, Retry, & Logging Safeguards

1. **Active Dormant Safe Mode (`LIVE_API_ENABLED=false`):**
   - With `LIVE_API_ENABLED=false`, the hosted site starts cleanly, renders the UI over HTTPS, and blocks intake submission or non-cancel HITL resume execution (`"Live API execution is currently disabled (LIVE_API_ENABLED=false)."`), protecting the remaining Adzuna developer quota (~`20` calls remaining out of `25` initial calls per [`.cache/adzuna/usage.json`](../.cache/adzuna/usage.json) and `docs/ARCHITECTURE.md`).
2. **Temporary Supervised Live Execution via Render Dashboard:**
   - When an authorized operator wants to run a supervised live rehearsal or demo on the hosted instance:
     1. Confirm `APP_ACCESS_CODE` is set in Render **Environment**.
     2. Edit `LIVE_API_ENABLED` in Render **Environment** from `false` to `true` and save (Render redeploys the container with `MAX_LIVE_RUNS_TOTAL=1`).
     3. Enter the sidebar **Access Passcode** (`APP_ACCESS_CODE`), keep `Review search plan before fetching` enabled, and run the supervised search while monitoring Render Metrics (`< 512 MB` Linux RSS) and Adzuna quota (`1–3` HTTP calls per run with `MAX_BROADENING_RETRIES = 2`).
     4. **Immediately set `LIVE_API_ENABLED` back to `false`** in Render **Environment** once testing finishes—disabling further live intake submissions and non-cancel resumes (while still allowing cancellation of paused checkpoints with `0` API calls).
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
     - If an unexpected runtime `Exception` escapes `start_run()` or `resume_run()` after potentially executing billable API calls, `_PROCESS_LIVE_RUNS` **is retained** and `ui_session_live_runs` is incremented so mid-run errors cannot release slots and replay billable requests.
     - **Default HITL Gemini usage inspection:** Under the default compiled graph (`build_default_runner()` -> `build_graph()`), `request_intake`, `clarity_evaluator`, `clarification`, `search_planner` (uses deterministic `search_planner_node` with `structured_llm=None`), and `search_approval` make **`0` Gemini calls and `0` Adzuna calls**, so pausing, revising, or cancelling before approving retrieval spends `0` external API calls. *(Caveat: if `make_search_planner_node(structured_llm=...)` is explicitly wired in custom callers with an LLM planner, planning before `search_approval` would make an unmetered LLM call before release; deterministic `search_planner` fatal errors such as unsupported countries are also counted conservatively once inside `start_run()`/`resume_run()`.)*
6. **Centralized Logging & Secret Redaction:**
   - `configure_logging()` ([`src/talent_scout/config/settings.py`](../src/talent_scout/config/settings.py)) initializes UTC log formatting and attaches `SecretRedactingFilter` ([`src/talent_scout/utils/redaction.py`](../src/talent_scout/utils/redaction.py)) to the root logger and active handlers.
   - `redact_secrets()` masks `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, `GEMINI_API_KEY`, `APP_ACCESS_CODE` values/assignments and bare `AIza...` Google API key patterns.

---

## 5. Render Free Limitations, Region Trade-Off, & Local Memory Measurements

### Region Trade-Off (`singapore` vs. `oregon`)

[`render.yaml`](../render.yaml) sets `region: singapore` (supported on `plan: free`):

- **Why `singapore`:** Streamlit renders and updates UI state over persistent WebSockets (`/_stcore/stream`), so interactive responsiveness depends directly on browser-to-Render RTT. For India/APAC users and supervised testing, `singapore` (`~40–70 ms` regional RTT vs. `~210–280 ms` trans-Pacific to Oregon) substantially improves interactive responsiveness. `generativelanguage.googleapis.com` uses Google Anycast routing near both regions, while US/EU-origin Adzuna backend hops (`1–3` HTTP GETs per run) are modestly closer from `oregon`. If primary usage shifts to US evaluators, changing `region: oregon` in [`render.yaml`](../render.yaml) reverses this trade-off cleanly.

### Cold Starts & In-Memory State Caveats

- **Idle Spin-Down (Cold Starts):** On Render Free, the web service spins down after `~15` minutes without inbound traffic; the next request triggers a `30–60s` cold start while the container boots.
- **No Persistent State Across Restarts:** `MemorySaver` checkpoints (paused HITL threads), `InMemoryStore` currency preferences, `.cache/adzuna/usage.json`, and `_PROCESS_LIVE_RUNS` exist only in container RAM/ephemeral disk and reset whenever Render restarts, redeploys, or spins down the service. The Streamlit UI detects lost in-memory checkpoints gracefully and prompts for a fresh search.

### Local Memory Measurements (Windows, Offline Only — Linux RSS Unverified)

Measured locally on Python `3.14.2` without making any live API calls:

- **Headless Uvicorn/Streamlit HTTP server idle (`GET /_stcore/health` -> `200 ok`, `GET /` -> `200`):** `67.57 MB` WorkingSet (`53.84 MB` PrivateMemory).
- **Full application/dependency import (`pydantic`, `httpx`, `numpy`, `pandas`, `pyarrow`, `altair`, `langgraph`, `langchain_google_genai`, `streamlit`, `talent_scout.graph`, `talent_scout.ui.app`):** `246.00 MB` WorkingSet.
- **Peak memory across `17` offline Streamlit `AppTest` workflow tests:** `283.39 MB` Peak WorkingSet (`278.79 MB` WorkingSet after completion).

> [!WARNING]
> **Windows Virtual Commit vs. Linux Cgroup `512 MB` Limit:**
> On Windows, importing `numpy` increases `PrivateUsage` commit reservation from `24.08 MB` to `576.60 MB` (`797.85 MB` peak across the UI test run) while resident `WorkingSetSize` remains `246.00 MB`–`283.39 MB`. Because Render Free enforces a hard **`512 MB` RAM** Linux container limit, **actual Linux container RSS on Render Free has not been verified under live execution yet** and must be inspected in Render Metrics if `LIVE_API_ENABLED=true` is later enabled. If memory headroom is tight under live runs, set `OPENBLAS_NUM_THREADS=1` / `OMP_NUM_THREADS=1` or upgrade to Render Starter (`$7/month`).

---

## 6. Reproducible Deployment Procedure (Reference Guide)

> [!TIP]
> **Status Distinction:** The procedure below has already been completed to provision the active deployment at [https://marketscout.vaibhv19.dev](https://marketscout.vaibhv19.dev) (`main` @ `bd8dddb`). Keep these exact steps as a repeatable reference for re-provisioning or disaster recovery.

### Step A — Provision the Dormant Render Blueprint Service

1. Sign in to the Render Dashboard and click **New -> Blueprint**.
2. Connect the GitHub repository and select branch **`main`**.
3. Verify [`render.yaml`](../render.yaml) creates web service `talent-market-scout` with `plan: free`, **`region: singapore`**, `LIVE_API_ENABLED: "false"`, and `MAX_LIVE_RUNS_TOTAL: "1"`.
4. Configure all four `sync: false` secrets when prompted:
   - `ADZUNA_APP_ID`
   - `ADZUNA_APP_KEY`
   - `GEMINI_API_KEY`
   - `APP_ACCESS_CODE`
5. Trigger the deploy and confirm build (`pip install --no-cache-dir -r requirements.txt`) succeeds and **`/_stcore/health`** returns `HTTP 200 ok`. Open the Render `*.onrender.com` URL ([https://talent-market-scout-eijn.onrender.com](https://talent-market-scout-eijn.onrender.com)) and confirm the UI loads in dormant safe mode (`LIVE_API_ENABLED=false`, `0` external API calls).

### Step B — Attach Custom Domain in Render

1. In the Render service dashboard, open **Settings -> Custom Domains -> Add Custom Domain** and enter **`marketscout.vaibhv19.dev`**.
2. Obtain the exact **`CNAME`** target assigned by Render (e.g., `talent-market-scout-eijn.onrender.com` or the service-specific `*.onrender.com` hostname displayed).

### Step C — Configure Cloudflare DNS & SSL/TLS (`vaibhv19.dev`)

1. Open the Cloudflare Dashboard for zone `vaibhv19.dev` -> **DNS -> Records**.
2. Add a **`CNAME`** record:
   - **Type:** `CNAME`
   - **Name:** `marketscout`
   - **Target:** Exact `CNAME` target copied from Render
   - **TTL:** `Auto`
   - **Proxy status (initial setup):** Start with **DNS only** (grey cloud) so Render completes domain verification and SSL certificate issuance cleanly without proxy challenge interference.
3. Return to Render **Settings -> Custom Domains** and click **Verify** until both DNS verification and SSL certificate issuance show verified.
4. *(Optional if enabling Cloudflare Proxy / orange cloud)*:
   - Set Cloudflare **SSL/TLS -> Overview** to **`Full (strict)`** (never `Flexible`, which causes redirect/mixed-protocol errors).
   - Ensure Cloudflare **Network -> WebSockets** is **Enabled** (required for Streamlit `/_stcore/stream`).
   - Switch the `marketscout` `CNAME` record to **Proxied** (orange cloud) and re-verify `/_stcore/health` and interactive UI WebSocket loading.

### Step D — Verify Custom-Domain Deployment in Safe Default Mode

1. Confirm `https://marketscout.vaibhv19.dev/_stcore/health` returns `ok` and [https://marketscout.vaibhv19.dev](https://marketscout.vaibhv19.dev) opens and renders the Streamlit UI over HTTPS while `LIVE_API_ENABLED=false`.
2. Leave `LIVE_API_ENABLED=false` outside explicitly supervised live sessions (see Section 4.2 when controlled live execution is needed).

---

## 7. Completed Deployment Milestones vs. Future Operational Improvements

### Completed Deployment Milestones (Task 71)

- **Repository Config Merged (`main` @ `bd8dddb`):** [`render.yaml`](../render.yaml), [`.python-version`](../.python-version), headless [`.streamlit/config.toml`](../.streamlit/config.toml), UTF-8 [`requirements.txt`](../requirements.txt), and fail-closed production guards merged cleanly into `main`.
- **Render Service Provisioned:** `talent-market-scout` deployed on Render Free (`singapore`, `https://talent-market-scout-eijn.onrender.com`) with `sync: false` secrets stored in Render and `LIVE_API_ENABLED=false` active.
- **Cloudflare DNS & HTTPS Verified:** Custom domain `marketscout.vaibhv19.dev` mapped via Cloudflare `CNAME`, SSL certificate issued, and public Streamlit UI rendering verified at [https://marketscout.vaibhv19.dev](https://marketscout.vaibhv19.dev).

### Future / Optional Operational Improvements (Not Currently Implemented)

- **Supervised Live Hosting Smoke Check (`LIVE_API_ENABLED=true`):** If desired during final rehearsal/demo, temporarily flip `LIVE_API_ENABLED=true` in Render Dashboard, inspect **Render -> Metrics** to verify live Linux container memory stays under `512 MB`, and restore `LIVE_API_ENABLED=false` immediately afterward.
- **Always-On Compute (`Render Starter`, `$7/month`):** Eliminates `~15`-minute idle spin-downs and `30–60s` cold starts if persistent availability without wake delays is required later.
- **External Persistence Layer (Postgres / Redis):** Would be needed only if paused HITL threads (`PostgresSaver`), `Store` preferences, or run-quota counters must survive container restarts or scale beyond a single free instance.
