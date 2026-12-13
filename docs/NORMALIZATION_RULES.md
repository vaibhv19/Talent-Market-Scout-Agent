# Salary and Skill Normalization Rules: Talent Market Scout Agent

| Document Metadata | Value |
| --- | --- |
| **Product Name** | Talent Market Scout Agent |
| **Organization** | Joveo (AI Enablement Intern Technical Assessment) |
| **Document Path** | `docs/NORMALIZATION_RULES.md` |
| **Authoritative Sources** | `docs/PRD.md`, `docs/DATA_CONTRACTS.md`, `docs/STATE_SCHEMA.md`, `docs/CONFIDENCE_THRESHOLDS.md`, `docs/HIRING_OUTLOOK_RULES.md`, `docs/SEARCH_SUFFICIENCY_RULES.md`, `docs/TECH_STACK.md`, `docs/REQUIREMENTS_TRACEABILITY.md` |
| **Target Branch** | `develop` |
| **Status** | Draft — Proposed Engineering Specification (Pre-Implementation Baseline) |
| **Last Updated** | 2026-12-13 |

> **Calibration & Status Disclaimer:** `docs/PRD.md` (`FR-14`, `FR-15`, `§5C`, `§5D`, `§16.5`) mandates consistent salary period/currency normalization and normalized, once-per-posting skill counting, while leaving exact conversion factors, currency filtering thresholds, and canonical alias tables open for engineering specification. Rules marked **Established** come directly from the PRD, Data Contracts, State Schema, Confidence Thresholds, or Hiring Outlook specs. Numerical multipliers, alias tables, and edge-case policies marked **Proposed** are deterministic baseline conventions awaiting implementation and stakeholder review. No Python application modules have been implemented yet.

---

## 1. Purpose and Scope

Job-board payloads (such as Adzuna search responses) and LLM-extracted skill mentions contain noisy formatting, partial compensation metadata, and inconsistent naming:
- Salaries may appear as min/max bounds, single bounds, hourly/daily/weekly/monthly/annual pay, employer-disclosed numbers, model-predicted estimates (`salary_is_predicted`), or missing values (`None`), often without explicit currency or period strings.
- Skill mentions extracted per posting contain casing differences (`SQL` vs. `sql`), punctuation/spacing variants (`Power BI` vs. `PowerBI` vs. `power-bi`), abbreviations (`k8s` vs. `Kubernetes`), and subtle traps where naive substring matching merges distinct technologies (`Java` vs. `JavaScript`, `React` vs. `React Native`).

Deterministic Python normalization (`NFR-02`, `TECH_STACK.md`) isolates all cleaning, unit conversion, alias mapping, and statistical aggregation from LLM synthesis so that every metric in `CompensationStats`, `NormalizedSkillFrequency`, and `TalentMarketBrief` is reproducible, traceable, and free of silent fabrication.

---

## 2. Salary Normalization Rules

### 2.1 Raw Salary Values and Source Preservation (Established)

Every cleaned posting enters analytics as a `PostingRecord` (`docs/DATA_CONTRACTS.md` §2C). Raw source fields must be preserved faithfully before any comparison calculation runs:

| Source / Contract Field | Preservation Rule | Prohibitions |
| --- | --- | --- |
| `salary_min: float \| None` | Store raw numeric lower bound (`>= 0` or `None`) exactly as parsed from the source record. | Never coerce `None` to `0.0`. Never synthesize missing min from max or market averages. |
| `salary_max: float \| None` | Store raw numeric upper bound (`>= salary_min` or `None`) exactly as parsed. | Never overwrite `salary_max` with a converted annual figure; keep normalized comparison figures in analytics outputs or derived helper records. |
| `salary_is_predicted: bool \| None` | Map Adzuna `"1"` / `True` -> `True`, `"0"` / `False` -> `False`, omitted / unrecognized -> `None`. | Never default missing classification to `False` (employer-disclosed). |
| `salary_currency: str \| None` | Populate only when explicitly stated in the posting payload (e.g., ISO-4217 code parsed from source). Otherwise `None`. | Never copy endpoint defaults into `salary_currency`. |
| `inferred_currency: str \| None` | Optional ISO-4217 currency inferred from the Adzuna country endpoint (e.g., `"in" -> "INR"`, `"us" -> "USD"`). | Never present `inferred_currency` as explicit employer-stated currency. |
| `salary_period: str` | Explicitly preserve known period or default to `"unknown"`. | Never silently default omitted period to `"annual"`. |

---

### 2.2 Currency Detection: Explicit vs. Inferred

Each salary-bearing record resolves an effective currency metadata tuple `(effective_currency, currency_provenance, currency_warning)` using a strict deterministic precedence order:

1. **Validate candidate currency codes (Format + Offline ISO-4217 Membership — Decision `D-02` Resolved):** Strip whitespace and uppercase. Verify both:
   - **Format check (`^[A-Z]{3}$`):** A 3-letter ASCII alphabetic regex validates **syntactic format only**, not real ISO-4217 membership (for example, `"XYZ"` or `"AAA"` passes the regex without representing an actual circulating currency).
   - **Membership check (Static Local ISO-4217 Allowlist — `D-02` Resolved):** Validate the uppercase 3-letter code against a **complete, verified, static ISO-4217 alphabetic currency-code allowlist** (`VERIFIED_ISO_CURRENCY_CODES`) maintained and versioned locally within the project (`ISO_4217_ALLOWLIST_VERSION` in `src/talent_scout/config/`, per `docs/TECH_STACK.md`). Currency validation operates **entirely offline** with **zero additional third-party dependencies** and **zero external API calls or exchange-rate lookups**. Any non-empty code failing format or static ISO-4217 allowlist membership validation is rejected as invalid rather than silently accepted.
2. **Explicit source currency takes strict precedence (`currency_provenance = "explicit"`):**
   - Whenever `PostingRecord.salary_currency` is present and valid, `effective_currency` **always** resolves to that explicit source currency (`currency_provenance = "explicit"`).
   - **Conflict detection:** If `PostingRecord.inferred_currency` is also present and valid and differs from `salary_currency` (for example, an employer explicitly posts `"EUR"` on the `"us"` endpoint where `inferred_currency="USD"`), explicit `"EUR"` is **retained** and a diagnostic warning is emitted (`RunNotes.data_limitations` / `currency_warning`), never silently overwritten or discarded.
   - If `PostingRecord.salary_currency` is present but malformed/invalid, emit a diagnostic warning and treat currency as unresolved (`effective_currency = None`, `currency_provenance = "unknown"`) rather than letting endpoint fallback mask corrupted source currency data.
3. **Endpoint-inferred currency is strictly a fallback (`currency_provenance = "inferred"`):**
   - Used **only** when `salary_currency is None` (or blank) AND `PostingRecord.inferred_currency` is a valid ISO-4217 code from the queried Adzuna country endpoint (e.g., `country="in"` -> `"INR"`, `country="us"` -> `"USD"`).
   - Must be documented in `CompensationStats.salary_basis_note` and `RunNotes.assumptions` (e.g., *"Currency inferred as INR from Adzuna India endpoint where source records omitted explicit currency codes."*).
4. **Unresolved currency (`effective_currency = None`, `currency_provenance = "unknown"`):**
   - Occurs if both `salary_currency` and `inferred_currency` are missing/invalid.
   - Excluded from currency-specific `median_salary`, `p25_salary`, and `p75_salary` aggregation, with exclusion counts and warnings logged in `RunNotes.data_limitations`.

**Strict FX Prohibition (Established):**
- Never invent exchange rates or silently convert between currencies (e.g., `USD` to `INR` or `EUR` to `GBP`) without an explicitly configured, approved, provenance-tagged FX source (`PRD` §16.5, Task 23 constraint).
- Because no FX service is implemented in the current stack (`TECH_STACK.md`), postings whose resolved `effective_currency` is missing or incompatible with `reporting_currency` must be **excluded** from `median_salary`, `p25_salary`, and `p75_salary` aggregation, and both the exclusion count and currency mismatches must be disclosed in `salary_basis_note` and `RunNotes.data_limitations`.

---

### 2.3 Salary Periods and Schema Alignment

Deterministic normalization classifies every posting's pay period into one of six mutually exclusive states:

| Canonical `salary_period` | Meaning / Recognition Criteria | Enters Period-Based Comparison? |
| --- | --- | --- |
| `"hourly"` | Explicitly tagged or parsed as per-hour compensation (`hr`, `hourly`, `per hour`, `/hr`). | Yes |
| `"daily"` | Explicitly tagged or parsed as per-day compensation (`day`, `daily`, `per day`, `/day`, `pd`). | Yes |
| `"weekly"` | Explicitly tagged or parsed as per-week compensation (`wk`, `weekly`, `per week`, `/wk`). | Yes |
| `"monthly"` | Explicitly tagged or parsed as per-month compensation (`mo`, `monthly`, `per month`, `pcm`). | Yes |
| `"annual"` | Explicitly tagged or parsed as per-year compensation (`yr`, `annual`, `annually`, `pa`, `per annum`, `lpa` after explicit scale parse if applicable). | Yes |
| `"unknown"` | Pay period omitted by source API, ambiguous, or unparseable. **Mandatory default.** | **No** (excluded from normalized period stats) |

> **Decision D-01 Alignment (`RESOLVED — User approved`):** Both `docs/DATA_CONTRACTS.md` (§2C `PostingRecord.salary_period`) and `docs/NORMALIZATION_RULES.md` (§2.3) standardize on the canonical six-value enum `Literal["hourly", "daily", "weekly", "monthly", "annual", "unknown"]` (using `"annual"` as the canonical literal, not `"yearly"`). `CompensationStats.salary_period` remains restricted to the normalized comparison period (`Literal["annual", "monthly", "hourly", "unknown"]`). Existing conversion multipliers (`monthly * 12`, `weekly * 52`, `daily * 260`, `hourly * 2080`) remain unchanged.

---

### 2.4 Converting to a Common Comparison Period (Proposed Multipliers)

Only postings with **known** `salary_period` (`!= "unknown"`) may be converted into a common comparison period (default target: `"annual"`, unless a user/request configuration explicitly selects `"monthly"` or `"hourly"` reporting).

#### Proposed Annualization Factors (Standard Full-Time Baseline)
Let $V_{\text{orig}}$ be the valid representative numeric salary in the posting's original period:

| Original `salary_period` | Annualization Formula ($V_{\text{annual}}$) | Basis Assumption | Status |
| --- | --- | --- | --- |
| `"annual"` | $V_{\text{orig}} \times 1$ | Direct annual value | Established |
| `"monthly"` | $V_{\text{orig}} \times 12$ | 12 months per year | Proposed |
| `"weekly"` | $V_{\text{orig}} \times 52$ | 52 weeks per year | Proposed |
| `"daily"` | $V_{\text{orig}} \times 260$ | 5 working days/week × 52 weeks | Proposed |
| `"hourly"` | $V_{\text{orig}} \times 2080$ | 40 hours/week × 52 weeks | Proposed |
| `"unknown"` | **Do not convert** (`None`) | Unknown period never guessed | Established |

If converting between non-annual target periods (e.g., target `"monthly"` or `"hourly"`), convert deterministically through annual equivalents using the exact inverse divisor ($\div 12$ for monthly, $\div 2080$ for hourly) **only** when the source period is known.

**Non-Conversion Rule for `"unknown"` Period:**
- Postings with `salary_period == "unknown"` **still count** toward `salary_available_count` (if numeric bounds are valid) and toward `disclosed_salary_count` / `predicted_salary_count` / `unknown_classification_salary_count` breakdown accounting as applicable, **but they must NOT be converted or included in `median_salary`, `p25_salary`, `p75_salary`, or verified employer-disclosed coverage (`CONFIDENCE_THRESHOLDS.md` §2B)**.
- Every excluded unknown-period record increments `CompensationStats.unknown_period_excluded_count` (`DATA_CONTRACTS.md` §2E).

---

### 2.5 Ranges, Bounds, and Midpoint Calculation (`D-05` — RESOLVED: User approved)

For a posting with raw `(salary_min, salary_max)`:

1. **Closed salary range — Both bounds present and valid (`salary_min > 0`, `salary_max > 0`, finite, and `salary_max >= salary_min`):**
   - Representative point value = midpoint:
     $$V_{\text{orig}} = \frac{\text{salary\_min} + \text{salary\_max}}{2.0}$$
   - If `salary_min == salary_max` (single fixed figure represented as equal closed bounds), midpoint equals `salary_min`.
   - Eligible for primary compensation statistics (`median_salary`, `p25_salary`, `p75_salary`, IQR) if disclosed, known-period, and currency-compatible (`D-05`).
2. **Single bound present (`salary_min > 0` and `salary_max is None`, or `salary_min is None` and `salary_max > 0`) — Excluded from Primary Stats (`D-05`):**
   - **Approved Policy (`D-05 — RESOLVED: User approved`):** Primary compensation statistics (`median_salary`, `p25_salary`, `p75_salary`, and IQR) require **closed salary ranges only** (`both salary_min and salary_max present and valid`).
   - **Retention vs. Statistical Inclusion Distinction:** Incomplete single-bound records (as well as records with neither bound) are **retained faithfully inside the posting dataset** (`PostingRecord` in `raw_postings`, `deduped_postings`, and `filtered_postings`) and preserved for demand/skill/audit inspection, **must never have the missing bound fabricated**, and **must never be used as a point estimate** in `median_salary`, `p25_salary`, `p75_salary`, or IQR calculations.
   - Track the excluded single-bound record count explicitly (`single_bound_excluded_count`) and disclose it in `RunNotes.data_limitations` and `CompensationStats.salary_basis_note`.
3. **Missing, non-numeric, non-finite, zero, negative, or inverted bounds:**
   - **Missing (`salary_min is None and salary_max is None`):** treated as **no salary data** (`salary_available = False`). Never treated as `0`. Retained in `PostingRecord` dataset (`disclosure_pct` denominator includes the posting), excluded from all salary statistics.
   - **Non-numeric or boolean inputs:** reject `bool` (`True`/`False`, which subclass `int` in Python), strings, lists, or arbitrary objects; treat as invalid (`salary_available = False`) and emit a diagnostic warning rather than failing or coercing.
   - **Non-finite floats (`NaN`, `+inf`, `-inf`):** explicitly validate with `math.isfinite()` (Python comparisons such as `nan <= 0` return `False`, so an explicit finiteness check is mandatory). Reject any bound that is `NaN`, `+inf`, or `-inf`, set `salary_available = False`, and emit a diagnostic warning.
   - **Zero or negative (`min <= 0` when present, or `max <= 0` when present):** invalid compensation placeholder (many boards emit `0` for "unspecified"). Exclude from all salary counts and statistics, set `salary_available = False`, and append a diagnostic note in `RunNotes.data_limitations`.
   - **Inverted range (`salary_max < salary_min` when both valid bounds exist):** reject/exclude from all numeric salary analytics (`salary_available = False`), flag in `RunNotes.data_limitations`, and never swap bounds silently.
   - **Guaranteed isolation:** Records failing any of the checks above must **never** enter `salary_available_count`, `disclosed_salary_count`, `predicted_salary_count`, `median_salary`, `p25_salary`, or `p75_salary`.

---

### 2.6 Disclosed vs. Predicted vs. Unknown Classification (Established)

Every posting with valid numeric salary data (`salary_available = True`) belongs to **one and only one** provenance partition (`CONFIDENCE_THRESHOLDS.md` §2B, `DATA_CONTRACTS.md` §2E):

| Partition | Condition on `PostingRecord` | Meaning | Enters `disclosed_salary_count`? | Enters Verified Confidence Coverage? |
| --- | --- | --- | --- | --- |
| **Employer-Disclosed** | `salary_available and salary_is_predicted is False` | Employer explicitly provided salary on posting. | Yes (`disclosed_salary_count += 1`) | Yes, **if and only if** `salary_period != "unknown"` and currency is compatible. |
| **Predicted** | `salary_available and salary_is_predicted is True` | Adzuna (or model) estimated salary (`salary_is_predicted="1"`). | No (`predicted_salary_count += 1`) | **Never.** |
| **Unknown Classification** | `salary_available and salary_is_predicted is None` | Salary number present, but disclosed vs. predicted status missing/unrecognized. | No (`unknown_classification_salary_count += 1`) | **Never.** |

**Strict Integrity Safeguard:**
- Source-provided employer salary (`salary_is_predicted is False`) and predicted/inferred estimates (`salary_is_predicted is True`) must never be collapsed into a single undifferentiated "disclosed" metric.
- `disclosure_pct` and `predicted_share_pct` (`DATA_CONTRACTS.md` §2E) use total analysed postings (`total_postings_analysed = len(filtered_postings)`) as denominator:
  $$\text{disclosure\_pct} = \begin{cases} 0.0 & \text{if } N = 0 \\ \dfrac{\text{disclosed\_salary\_count}}{N} \times 100.0 & \text{otherwise} \end{cases}$$
  $$\text{predicted\_share\_pct} = \begin{cases} 0.0 & \text{if } N = 0 \\ \dfrac{\text{predicted\_salary\_count}}{N} \times 100.0 & \text{otherwise} \end{cases}$$

---

### 2.7 Aggregation Rules & Interaction with Confidence Scoring

#### Eligible Sample for `median_salary`, `p25_salary`, and `p75_salary` (`D-05`, `D-10` — RESOLVED: User approved)
A posting contributes its normalized value $V_{\text{norm}}$ to primary compensation statistics (`median_salary`, `p25_salary`, `p75_salary`, IQR) when **all** eligibility checks pass:
1. Valid **closed salary range** (`salary_min` and `salary_max` both present, finite, `> 0`, and `salary_max >= salary_min` per **`D-05` Resolved** — single-bound and no-bound records are preserved in the posting dataset but excluded from primary compensation math).
2. Known salary period (`salary_period != "unknown"`).
3. Compatible effective currency matching `reporting_currency` (no unverified FX conversion).
4. **Strict Disclosed-Only Policy (`D-10` — RESOLVED: User approved):**
   - Primary `median_salary`, `p25_salary`, `p75_salary`, and IQR **must be computed exclusively from verified employer-disclosed salaries (`salary_is_predicted is False`)** satisfying `D-05` and period/currency validation.
   - **Predicted salaries (`salary_is_predicted is True`) remain permanently excluded from primary compensation statistics** (`median_salary`, `p25_salary`, `p75_salary`, IQR) and **must never** be pooled with employer-disclosed salaries into a single compensation distribution. If `verified_disclosed_eligible_count == 0` (even when `predicted_salary_count > 0`, as in predicted-heavy markets), `median_salary`, `p25_salary`, and `p75_salary` remain `None`, `CompensationStats.salary_basis_note` reports `0` verified closed-range disclosed salaries with explicit audit counts, and confidence remains `LOW`.
   - Predicted salary counts (`predicted_salary_count`) and shares (`predicted_share_pct`) are retained and reported separately for auditing; any future optional display of predicted salary figures must preserve explicit separation and clear `"ADZUNA PREDICTED ESTIMATE"` labelling.

#### Percentile Calculation Method (`D-06` — RESOLVED: User approved: Pure-Python Linear Interpolation)
For sorted eligible values $[x_0, x_1, \dots, x_{n-1}]$ computed purely in Python (`math.floor` / `math.ceil`, **no NumPy or Pandas added solely for percentiles**):
- **$n = 0$ (empty sample):** `median_salary = p25_salary = p75_salary = None`.
- **$n = 1$ (single eligible record):** `median_salary = p25_salary = p75_salary = x_0` (boundary case; single-sample caveat noted and confidence stays `LOW`).
- **$n \ge 2$ (including small samples, odd/even $n$, and duplicate values):** Deterministic `R-7` linear interpolation for percentile $p \in [0.0, 100.0]$:
  $$\text{pos} = (n - 1) \cdot \frac{p}{100.0}, \quad \text{lo} = \lfloor \text{pos} \rfloor, \quad \text{hi} = \lceil \text{pos} \rceil$$
  $$\text{percentile}(x, p) = x_{\text{lo}} + (\text{pos} - \text{lo}) \cdot (x_{\text{hi}} - x_{\text{lo}})$$
  - Boundary percentiles (`p = 0.0` -> `x_0`, `p = 100.0` -> `x_{n-1}`), `P25` (`p = 25.0`), `Median` (`p = 50.0`), and `P75` (`p = 75.0`) satisfy $x_0 \le P25 \le \text{Median} \le P75 \le x_{n-1}$ deterministically, including when duplicate values are present.

#### Interaction with `CONFIDENCE_THRESHOLDS.md`
Compensation normalization directly supplies the exact counters used by `CONFIDENCE_THRESHOLDS.md`:
1. **`signal_bearing_count` (verified compensation coverage numerator):** Count of analysed postings with valid numeric salary, `salary_is_predicted is False`, `salary_period != "unknown"`, and compatible currency. Disclosed salaries whose `salary_period == "unknown"` remain in `salary_available_count` and `disclosed_salary_count` breakdown accounting as documented in `DATA_CONTRACTS.md`, **but do not count in `signal_bearing_count`** (`CONFIDENCE_THRESHOLDS.md` §2B, §5).
2. **`salary_available_count`:** Total analysed postings with valid numeric salary regardless of prediction status or pay period.
3. **Predicted-heavy cap (`CONFIDENCE_THRESHOLDS.md` §4.5):**
   $$\frac{\text{predicted\_salary\_count} + \text{unknown\_classification\_salary\_count}}{\text{salary\_available\_count}} > 0.25 \implies \text{Compensation confidence capped at }\texttt{MEDIUM}$$
4. **Zero/non-positive median safeguard (`CONFIDENCE_THRESHOLDS.md` §2C):** If `median_salary is None` or `median_salary <= 0`, salary consistency evaluates to `"weak"` (never `"strong"`).

---

## 3. Skill Normalization Rules

### 3.1 Preserving Raw Mentions and Traceability (Established)

Skill extraction produces one `PostingSkillExtraction` record per analysed posting (`posting_id`, `raw_skills: list[str]`, `extraction_status`, `extraction_warning`). During normalization:
- **Raw mentions are never overwritten or deleted** inside `PostingSkillExtraction.raw_skills`.
- Every canonical merge is recorded in `AgentState.skill_variant_merges: dict[str, list[str]]` and surfaced in `NormalizedSkillFrequency.merged_variants` (`DATA_CONTRACTS.md` §2E, `PRD` §5D).
- Normalization supports auditability: a CSM inspecting `"Power BI (18 postings)"` can trace exactly which raw variants (e.g., `["PowerBI", "power-bi", "MS Power BI"]`) contributed to that canonical entry.

---

### 3.2 Text Canonicalization Pipeline (Proposed Deterministic Sequence)

Before dictionary lookup, each raw string `raw_skill` passes through a deterministic cleaning pipeline that **preserves technology-meaningful symbols** (`+`, `#`, `.`):

1. **Trim & Collapse Whitespace:** Strip leading/trailing whitespace, zero-width characters, and collapse internal multi-spaces/tabs (`"  Power   BI  "` -> `"Power BI"`).
2. **Trailing/Leading Punctuation Cleanup (Safe Symbols Protected):** Strip outer brackets, trailing commas, periods, bullets, or semicolons (`"(Python)," -> "Python"`, `"SQL." -> "SQL"`), **without** stripping meaningful suffixes/prefixes (`C++`, `C#`, `F#`, `.NET`, `Node.js`, `Vue.js`, `ASP.NET`).
3. **Parenthetical Abbreviation Splitting / Normalization (Proposed):**
   - Recognize explicit parenthetical pairs only when matching safe patterns, e.g., `"Structured Query Language (SQL)"` -> alias lookup `"structured query language (sql)"` -> `"SQL"`. Avoid blindly splitting arbitrary parenthetical version/product notes unless listed in the alias rules.
4. **Two-Tier Deterministic Lookup Key Generation:**
   - First produce an exact lowercased trimmed lookup key (`exact_key = cleaned.lower()`).
   - Second, **only when the token is not symbol-protected** (does not contain `+` or `#`, does not begin with `.`, and is longer than 1 character—protecting `C`, `C++`, `C#`, `F#`, `.NET`, `R`), produce a separator-folded key (`folded_key`) collapsing spaces, `-`, `_`, and `.` (e.g., `"Power-BI"` / `"power_bi"` -> `"powerbi"`, `"Node-JS"` -> `"nodejs"`, `"Scikit_Learn"` -> `"scikitlearn"`).
5. **Exact & Folded Lookup Precedence (Ambiguity & Soft-Skill Protection First):**
   - Check ambiguity quarantine in **both** `exact_key` (`AMBIGUOUS_SKILL_TOKENS`) and `folded_key` (`FOLDED_AMBIGUOUS_TOKENS`) first so separator variants of ambiguous terms (e.g., `"T-F"`, `"P.G."`) never bypass quarantine or resolve as technical aliases.
   - Check soft-skill aliases in **both** `exact_key` (`GENERIC_SOFT_SKILL_ALIASES`) and `folded_key` (`FOLDED_SOFT_SKILL_ALIASES`) second so separator variants (e.g., `"stakeholder-comms"`, `"problem_solving"`) route cleanly to `soft_skills` and never fall through to technical ranking.
   - Check `EXACT_SKILL_ALIASES` using `exact_key`.
   - Check curated `FOLDED_SKILL_ALIASES` using `folded_key` strictly against verified unambiguous variants (e.g., `"powerbi"` -> `"Power BI"`, `"scikitlearn"` -> `"scikit-learn"`, `"nodejs"` -> `"Node.js"`). Never perform arbitrary fuzzy edit-distance merging.

---

### 3.3 Exact Alias Matching vs. Cautious Semantic Matching

| Strategy | Allowed Usage | Policy & Safeguard |
| --- | --- | --- |
| **Exact Curated Alias Matching (Mandatory Primary)** | Primary mechanism (`SQL`, `sql`, `Structured Query Language` -> `"SQL"`; `k8s` -> `"Kubernetes"`; `py` / `python3` -> `"Python"`). | Deterministic dictionary lookup (`O(1)`), zero hallucination risk, explicit audit trail in `merged_variants`. |
| **Cautious Semantic / LLM-Assisted Mapping (Restricted Optional)** | **Not enabled by default** in baseline deterministic analytics. If ever invoked on unrecognized long-tail terms, must be explicitly logged and restricted to reviewed high-similarity pairs. | Never allow unconstrained LLM merging at report-generation time, because LLM synonym guessing risks merging distinct tools (e.g., `SQL` with `NoSQL`, or `React` with `React Native`) and violates deterministic reproducibility (`NFR-02`). |

---

### 3.4 Abbreviations, Alternate Spellings, and Version Handling

1. **Unambiguous Abbreviations & Alternate Spellings:**
   - Standardize established industry synonyms via curated alias dictionaries (`EXACT_SKILL_ALIASES` / `FOLDED_SKILL_ALIASES`):
     - `"k8s"` -> `"Kubernetes"`
     - `"postgres"`, `"postgresql"` -> `"PostgreSQL"` (`"pg"` excluded as ambiguous; see Section 3.6)
     - `"powerbi"`, `"power-bi"`, `"power_bi"`, `"ms power bi"` -> `"Power BI"`
     - `"excel"`, `"ms excel"`, `"microsoft excel"` -> `"Microsoft Excel"`
     - `"aws"`, `"amazon web services"` -> `"AWS"`
     - `"gcp"`, `"google cloud"`, `"google cloud platform"` -> `"Google Cloud Platform"`
     - `"azure"`, `"microsoft azure"`, `"ms azure"` -> `"Microsoft Azure"`
     - `"golang"`, `"go lang"` -> `"Go"` (while bare `"go"` is quarantined as ambiguous unless explicitly disambiguated; see Section 3.6)
     - `"ci/cd"`, `"cicd"`, `"ci-cd"` -> `"CI/CD"`
     - `"genai"`, `"gen ai"`, `"generative ai"` -> `"Generative AI"`
     - `"llm"`, `"llms"`, `"large language models"` -> `"Large Language Models"`
     - `"scikit learn"`, `"scikitlearn"`, `"sklearn"` -> `"scikit-learn"`
     - `"reactjs"`, `"react.js"`, `"react js"` -> `"React"`
     - `"nodejs"`, `"node.js"`, `"node js"` -> `"Node.js"`
   - **Ambiguity exclusion rule:** Abbreviations with multiple competing industry meanings (`"tf"` = Terraform vs. TensorFlow; `"ts"` = TypeScript vs. Time Series; `"pm"` = Product vs. Project vs. Program Management; `"pg"` = PostgreSQL vs. non-technical acronyms; bare `"go"` = English verb vs. Go language) **must NOT** be added to `EXACT_SKILL_ALIASES`. They remain in `AMBIGUOUS_SKILL_TOKENS` until context-aware extraction resolves them.

2. **Technology Version Handling (Proposed):**
   - **Patch/minor language versions collapse to base language:** `"Python 3"`, `"Python 3.11"` -> `"Python"`; `"Java 17"`, `"Java 8"` -> `"Java"` (recorded in `merged_variants`).
   - **Semantically distinct generational or platform technologies stay separate:**
     - `"AngularJS"` (1.x) != `"Angular"` (2+) — keep separate unless explicit domain rule merges them.
     - `"Python 2"` (legacy migration signal) vs. `"Python 3"` -> keep `"Python 2"` separate if explicitly contrasted, or track in `merged_variants` note.
     - `"SQL Server"` != `"SQL"` (product vs. query language).
     - `".NET Framework"` vs. `".NET Core"` -> may normalize to `".NET"` only if curated rule chooses family roll-up; otherwise keep explicit product names distinct.

---

### 3.5 Strict Anti-False-Merge Guardrails (Mandatory)

Substring containment and naive stemmers cause severe technical errors. The following pairs must **never** be merged:

| Pair A | Pair B | Reason Kept Distinct |
| --- | --- | --- |
| `Java` | `JavaScript` | Completely distinct languages despite shared `"java"` prefix. |
| `React` | `React Native` | Web UI library vs. mobile cross-platform framework. |
| `C` | `C++` / `C#` | Distinct languages; symbol stripping (`+`, `#`) is strictly forbidden. |
| `C++` | `C#` | Systems language vs. .NET managed language. |
| `SQL` | `PostgreSQL` / `MySQL` / `SQL Server` / `Oracle SQL` / `NoSQL` | Generic query skill vs. specific RDBMS/non-relational engines (`NoSQL` is semantically opposite). |
| `TypeScript` | `JavaScript` | Distinct type-safe superset; frequently tracked separately in hiring requirements. |
| `Apache Spark` | `PySpark` | Keep distinct unless explicitly requested; Python Spark binding signals Python ecosystem stack. |
| `Kubernetes` | `Docker` | Container orchestration vs. container runtime/packaging. |
| `Machine Learning` | `Deep Learning` | Broad ML vs. neural-network specialization. |
| `Data Analytics` | `Data Engineering` | Distinct roles/skill clusters; generic category phrases handled carefully. |
| `AWS` | `Azure` / `Google Cloud Platform` | Competing cloud providers; never collapse into generic `"Cloud"`. |
| `Git` | `GitHub` / `GitLab` | Version control tool vs. hosted DevOps platforms (unless explicit platform policy states otherwise). |
| `R` | `React` / `Ruby` / `Rust` | Single-letter language `"R"` must only match whole-token/exact boundaries, never substrings. |

---

### 3.6 Ambiguous, Generic, or Unrecognized Skill Mentions (Proposed)

Real postings frequently yield vague or overloaded phrases from LLM extraction:

1. **Ambiguous Short Acronyms (e.g., `"TF"`, `"TS"`, `"PM"`, `"PG"`, bare `"Go"`):**
   - **Quarantine ambiguous tokens:** Never guess between competing meanings (`"tf"` -> Terraform vs. TensorFlow; `"ts"` -> TypeScript vs. Time Series; `"pm"` -> Product vs. Project vs. Program Management; `"pg"` -> PostgreSQL vs. non-tech; bare `"go"` -> verb vs. Go language). Quarantine the token from primary canonical counts (`canonical = None`) and record an explicit diagnostic entry in `skill_extraction_warnings` / `RunNotes.data_limitations`.
   - **Unambiguous technical acronyms (`"ML"`, `"AI"`, `"BI"`, `"NLP"`, `"ETL"`):** Curate explicit canonical expansions (`"ML"` -> `"Machine Learning"`, `"NLP"` -> `"Natural Language Processing"`, `"ETL"` -> `"ETL"`, `"BI"` -> `"Business Intelligence"`, `"AI"` -> `"Artificial Intelligence"`), preserving variants in `merged_variants`. Note that `"AI"` and `"BI"` should be monitored during evaluation and moved to `AMBIGUOUS_SKILL_TOKENS` via a version bump if non-technical roles trigger false positives.
2. **Generic Soft Skills Must Stay Separate From Technical Skills (`Decision D-03 Resolved — Option A`):**
   - Curate non-technical generic phrases (`"communication"`, `"communication skills"`, `"comms"`, `"stakeholder comms"`, `"teamwork"`, `"problem solving"`, `"analytical skills"`, `"time management"`, `"leadership"`) in `GENERIC_SOFT_SKILL_ALIASES`.
   - **Established Separation Rule (`D-03 Option A`):** Generic soft skills **must NOT** be mixed into the primary `NormalizedSkillFrequency` technical ranking (`skills`), because high-frequency generic boilerplate (e.g., `"communication"` appearing in 90% of postings) would crowd out role-defining technical tools in Section `D` and Section `F`.
   - **Persisted Contract & State Destinations (`D-03` Aligned):** Per approved **Decision D-03 (Option A)**, separated soft skills persist into `AgentState.normalized_soft_skill_counts` (`docs/STATE_SCHEMA.md` §2.7) and optional `TalentMarketBrief.soft_skills: list[NormalizedSkillFrequency] = []` (`docs/DATA_CONTRACTS.md` §2F). Both use `NormalizedSkillFrequency` (`<= 1` count per posting) while remaining strictly disjoint from technical skill rankings.
3. **Unrecognized Long-Tail Skills:**
   - Clean whitespace and trailing punctuation, preserve original cleaned casing on unrecognized technical names/acronyms (`"LangGraph"`, `"Snowflake"`), keep `canonical_name` self-mapped, and record `merged_variants = [raw_variant(s)]` so legitimate emerging tools are neither dropped nor silently corrupted.

---

### 3.7 Counting Across Unique Postings & Mapping Versioning (`FR-15`)

#### Once-Per-Posting Counting Guarantee (Established)
A posting mentioning `"Python"`, `"python3"`, and `"py"` must increment `"Python"` **at most once**:

$$\text{posting\_count}(s) = \left|\left\{ p \in \text{filtered\_postings} \;\middle|\; s \in \text{CanonicalSkillSet}(p) \right\}\right|$$

$$\text{posting\_share\_pct}(s) = \begin{cases} 0.0 & \text{if } |\text{filtered\_postings}| = 0 \\ \dfrac{\text{posting\_count}(s)}{|\text{filtered\_postings}|} \times 100.0 & \text{otherwise} \end{cases}$$

- **Strict invariant:** For every normalized skill $s$, $0 \le \text{posting\_count}(s) \le |\text{filtered\_postings}|$ and $0.0 \le \text{posting\_share\_pct}(s) \le 100.0$.
- **Duplicate `posting_id` extraction policy (Proposed Pre-Merge):** Upstream `PostingSkillExtraction` guarantees a 1:1 record per `posting_id` (`DATA_CONTRACTS.md` §2D, `STATE_SCHEMA.md` §4.2). If duplicate `posting_id` entries nonetheless reach `count_normalized_skills()`, they are **union-merged by `posting_id` prior to per-posting classification and counting** (never silently dropped via first-wins, and never double-counted), with one diagnostic warning emitted per duplicated `posting_id`. Identical checkpoint replays remain strictly idempotent, while complementary duplicate chunks preserve all newly discovered mentions at `<= 1` count per posting.
- **Interpretive constraint (`HIRING_OUTLOOK_RULES.md` §2):** `posting_count` measures **employer demand frequency** across analysed job advertisements. High frequency indicates common demand; low frequency in postings does **not** by itself prove candidate supply scarcity.

#### Deterministic Versioning Policy (Proposed)
To ensure adding or modifying an alias never silently alters historical runs or confuses comparisons across briefs:
- Maintain one canonical semantic version identifier: `SKILL_ALIAS_MAP_VERSION = "1.0.0-proposed"` (promoted to `"1.0.0"` on implementation freeze).
- **Deterministic SemVer Bump Rules:**
  - **MAJOR (`X.0.0`):** Any breaking taxonomy change (renaming a canonical skill, splitting a previously merged canonical name, or moving an existing `EXACT_SKILL_ALIASES` key into `AMBIGUOUS_SKILL_TOKENS` / `GENERIC_SOFT_SKILL_ALIASES`).
  - **MINOR (`1.Y.0`):** Backwards-compatible additions (adding a new canonical skill or adding an unambiguous alias to an existing canonical entry).
  - **PATCH (`1.0.Z`):** Non-semantic changes (warning text updates, ordering, or test metadata).
- **Pairwise Dictionary Disjointness Invariant (Literal + Separator-Folded):** `EXACT_SKILL_ALIASES` holds spaced/hyphenated/symbol-protected exact forms, while `FOLDED_SKILL_ALIASES` holds strictly disjoint separator-collapsed forms (so no key appears in more than one dictionary). At module load time, verify **pairwise literal disjointness across all six pairs among all four dictionaries** (`EXACT_SKILL_ALIASES`, `FOLDED_SKILL_ALIASES`, `AMBIGUOUS_SKILL_TOKENS`, `GENERIC_SOFT_SKILL_ALIASES`), verify **separator-folded disjointness** against ambiguous and soft-skill dictionaries, verify canonical targets agree whenever an exact alias folds into `FOLDED_SKILL_ALIASES`, and confirm every `FOLDED_SKILL_ALIASES` key is already in canonical folded form. This prevents cross-tier ambiguity and guarantees ambiguous or soft-skill tokens can never accidentally leak into `FOLDED_SKILL_ALIASES`.
- **Provenance Logging:** Record `SKILL_ALIAS_MAP_VERSION` (and optionally a deterministic SHA-256 prefix of sorted alias rules in implementation) inside `RunNotes.assumptions` (e.g., `"Skill normalization applied alias map v1.0.0-proposed"`).
- Store alias rules in declarative data rather than scattered `if/elif` branches so extensions remain auditable and regression-tested.

---

## 4. Practical Examples and Edge-Case Tables

### 4.1 Salary Normalization Examples

| Scenario | Raw Input (`salary_min`, `salary_max`, `salary_period`, `salary_is_predicted`, `salary_currency`, `inferred_currency`) | Normalized Outcome | Rationale / Rule Applied |
| --- | --- | --- | --- |
| **1. Annual salary range (disclosed, explicit currency)** | `(1200000, 1800000, "annual", False, "INR", "INR")` | Valid disclosed annual midpoint `1,500,000 INR`; `disclosed_salary_count += 1`; enters verified coverage & median/IQR. | Known period (`annual * 1`), explicit currency, `salary_is_predicted=False`. |
| **2. Monthly salary range (disclosed, inferred currency)** | `(80000, 100000, "monthly", False, None, "INR")` | Midpoint `90,000/mo` -> annualized `1,080,000 INR` (`* 12`); `currency_provenance="inferred"`; enters verified stats with inferred-currency assumption note. | Known period (`monthly * 12`), explicit `False` disclosure, inferred currency logged transparently. |
| **3. Hourly / Daily / Weekly rate conversion** | `(50.0, 60.0, "hourly", False, "USD", "USD")`; `(400, 400, "daily", False, "GBP", "GBP")`; `(1500, 1800, "weekly", False, "USD", "USD")` | Hourly midpoint `55 * 2080 = 114,400 USD/yr`; Daily `400 * 260 = 104,000 GBP/yr`; Weekly `1650 * 52 = 85,800 USD/yr`. | Converted deterministically via proposed standard full-time factors; `GBP` excluded if brief `reporting_currency="USD"`. |
| **3b. Single-bound disclosed salary (`D-05` exclusion)** | `(1000000, None, "annual", False, "INR", "INR")` or `(None, 120000, "monthly", False, "USD", "USD")` | Posting preserved in `PostingRecord` dataset; `has_closed_range=False` (`single_bound_excluded_count += 1`); **excluded** from `median_salary`/`p25`/`p75`/IQR without fabricating missing bound or estimating point value. | Approved `D-05` policy requires closed ranges (`min` and `max` both present and valid) for primary stats. |
| **4. Missing salary (`None`, `None`)** | `(None, None, "unknown", None, None, "INR")` | `salary_available = False`; excluded from all salary counts and median/IQR; **never** treated as `0`. | `disclosure_pct` denominator still includes this posting; `CONFIDENCE_THRESHOLDS` coverage decreases accordingly. |
| **5. Zero, `NaN`, `inf`, non-numeric, `bool`, or inverted salary** | `(0.0, 0.0, "annual", False, "USD", "USD")`, `(float("nan"), 120000, ...)`, `(float("inf"), ...)`, `(True, ...)`, or `(90000, 70000, ...)` | Rejected (`salary_available = False`); excluded from `salary_available_count`, `disclosed_salary_count`, `median_salary`, `p25_salary`, `p75_salary`; diagnostic warning added to `RunNotes.data_limitations`. | `math.isfinite()` + numeric/non-bool + range validation guarantees corrupted numbers never reach stats. |
| **6. Ambiguous / Unknown salary period (even if disclosed)** | `(100000, 120000, "unknown", False, None, "INR")` | `salary_available_count += 1`, `disclosed_salary_count += 1`, `unknown_period_excluded_count += 1`; **excluded** from annual comparison, median/IQR, and verified confidence `signal_bearing_count`. | Could be monthly or annual; assuming annual would silently corrupt stats (`CONFIDENCE_THRESHOLDS.md` §5). |
| **7. Predicted salary (Adzuna estimate)** | `(95000, 95000, "annual", True, None, "USD")` | `salary_available_count += 1`, `predicted_salary_count += 1`; **excluded** from `disclosed_salary_count`, `median_salary`/`p25`/`p75`, and verified coverage; enters predicted-heavy ratio `(predicted + unknown) / salary_available > 0.25`. | Predicted estimates must never inflate verified employer disclosure or enter disclosed-only primary salary stats (`Austin` probe safeguard). |
| **8. Unknown prediction classification** | `(110000, 130000, "annual", None, "USD", "USD")` | `salary_available_count += 1`, `unknown_classification_salary_count += 1`; **excluded** from `disclosed_salary_count`, `median_salary`/`p25`/`p75`, and verified coverage; counts toward predicted-heavy risk ratio. | Missing `salary_is_predicted` never defaults to disclosed. |
| **9. Conflicting explicit vs. inferred currency** | `(70000, 85000, "annual", False, "EUR", "USD")` in a `"USD"` brief | Explicit `"EUR"` wins (`currency_provenance="explicit"`); diagnostic `currency_warning` emitted; excluded from `"USD"` `median_salary`/`p25`/`p75` without FX conversion (`salary_basis_note` + `RunNotes.data_limitations`). | Explicit currency takes precedence over endpoint fallback; conflict triggers warning; unsupported FX conversion is forbidden. |

### 4.2 Skill Normalization Examples

| Scenario | Posting ID(s) | Raw Extracted Mentions | Canonical Output & Counts | Rationale / Safeguard Applied |
| --- | --- | --- | --- | --- |
| **1. Duplicate skill aliases within one posting** | `P-101` | `["PowerBI", "power-bi", "MS Power BI", "SQL", "sql"]` | `P-101` canonical set = `{"Power BI", "SQL"}` -> `Power BI: 1`, `SQL: 1`; `merged_variants["Power BI"] = ["MS Power BI", "PowerBI", "power-bi"]`. | Per-posting `set` deduplication enforces `FR-15` (`<= 1` count per posting). |
| **2. Same skill across multiple postings** | `P-101`, `P-102`, `P-103` (total `3` analysed) | `P-101`: `["python3", "SQL"]`; `P-102`: `["Python", "Tableau"]`; `P-103`: `["py", "Python 3.11"]` | `Python: 3 (100.0%)`, `SQL: 1 (33.3%)`, `Tableau: 1 (33.3%)`; `merged_variants["Python"] = ["Python", "Python 3.11", "py", "python3"]`. | All postings collapsed variants cleanly before cross-posting counting. |
| **3. Similar but distinct technologies** | `P-201`, `P-202` | `P-201`: `["Java", "JavaScript", "C", "C++"]`; `P-202`: `["React", "React Native", "SQL", "PostgreSQL"]` | All 8 stay distinct: `Java`, `JavaScript`, `C`, `C++`, `React`, `React Native`, `SQL`, `PostgreSQL`. | Anti-false-merge rules + symbol preservation prevent conflating distinct languages/frameworks/engines. |
| **4. Ambiguous acronym, soft skill & long-tail mention** | `P-301` | `["TF", "TS", "BI", "LangGraph", "stakeholder comms"]` | Primary technical: `Business Intelligence: 1`, `LangGraph: 1`. Separate `soft_skills`: `Communication: 1` (`["stakeholder comms"]`). `"TF"` and `"TS"` quarantined with explicit entries in `warnings`. | Ambiguous terms are never guessed; generic soft skills stay separate from technical skill demand; long-tail casing is preserved. |

---

## 5. Implementation-Ready Deterministic Pseudocode

The pseudocode below reflects the contracts in `docs/DATA_CONTRACTS.md` and `docs/CONFIDENCE_THRESHOLDS.md` (`Draft` baseline for Task 27/28 implementation). Note that `aggregate_compensation` populates all fields of `CompensationStats` (`docs/DATA_CONTRACTS.md` §2E) alongside explicit confidence inputs (`verified_signal_bearing_count`, `warnings`, and `assumptions`).

```python
from dataclasses import dataclass, field
import math
import re
from typing import Iterable, Literal, Optional


SalaryPeriod = Literal["hourly", "daily", "weekly", "monthly", "annual", "unknown"]
TargetPeriod = Literal["annual", "monthly", "hourly"]

ANNUALIZATION_MULTIPLIERS: dict[str, float] = {
    "annual": 1.0,
    "monthly": 12.0,
    "weekly": 52.0,
    "daily": 260.0,
    "hourly": 2080.0,
}

# Mapping used when converting from annual comparison basis to requested reporting period
TARGET_PERIOD_DIVISORS: dict[str, float] = {
    "annual": 1.0,
    "monthly": 12.0,
    "hourly": 2080.0,
}

SKILL_ALIAS_MAP_VERSION = "1.0.0-proposed"

EXACT_SKILL_ALIASES: dict[str, str] = {
    "sql": "SQL",
    "structured query language": "SQL",
    "structured query language (sql)": "SQL",
    "python": "Python",
    "py": "Python",
    "python3": "Python",
    "python 3": "Python",
    "power bi": "Power BI",
    "ms power bi": "Power BI",
    "power-bi": "Power BI",
    "power_bi": "Power BI",
    "node.js": "Node.js",
    "node js": "Node.js",
    "vue.js": "Vue.js",
    ".net": ".NET",
    "dotnet": ".NET",
    "k8s": "Kubernetes",
    "kubernetes": "Kubernetes",
    "postgres": "PostgreSQL",
    "postgresql": "PostgreSQL",
    "aws": "AWS",
    "amazon web services": "AWS",
    "gcp": "Google Cloud Platform",
    "google cloud": "Google Cloud Platform",
    "google cloud platform": "Google Cloud Platform",
    "azure": "Microsoft Azure",
    "microsoft azure": "Microsoft Azure",
    "ms azure": "Microsoft Azure",
    "excel": "Microsoft Excel",
    "ms excel": "Microsoft Excel",
    "microsoft excel": "Microsoft Excel",
    "react.js": "React",
    "react js": "React",
    "react": "React",
    "react native": "React Native",
    "java": "Java",
    "javascript": "JavaScript",
    "js": "JavaScript",
    "typescript": "TypeScript",
    "c": "C",
    "c++": "C++",
    "c#": "C#",
    "f#": "F#",
    "golang": "Go",
    "go lang": "Go",
    "scikit-learn": "scikit-learn",
    "scikit learn": "scikit-learn",
    "sklearn": "scikit-learn",
    "ci/cd": "CI/CD",
    "ci-cd": "CI/CD",
    "bi": "Business Intelligence",
    "business intelligence": "Business Intelligence",
    "ml": "Machine Learning",
    "machine learning": "Machine Learning",
    "nlp": "Natural Language Processing",
    "natural language processing": "Natural Language Processing",
    "ai": "Artificial Intelligence",
    "artificial intelligence": "Artificial Intelligence",
    "genai": "Generative AI",
    "gen ai": "Generative AI",
    "generative ai": "Generative AI",
    "llm": "Large Language Models",
    "llms": "Large Language Models",
    "large language models": "Large Language Models",
}

# Secondary separator-folded lookup (strictly disjoint from EXACT_SKILL_ALIASES)
FOLDED_SKILL_ALIASES: dict[str, str] = {
    "powerbi": "Power BI",
    "mspowerbi": "Power BI",
    "nodejs": "Node.js",
    "vuejs": "Vue.js",
    "reactjs": "React",
    "reactnative": "React Native",
    "scikitlearn": "scikit-learn",
    "cicd": "CI/CD",
    "generativeai": "Generative AI",
}

# Ambiguous short terms quarantined rather than guessed
AMBIGUOUS_SKILL_TOKENS: dict[str, str] = {
    "tf": "Ambiguous abbreviation 'TF' (Terraform vs. TensorFlow); quarantined from canonical counts.",
    "ts": "Ambiguous abbreviation 'TS' (TypeScript vs. Time Series); quarantined from canonical counts.",
    "pm": "Ambiguous abbreviation 'PM' (Product vs. Project vs. Program Management); quarantined from canonical counts.",
    "pg": "Ambiguous abbreviation 'PG' (PostgreSQL vs. non-technical acronyms); quarantined from canonical counts.",
    "go": "Ambiguous bare token 'Go' (English verb vs. Go programming language; prefer explicit 'Golang' unless disambiguated).",
}

# Generic soft skills separated from technical skills until stakeholder calibration
GENERIC_SOFT_SKILL_ALIASES: dict[str, str] = {
    "communication": "Communication",
    "communication skills": "Communication",
    "comms": "Communication",
    "stakeholder comms": "Communication",
    "stakeholder communication": "Communication",
    "teamwork": "Teamwork",
    "collaboration": "Teamwork",
    "problem solving": "Problem Solving",
    "problem-solving": "Problem Solving",
    "analytical skills": "Analytical Skills",
    "time management": "Time Management",
    "leadership": "Leadership",
}

def _fold_collision_key(token: str) -> Optional[str]:
    """Produce separator-folded key only for safe multi-char, symbol-free tokens."""
    if len(token) <= 1 or "+" in token or "#" in token or token.startswith("."):
        return None
    return re.sub(r"[\s\-_.]+", "", token.lower())


FOLDED_AMBIGUOUS_TOKENS: dict[str, str] = {
    folded: msg
    for tok, msg in AMBIGUOUS_SKILL_TOKENS.items()
    if (folded := _fold_collision_key(tok)) is not None
}

FOLDED_SOFT_SKILL_ALIASES: dict[str, str] = {
    folded: canon
    for tok, canon in GENERIC_SOFT_SKILL_ALIASES.items()
    if (folded := _fold_collision_key(tok)) is not None
}

# Disjointness invariant: pairwise literal AND separator-folded checks across all 4 dictionaries
_exact_keys = set(EXACT_SKILL_ALIASES)
_folded_tech_keys = set(FOLDED_SKILL_ALIASES)
_ambig_keys = set(AMBIGUOUS_SKILL_TOKENS)
_soft_keys = set(GENERIC_SOFT_SKILL_ALIASES)

for _fk in _folded_tech_keys:
    assert _fold_collision_key(_fk) == _fk, f"Invalid folded alias key in FOLDED_SKILL_ALIASES: {_fk!r}"

# All 6 pairwise literal disjointness checks across the 4 dictionaries
assert _exact_keys.isdisjoint(_folded_tech_keys)
assert _exact_keys.isdisjoint(_ambig_keys)
assert _exact_keys.isdisjoint(_soft_keys)
assert _folded_tech_keys.isdisjoint(_ambig_keys)
assert _folded_tech_keys.isdisjoint(_soft_keys)
assert _ambig_keys.isdisjoint(_soft_keys)

# Cross-tier canonical agreement check: if an exact key folds into FOLDED_SKILL_ALIASES, targets must match
for _ek, _e_canon in EXACT_SKILL_ALIASES.items():
    _ek_folded = _fold_collision_key(_ek)
    if _ek_folded is not None and _ek_folded in FOLDED_SKILL_ALIASES:
        assert FOLDED_SKILL_ALIASES[_ek_folded] == _e_canon, (
            f"Canonical mismatch between EXACT ({_ek!r}->{_e_canon!r}) "
            f"and FOLDED ({_ek_folded!r}->{FOLDED_SKILL_ALIASES[_ek_folded]!r})"
        )

# Separator-folded collision checks across technical vs ambiguous/soft buckets
_folded_exact = {f for k in _exact_keys if (f := _fold_collision_key(k)) is not None}
_all_folded_tech = _folded_exact | _folded_tech_keys
_folded_ambig = set(FOLDED_AMBIGUOUS_TOKENS)
_folded_soft = set(FOLDED_SOFT_SKILL_ALIASES)

assert _all_folded_tech.isdisjoint(_folded_ambig)
assert _all_folded_tech.isdisjoint(_folded_soft)
assert _folded_ambig.isdisjoint(_folded_soft)

# Language versions safe to fold to parent language
VERSION_FAMILY_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"^python\s*3(?:\.\d+)*$", re.IGNORECASE), "Python"),
    (re.compile(r"^java\s*(?:8|11|17|21|\d+)(?:\.\d+)*$", re.IGNORECASE), "Java"),
]

_ISO_CURRENCY_FORMAT_RE = re.compile(r"^[A-Z]{3}$")

# Decision D-02 Resolved: Currency validation runs 100% offline via a complete, verified, static
# ISO-4217 alphabetic allowlist maintained and versioned locally in project config (zero extra
# dependencies, zero external API or FX calls). Implementation bundles the full ISO-4217 set;
# the pseudocode literal below shows a representative subset for offline illustration.
ISO_4217_ALLOWLIST_VERSION = "2026-12-13-iso4217-static"
VERIFIED_ISO_CURRENCY_CODES: frozenset[str] = frozenset(
    {
        "AED",
        "AUD",
        "BRL",
        "CAD",
        "CHF",
        "EUR",
        "GBP",
        "INR",
        "JPY",
        "MXN",
        "NZD",
        "PLN",
        "SGD",
        "USD",
        "ZAR",
    }
)


@dataclass
class NormalizedPostingSalary:
    posting_id: str
    salary_available: bool
    provenance: Literal["disclosed", "predicted", "unknown", "none"]
    effective_currency: Optional[str]
    currency_provenance: Literal["explicit", "inferred", "unknown"]
    original_period: SalaryPeriod
    normalized_value: Optional[float]
    single_bound_used: bool
    exclusion_reason: Optional[str]
    warnings: list[str] = field(default_factory=list)


def _normalize_iso_currency(raw_code: Optional[str]) -> tuple[Optional[str], bool]:
    """
    Validate both 3-letter uppercase format and offline ISO-4217 allowlist membership.
    Blank/None returns (None, True). Non-member format matches like 'XYZ' return (None, False).
    """
    if raw_code is None:
        return None, True
    if not isinstance(raw_code, str):
        return None, False
    cleaned = raw_code.strip().upper()
    if not cleaned:
        return None, True
    if _ISO_CURRENCY_FORMAT_RE.match(cleaned) and cleaned in VERIFIED_ISO_CURRENCY_CODES:
        return cleaned, True
    return None, False


def _validate_positive_finite_bound(raw_val: object) -> tuple[Optional[float], Optional[str]]:
    """
    Validate one salary bound strictly.
    Rejects bool, non-numeric values, NaN, +inf, -inf, and values <= 0.
    """
    if raw_val is None:
        return None, None
    if isinstance(raw_val, bool) or not isinstance(raw_val, (int, float)):
        return None, "non_numeric_salary"
    num = float(raw_val)
    if not math.isfinite(num):
        return None, "non_finite_salary"
    if num <= 0.0:
        return None, "non_positive_salary"
    return num, None


def normalize_posting_salary(
    posting_id: str,
    salary_min: object,
    salary_max: object,
    salary_is_predicted: Optional[bool],
    salary_currency: Optional[str],
    inferred_currency: Optional[str],
    salary_period: SalaryPeriod = "unknown",
    target_period: TargetPeriod = "annual",
) -> NormalizedPostingSalary:
    """Deterministically validate, resolve currency, classify, and period-normalize one posting's salary."""
    if target_period not in TARGET_PERIOD_DIVISORS:
        raise ValueError(f"Unsupported target_period: {target_period!r}")

    warnings: list[str] = []
    exp_cur, exp_valid = _normalize_iso_currency(salary_currency)
    inf_cur, inf_valid = _normalize_iso_currency(inferred_currency)

    if not exp_valid:
        warnings.append(f"{posting_id}: Invalid explicit salary_currency {salary_currency!r}; currency treated as unresolved.")
    if not inf_valid:
        warnings.append(f"{posting_id}: Invalid inferred_currency {inferred_currency!r}; fallback ignored.")

    if not exp_valid:
        eff_currency: Optional[str] = None
        currency_prov: Literal["explicit", "inferred", "unknown"] = "unknown"
    elif exp_cur is not None:
        eff_currency = exp_cur
        currency_prov = "explicit"
        if inf_cur is not None and inf_cur != exp_cur:
            warnings.append(
                f"{posting_id}: Currency metadata conflict (explicit={exp_cur}, inferred={inf_cur}); using explicit {exp_cur}."
            )
    elif inf_cur is not None:
        eff_currency = inf_cur
        currency_prov = "inferred"
    else:
        eff_currency = None
        currency_prov = "unknown"

    # Missing salary check before numeric bound validation
    if salary_min is None and salary_max is None:
        return NormalizedPostingSalary(
            posting_id, False, "none", eff_currency, currency_prov, "unknown", None, False, "missing_salary", warnings
        )

    min_val, min_err = _validate_positive_finite_bound(salary_min)
    max_val, max_err = _validate_positive_finite_bound(salary_max)
    if min_err or max_err:
        err = min_err or max_err
        warnings.append(f"{posting_id}: Excluded invalid salary bound ({err}).")
        return NormalizedPostingSalary(
            posting_id, False, "none", eff_currency, currency_prov, "unknown", None, False, err, warnings
        )

    if min_val is not None and max_val is not None and max_val < min_val:
        warnings.append(f"{posting_id}: Excluded inverted salary range ({min_val} > {max_val}).")
        return NormalizedPostingSalary(
            posting_id,
            False,
            "none",
            eff_currency,
            currency_prov,
            "unknown",
            None,
            False,
            "inverted_salary_range",
            warnings,
        )

    if salary_is_predicted is False:
        provenance: Literal["disclosed", "predicted", "unknown", "none"] = "disclosed"
    elif salary_is_predicted is True:
        provenance = "predicted"
    else:
        provenance = "unknown"

    # D-05: closed salary range required for normalized compensation point calculation.
    has_closed_range = min_val is not None and max_val is not None
    if not has_closed_range:
        warnings.append(
            f"{posting_id}: Single-bound salary record preserved in dataset but excluded from "
            "primary compensation stats (D-05 requires closed salary range)."
        )
        return NormalizedPostingSalary(
            posting_id,
            True,
            provenance,
            eff_currency,
            currency_prov,
            salary_period if salary_period in ANNUALIZATION_MULTIPLIERS else "unknown",
            None,
            True,
            "single_bound_excluded",
            warnings,
        )

    midpoint = (min_val + max_val) / 2.0  # type: ignore[operator]
    single_bound = False

    if eff_currency is None:
        warnings.append(f"{posting_id}: Salary present without resolved currency; excluded from currency-specific stats.")

    if salary_period == "unknown" or salary_period not in ANNUALIZATION_MULTIPLIERS:
        return NormalizedPostingSalary(
            posting_id,
            True,
            provenance,
            eff_currency,
            currency_prov,
            "unknown",
            None,
            single_bound,
            "unknown_salary_period",
            warnings,
        )

    annual_value = midpoint * ANNUALIZATION_MULTIPLIERS[salary_period]
    converted_value = annual_value / TARGET_PERIOD_DIVISORS[target_period]
    if not math.isfinite(converted_value):
        warnings.append(f"{posting_id}: Normalized salary overflowed finiteness check; excluded.")
        return NormalizedPostingSalary(
            posting_id, False, "none", eff_currency, currency_prov, salary_period, None, False, "non_finite_salary", warnings
        )

    return NormalizedPostingSalary(
        posting_id=posting_id,
        salary_available=True,
        provenance=provenance,
        effective_currency=eff_currency,
        currency_provenance=currency_prov,
        original_period=salary_period,
        normalized_value=round(converted_value, 2),
        single_bound_used=single_bound,
        exclusion_reason=None,
        warnings=warnings,
    )


def _linear_percentile(sorted_vals: list[float], pct: float) -> Optional[float]:
    """Deterministic pure-Python R-7 linear-interpolation percentile on pre-sorted values (D-06)."""
    if pct < 0.0 or pct > 100.0:
        raise ValueError(f"Percentile must be between 0.0 and 100.0, got {pct!r}.")
    n = len(sorted_vals)
    if n == 0:
        return None
    if n == 1:
        return round(sorted_vals[0], 2)
    pos = (n - 1) * (pct / 100.0)
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return round(sorted_vals[lo], 2)
    weight = pos - lo
    val = sorted_vals[lo] + weight * (sorted_vals[hi] - sorted_vals[lo])
    return round(val, 2)


def aggregate_compensation(
    normalized_records: list[NormalizedPostingSalary],
    total_postings_analysed: int,
    reporting_currency: Optional[str],
    target_period: TargetPeriod = "annual",
) -> dict[str, object]:
    """
    Compute deterministic CompensationStats fields and confidence inputs.
    Strict disclosed-only baseline: predicted and unknown salaries NEVER enter median/p25/p75.
    """
    if total_postings_analysed < 0:
        raise ValueError("total_postings_analysed must be >= 0")
    if target_period not in TARGET_PERIOD_DIVISORS:
        raise ValueError(f"Unsupported target_period: {target_period!r}")

    norm_report_currency: Optional[str] = None
    if reporting_currency is not None:
        norm_report_currency, rep_valid = _normalize_iso_currency(reporting_currency)
        if not rep_valid:
            raise ValueError(f"Invalid reporting_currency: {reporting_currency!r}")

    salary_available_count = sum(1 for r in normalized_records if r.salary_available)
    disclosed_salary_count = sum(1 for r in normalized_records if r.salary_available and r.provenance == "disclosed")
    predicted_salary_count = sum(1 for r in normalized_records if r.salary_available and r.provenance == "predicted")
    unknown_cls_count = sum(1 for r in normalized_records if r.salary_available and r.provenance == "unknown")
    unknown_period_excluded_count = sum(
        1 for r in normalized_records if r.salary_available and r.original_period == "unknown"
    )

    disclosure_pct = (
        round((disclosed_salary_count / total_postings_analysed) * 100.0, 2)
        if total_postings_analysed > 0
        else 0.0
    )
    predicted_share_pct = (
        round((predicted_salary_count / total_postings_analysed) * 100.0, 2)
        if total_postings_analysed > 0
        else 0.0
    )

    # Disclosed-only verified closed-range records compatible with reporting_currency and known period (D-05, D-10)
    eligible_disclosed_records = [
        r
        for r in normalized_records
        if r.salary_available
        and not r.single_bound_used
        and r.provenance == "disclosed"
        and r.normalized_value is not None
        and math.isfinite(r.normalized_value)
        and r.normalized_value > 0.0
        and r.effective_currency is not None
        and (norm_report_currency is None or r.effective_currency == norm_report_currency)
    ]

    # When reporting_currency is None, avoid silently pooling multiple incompatible currencies together
    distinct_currencies = sorted({r.effective_currency for r in eligible_disclosed_records if r.effective_currency})
    warnings = [w for r in normalized_records for w in r.warnings]
    assumptions: list[str] = []

    if norm_report_currency is None and len(distinct_currencies) > 1:
        warnings.append(
            f"Multiple disclosed currencies found ({', '.join(distinct_currencies)}) with no reporting_currency; "
            "median/IQR withheld to avoid invalid cross-currency aggregation."
        )
        eligible_disclosed_records = []

    resolved_currency = (
        norm_report_currency
        if norm_report_currency is not None
        else (distinct_currencies[0] if len(distinct_currencies) == 1 else None)
    )

    if norm_report_currency is None and len(distinct_currencies) > 1:
        currency_mismatch_records = [
            r
            for r in normalized_records
            if r.salary_available and r.provenance == "disclosed" and r.normalized_value is not None
        ]
    else:
        currency_mismatch_records = [
            r
            for r in normalized_records
            if r.salary_available
            and r.provenance == "disclosed"
            and r.normalized_value is not None
            and (
                r.effective_currency is None
                or (resolved_currency is not None and r.effective_currency != resolved_currency)
            )
        ]

    currency_mismatch_excluded = len(currency_mismatch_records)
    mismatch_currency_labels = sorted({r.effective_currency or "unresolved" for r in currency_mismatch_records})
    mismatch_detail = ", ".join(mismatch_currency_labels)

    inferred_used_count = sum(1 for r in eligible_disclosed_records if r.currency_provenance == "inferred")
    single_bound_excluded_count = sum(
        1 for r in normalized_records if r.salary_available and r.single_bound_used
    )

    if inferred_used_count > 0 and resolved_currency is not None:
        assumptions.append(
            f"Currency inferred as {resolved_currency} from endpoint metadata on {inferred_used_count} disclosed posting(s)."
        )
    if single_bound_excluded_count > 0:
        assumptions.append(
            f"Excluded {single_bound_excluded_count} single-bound salary posting(s) from primary median/P25/P75/IQR "
            "per D-05 closed-range policy while preserving original postings."
        )
    if currency_mismatch_excluded > 0:
        warnings.append(
            f"Excluded {currency_mismatch_excluded} disclosed posting(s) due to missing or incompatible currency "
            f"({mismatch_detail})."
        )

    eligible_values = sorted(float(r.normalized_value) for r in eligible_disclosed_records if r.normalized_value is not None)
    verified_signal_bearing_count = len(eligible_values)

    median_salary = _linear_percentile(eligible_values, 50.0)
    p25_salary = _linear_percentile(eligible_values, 25.0)
    p75_salary = _linear_percentile(eligible_values, 75.0)

    mismatch_note_fragment = (
        f", currency_mismatch_excluded={currency_mismatch_excluded} [{mismatch_detail}]"
        if currency_mismatch_excluded > 0
        else ", currency_mismatch_excluded=0"
    )

    if verified_signal_bearing_count == 0:
        salary_basis_note = (
            f"No verified closed-range employer-disclosed salaries with known period for primary median/IQR "
            f"(single_bound_excluded={single_bound_excluded_count}, predicted={predicted_salary_count}, "
            f"unknown_classification={unknown_cls_count}, "
            f"unknown_period_excluded={unknown_period_excluded_count}{mismatch_note_fragment})."
        )
    else:
        salary_basis_note = (
            f"Computed strictly from {verified_signal_bearing_count} closed-range verified employer-disclosed posting(s) "
            f"in {resolved_currency} ({target_period} basis) via pure-Python linear interpolation; excluded "
            f"{single_bound_excluded_count} single-bound, {predicted_salary_count} predicted, "
            f"{unknown_cls_count} unknown-classification, {unknown_period_excluded_count} unknown-period"
            f"{mismatch_note_fragment} record(s)."
        )

    return {
        "compensation_stats": {
            "reporting_currency": resolved_currency,
            "salary_period": target_period if eligible_values else "unknown",
            "total_postings_analysed": total_postings_analysed,
            "salary_available_count": salary_available_count,
            "disclosed_salary_count": disclosed_salary_count,
            "predicted_salary_count": predicted_salary_count,
            "unknown_classification_salary_count": unknown_cls_count,
            "unknown_period_excluded_count": unknown_period_excluded_count,
            "disclosure_pct": disclosure_pct,
            "predicted_share_pct": predicted_share_pct,
            "median_salary": median_salary,
            "p25_salary": p25_salary,
            "p75_salary": p75_salary,
            "salary_basis_note": salary_basis_note,
        },
        "verified_signal_bearing_count": verified_signal_bearing_count,
        "warnings": warnings,
        "assumptions": assumptions,
    }


def _clean_raw_skill_token(raw_skill: str) -> str:
    collapsed = re.sub(r"\s+", " ", raw_skill.strip())
    # Strip trailing/leading wrapper punctuation without breaking C++, C#, .NET, F#
    cleaned = re.sub(r"^[\(\[\{\"'•\-–—,:;]+", "", collapsed)
    cleaned = re.sub(r"[\)\]\}\"'•,;]+$", "", cleaned)
    # Remove trailing sentence period(s) while leaving leading '.NET' intact
    cleaned = re.sub(r"\.+$", "", cleaned)
    return cleaned.strip()


def _fold_skill_key(cleaned: str) -> Optional[str]:
    """Produce separator-folded key using shared collision helper."""
    return _fold_collision_key(cleaned)


def classify_skill_mention(
    raw_skill: str,
) -> tuple[Optional[str], Literal["technical", "soft", "ambiguous", "empty"], Optional[str]]:
    """
    Map one raw skill mention deterministically to:
    (canonical_name_or_none, category, warning_or_none).
    Ambiguity and soft-skill checks run across BOTH exact and folded keys before technical lookup.
    """
    if not isinstance(raw_skill, str):
        return None, "empty", "Ignored non-string skill mention."

    cleaned = _clean_raw_skill_token(raw_skill)
    if not cleaned:
        return None, "empty", None

    exact_key = cleaned.lower()
    folded_key = _fold_skill_key(cleaned)

    if exact_key in AMBIGUOUS_SKILL_TOKENS:
        return None, "ambiguous", AMBIGUOUS_SKILL_TOKENS[exact_key]
    if folded_key is not None and folded_key in FOLDED_AMBIGUOUS_TOKENS:
        return None, "ambiguous", FOLDED_AMBIGUOUS_TOKENS[folded_key]

    if exact_key in GENERIC_SOFT_SKILL_ALIASES:
        return GENERIC_SOFT_SKILL_ALIASES[exact_key], "soft", None
    if folded_key is not None and folded_key in FOLDED_SOFT_SKILL_ALIASES:
        return FOLDED_SOFT_SKILL_ALIASES[folded_key], "soft", None

    if exact_key in EXACT_SKILL_ALIASES:
        return EXACT_SKILL_ALIASES[exact_key], "technical", None

    if folded_key is not None and folded_key in FOLDED_SKILL_ALIASES:
        return FOLDED_SKILL_ALIASES[folded_key], "technical", None

    for pattern, canonical in VERSION_FAMILY_PATTERNS:
        if pattern.match(cleaned):
            return canonical, "technical", None

    # Preserve cleaned casing for unrecognized long-tail technologies (e.g., LangGraph)
    return cleaned, "technical", None


def _build_skill_frequency_list(
    skill_to_postings: dict[str, set[str]],
    skill_to_variants: dict[str, set[str]],
    total_postings_analysed: int,
) -> list[dict[str, object]]:
    results: list[dict[str, object]] = []
    for canonical, p_ids in sorted(
        skill_to_postings.items(),
        key=lambda item: (-len(item[1]), item[0].lower()),
    ):
        p_count = len(p_ids)
        if p_count > total_postings_analysed:
            raise ValueError(
                f"Skill count invariant violated for {canonical!r}: {p_count} > {total_postings_analysed}"
            )
        share_pct = round((p_count / total_postings_analysed) * 100.0, 2) if total_postings_analysed > 0 else 0.0
        results.append(
            {
                "skill_name": canonical,
                "merged_variants": sorted(skill_to_variants[canonical]),
                "posting_count": p_count,
                "posting_share_pct": share_pct,
            }
        )
    return results


def count_normalized_skills(
    posting_extractions: Iterable[tuple[str, list[str]]],
    total_postings_analysed: int,
    valid_posting_ids: Optional[set[str]] = None,
) -> dict[str, object]:
    """
    Count canonical technical skills at most once per unique posting_id (FR-15),
    keep generic soft skills in a separate bucket, preserve raw mentions and warnings,
    and enforce posting_count <= total_postings_analysed.

    Duplicate posting_id policy (Pre-Merge):
    Duplicate extraction records for the same posting_id are union-merged
    (preserving unique raw skill strings in arrival order and emitting one warning)
    rather than dropped via first-wins or counted twice.
    """
    if total_postings_analysed < 0:
        raise ValueError("total_postings_analysed must be >= 0")

    tech_to_postings: dict[str, set[str]] = {}
    soft_to_postings: dict[str, set[str]] = {}
    tech_to_variants: dict[str, set[str]] = {}
    soft_to_variants: dict[str, set[str]] = {}
    warnings: list[str] = []

    merged_raw_by_posting: dict[str, list[str]] = {}
    merged_seen_raw_by_posting: dict[str, set[str]] = {}
    duplicate_posting_warned: set[str] = set()

    for posting_id, raw_skills in posting_extractions:
        if not isinstance(posting_id, str) or not posting_id.strip():
            warnings.append("Skipped skill extraction entry with empty or invalid posting_id.")
            continue
        if valid_posting_ids is not None and posting_id not in valid_posting_ids:
            warnings.append(f"{posting_id}: Ignored skill extraction for posting_id outside filtered_postings.")
            continue

        if posting_id in merged_raw_by_posting:
            if posting_id not in duplicate_posting_warned:
                duplicate_posting_warned.add(posting_id)
                warnings.append(
                    f"{posting_id}: Duplicate skill extraction records merged before once-per-posting counting."
                )
        else:
            merged_raw_by_posting[posting_id] = []
            merged_seen_raw_by_posting[posting_id] = set()

        for raw_skill in raw_skills:
            if not isinstance(raw_skill, str):
                merged_raw_by_posting[posting_id].append(raw_skill)  # preserve warning downstream
                continue
            stripped = raw_skill.strip()
            if stripped not in merged_seen_raw_by_posting[posting_id]:
                merged_seen_raw_by_posting[posting_id].add(stripped)
                merged_raw_by_posting[posting_id].append(raw_skill)

    if len(merged_raw_by_posting) > total_postings_analysed:
        raise ValueError(
            f"Unique skill-extracted postings ({len(merged_raw_by_posting)}) exceed "
            f"total_postings_analysed ({total_postings_analysed})."
        )

    for posting_id, merged_raw_skills in merged_raw_by_posting.items():
        posting_tech_set: set[str] = set()
        posting_soft_set: set[str] = set()

        for raw_skill in merged_raw_skills:
            canonical, category, warning = classify_skill_mention(raw_skill)
            if warning:
                warnings.append(f"{posting_id}: {warning}")
            if canonical is None:
                continue
            raw_clean = raw_skill.strip()
            if category == "soft":
                posting_soft_set.add(canonical)
                soft_to_variants.setdefault(canonical, set()).add(raw_clean)
            elif category == "technical":
                posting_tech_set.add(canonical)
                tech_to_variants.setdefault(canonical, set()).add(raw_clean)

        for canonical in posting_tech_set:
            tech_to_postings.setdefault(canonical, set()).add(posting_id)
        for canonical in posting_soft_set:
            soft_to_postings.setdefault(canonical, set()).add(posting_id)

    technical_skills = _build_skill_frequency_list(tech_to_postings, tech_to_variants, total_postings_analysed)
    soft_skills = _build_skill_frequency_list(soft_to_postings, soft_to_variants, total_postings_analysed)
    variant_merges = {k: sorted(v) for k, v in sorted({**tech_to_variants, **soft_to_variants}.items())}

    return {
        "skill_normalization_version": SKILL_ALIAS_MAP_VERSION,
        "skills": technical_skills,
        "soft_skills": soft_skills,
        "variant_merges": variant_merges,
        "warnings": warnings,
    }
```

### 5.1 Pseudocode Output Destination Mapping

Every value returned by Section 5 functions maps either to an existing documented field or to an explicitly identified future contract/state change:

| Function Output / Key | Current Documented Destination | Classification | Future Contract / State Change Required |
| --- | --- | --- | --- |
| `normalize_posting_salary()` -> `NormalizedPostingSalary` | Service-internal intermediate input to `aggregate_compensation()` (`warnings` forwarded upward) | Proposed | None (internal helper output). |
| `aggregate_compensation()["compensation_stats"]` | `AgentState.compensation_stats` (`STATE_SCHEMA.md`) and `TalentMarketBrief.compensation` (`DATA_CONTRACTS.md` `CompensationStats`) | Established (`D-01` Resolved) | None (`PostingRecord.salary_period` updated in `DATA_CONTRACTS.md` to all six values). |
| `aggregate_compensation()["verified_signal_bearing_count"]` | `signal_bearing_count` input to `classify_insight_confidence()` (`CONFIDENCE_THRESHOLDS.md` §2B, §5) | Established | None (analytics-to-confidence handoff). |
| `aggregate_compensation()["warnings"]` | `AgentState.warnings` (`STATE_SCHEMA.md`) and `RunNotes.data_limitations` (`DATA_CONTRACTS.md`) | Established | None. |
| `aggregate_compensation()["assumptions"]` | `RunNotes.assumptions` (`DATA_CONTRACTS.md`) | Established | None. |
| `count_normalized_skills()["skill_normalization_version"]` | `RunNotes.assumptions` (`DATA_CONTRACTS.md`) | Proposed | None (logged as run assumption string). |
| `count_normalized_skills()["skills"]` | `AgentState.normalized_skill_counts` (`STATE_SCHEMA.md`) and `TalentMarketBrief.skills` (`list[NormalizedSkillFrequency]`) | Established | None. |
| `count_normalized_skills()["soft_skills"]` | `AgentState.normalized_soft_skill_counts` (`STATE_SCHEMA.md`) and optional `TalentMarketBrief.soft_skills` (`DATA_CONTRACTS.md` `list[NormalizedSkillFrequency]`, default `[]`) | Established (`D-03 Option A`) | None (`DATA_CONTRACTS.md` and `STATE_SCHEMA.md` updated). |
| `count_normalized_skills()["variant_merges"]` | `AgentState.skill_variant_merges` (`STATE_SCHEMA.md`) | Established | None (also surfaced per-skill in `NormalizedSkillFrequency.merged_variants`). |
| `count_normalized_skills()["warnings"]` | `AgentState.skill_extraction_warnings` / `AgentState.warnings` and `RunNotes.data_limitations` | Established | None. |

---

## 6. Offline Unit-Test Scenarios (`pytest`)

All normalization tests must run offline against static fixtures (`NFR-05`, zero Adzuna/Gemini calls):

| Test ID | Scenario | Assertions |
| --- | --- | --- |
| `NORM-SAL-01` | Disclosed annual range `(1000000, 1400000, "annual", False, "INR", "INR")` | Midpoint `1,200,000.0`; `disclosed_salary_count == 1`; `verified_signal_bearing_count == 1`. |
| `NORM-SAL-02` | Hourly/daily/weekly/monthly period normalization | `50/hr -> 104,000/yr`; `400/day -> 104,000/yr`; `1,500/wk -> 78,000/yr`; `50,000/mo -> 600,000/yr`. |
| `NORM-SAL-03` | Unknown salary period (`"unknown"`) on disclosed record | `salary_available_count == 1`, `disclosed_salary_count == 1`, `unknown_period_excluded_count == 1`, `normalized_value is None`, `verified_signal_bearing_count == 0`. |
| `NORM-SAL-04` | Missing, zero, negative, `NaN`, `+inf`/`-inf`, `bool`, non-numeric, and inverted salaries | Never enter `salary_available_count`, `disclosed_salary_count`, or median/IQR; emit diagnostic warnings for invalid bounds. |
| `NORM-SAL-05` | Predicted (`True`) and unknown classification (`None`) partitioning | Neither increments `disclosed_salary_count` or `verified_signal_bearing_count`, and neither enters disclosed-only `median_salary`/`p25`/`p75`; `(predicted + unknown) / salary_available > 0.25` triggers predicted-heavy cap upstream. |
| `NORM-SAL-06` | Currency precedence, conflict warning, non-ISO rejection & cross-currency exclusion | Explicit `salary_currency="EUR"` wins over `inferred_currency="USD"` with conflict warning; non-ISO `"XYZ"` fails membership validation (unlike regex-only check) and emits warning; `"EUR"` is excluded from `"USD"` median/IQR without FX conversion. |
| `NORM-SAL-07` | Zero analysed postings (`total_postings_analysed = 0`) | `disclosure_pct == 0.0`, `predicted_share_pct == 0.0`, `median_salary = p25 = p75 = None`, no `ZeroDivisionError`. |
| `NORM-SAL-08` | Single-bound salary preservation & exclusion (`D-05`) | `(1000000, None, "annual", False, "INR", "INR")` stays retained in `PostingRecord` dataset, sets `single_bound_used=True`, and is excluded from `median_salary`, `p25_salary`, `p75_salary`, and IQR (`single_bound_excluded_count == 1`). |
| `NORM-SAL-09` | Pure-Python linear percentile math (`D-06`) | Odd counts (`n=3`), even counts (`n=4`), small samples (`n=0, 1, 2`), duplicate values (`[100, 100, 100, 200]`), and boundary percentiles (`p=0.0`, `p=25.0`, `p=50.0`, `p=75.0`, `p=100.0`) match deterministic linear interpolation with zero NumPy/Pandas calls. |
| `NORM-SKL-01` | Same-posting duplicate aliases (`"PowerBI"`, `"power-bi"`, `"power_bi"`, `"MS Power BI"`) | `Power BI` `posting_count == 1`; `merged_variants` preserves all raw strings. |
| `NORM-SKL-02` | Cross-posting skill count & boundedness invariant | Across 4 postings where 3 mention Python variants, `posting_count == 3`, `posting_share_pct == 75.0`, `posting_count <= 4`; passing more extractions than `total_postings_analysed` raises `ValueError`. |
| `NORM-SKL-03` | Anti-false-merge suite | `Java` != `JavaScript`; `React` != `React Native`; `C` != `C++` != `C#`; `SQL` != `PostgreSQL`. |
| `NORM-SKL-04` | Version folding, separator-variant ambiguity/soft-skill quarantine & long-tail casing | `"Python 3.11"` -> `"Python"`; `"TF"`, `"T-F"`, `"P.G."`, `"TS"`, `"PM"`, `"PG"`, bare `"Go"` stay quarantined with warnings; `"stakeholder comms"` and `"stakeholder-comms"` route to `soft_skills`; `"LangGraph"` preserves casing; module-load folded collision assertions pass. |
| `NORM-SKL-05` | Replay idempotence, duplicate-record merge & filtered-posting guard | Identical duplicate `posting_id` entry stays idempotent without double-counting; duplicate `posting_id` entry containing an extra raw skill merges that skill into the posting's unique canonical set with a merge warning; `posting_id` outside `valid_posting_ids` is skipped with warning. |

---

## 7. Consistency Verification Across Project Specifications

| Specification Document | Verified Alignment |
| --- | --- |
| `docs/PRD.md` (`FR-14`, `FR-15`, `§5C`, `§5D`, `§16.5`) | Enforces consistent period/currency comparison without fabricated FX, normalized skill merging, and `<= 1` count per posting. |
| `docs/DATA_CONTRACTS.md` (`PostingRecord`, `CompensationStats`, `NormalizedSkillFrequency`, `TalentMarketBrief.soft_skills`) | Preserves `salary_currency` vs. `inferred_currency`, `salary_is_predicted: bool \| None`, `unknown` period default, `merged_variants`, `PostingRecord.salary_period` six-value enum (`hourly`, `daily`, `weekly`, `monthly`, `annual`, `unknown` under `D-01` Resolved), and optional `soft_skills: list[NormalizedSkillFrequency] = []` (`D-03` Option A resolved). |
| `docs/STATE_SCHEMA.md` (`§2.7`, `§2.8`, `§4.2`) | Writes `skill_variant_merges`, `normalized_skill_counts`, separate `normalized_soft_skill_counts` (`D-03` Option A resolved), `skill_extraction_warnings`, and `compensation_stats` with replay-safe `posting_id` deduplication. |
| `docs/TECH_STACK.md` (§2.1) | Aligns offline validation on the approved static, locally versioned ISO-4217 alphabetic allowlist (`D-02` Resolved) with zero additional currency dependencies and zero external API/FX lookups. |
| `docs/CONFIDENCE_THRESHOLDS.md` (`§2B`, `§2C`, `§4.5`, `§5`) | Ensures unknown-period salaries stay in `salary_available_count` but are excluded from `verified_signal_bearing_count`, and separates `disclosed`, `predicted`, and `unknown` partitions accurately. |
| `docs/HIRING_OUTLOOK_RULES.md` (`§2`, `§3`) | Maintains that missing salary is not low pay, predicted pay never counts as verified employer budget, and normalized skill frequency measures demand rather than candidate supply scarcity. |

---

## 8. Established Decisions vs. Proposed Rules and Unresolved Questions

### Already Established by Existing Specs
1. `PostingRecord.salary_period` supports `Literal["hourly", "daily", "weekly", "monthly", "annual", "unknown"]` (`Decision D-01 — RESOLVED: User approved`; `"annual"` is canonical, not `"yearly"`) and defaults to `"unknown"` (never `"annual"`).
2. `PostingRecord.salary_is_predicted` is `bool | None` (never silently defaulted to `False`).
3. Explicit source currency (`salary_currency`) is strictly separated from endpoint-inferred currency (`inferred_currency`).
4. Missing salaries remain `None` and are never coerced to `0`.
5. No unverified or invented FX conversion rates are permitted.
6. Predicted and unknown-classification salaries never enter `disclosed_salary_count` or verified compensation confidence coverage.
7. Each normalized skill counts at most once per unique analysed posting (`FR-15`), while raw mentions are retained in `merged_variants`.
8. **Offline static ISO-4217 currency allowlist (`D-02` Resolved, `docs/TECH_STACK.md`):** Currency membership validation uses a complete, verified, static, locally versioned ISO-4217 alphabetic allowlist maintained inside the project, operating 100% offline with zero additional currency-validation dependencies and zero external API or FX lookups.
9. **Separate persisted soft-skill bucket (`D-03` Resolved — Option A):** Generic soft skills (`Communication`, `Teamwork`, `Problem Solving`, `Analytical Skills`, `Time Management`, `Leadership`, etc.) are persisted in `AgentState.normalized_soft_skill_counts` (`STATE_SCHEMA.md`) and optional `TalentMarketBrief.soft_skills: list[NormalizedSkillFrequency] = []` (`DATA_CONTRACTS.md`), never mixing into primary technical skill rankings (`skills`).
10. **Closed salary ranges only (`D-05` — RESOLVED: User approved):** Primary compensation statistics (`median_salary`, `p25_salary`, `p75_salary`, IQR) require both `salary_min` and `salary_max` present and valid (`> 0`, finite, `salary_max >= salary_min`); single-bound and no-bound records remain preserved in the posting dataset (`PostingRecord`) without fabricating bounds or estimating point values, and are excluded from primary compensation calculations.
11. **Pure-Python linear interpolation (`D-06` — RESOLVED: User approved):** `p25_salary`, `median_salary`, and `p75_salary` use pure-Python `R-7` linear interpolation (`pos = (n - 1) * (pct / 100.0)`, $n=0 \implies \text{None}$, $n=1 \implies x_0$), with zero NumPy/Pandas dependency added solely for percentiles.
12. **Predicted salaries excluded from primary stats (`D-10` — RESOLVED: User approved):** Employer-disclosed salaries (`salary_is_predicted is False`) satisfying `D-05` enter primary stats; predicted salaries (`salary_is_predicted is True`) never enter primary median/P25/P75/IQR and never pool into employer-disclosed distributions (retained separately for auditing/counts/coverage, with explicit labelling mandatory if ever surfaced separately).

### Proposed Baseline Conventions (Open to Calibration)
1. Initial curated `EXACT_SKILL_ALIASES`, `FOLDED_SKILL_ALIASES`, `AMBIGUOUS_SKILL_TOKENS`, and `GENERIC_SOFT_SKILL_ALIASES` dictionaries governed by `SKILL_ALIAS_MAP_VERSION = "1.0.0-proposed"`, literal + folded disjointness assertions, and explicit SemVer bump rules.
2. Standard annualization multipliers (`monthly * 12`, `weekly * 52`, `daily * 260`, `hourly * 2080`) remain unchanged.

### Remaining Unresolved Decisions
- **None for Task 48 compensation policy:** `D-01` (6 salary periods), `D-02` (offline ISO-4217 allowlist), `D-05` (closed ranges only), `D-06` (pure-Python linear interpolation), and `D-10` (predicted exclusion from primary stats) are all formally **RESOLVED (`User approved`)**; cross-currency FX conversion remains explicitly disabled without an approved verified FX source. Only skill-map calibration (`SKILL_ALIAS_MAP_VERSION = "1.0.0-proposed"`) and non-compensation downstream decisions (`D-07`, `D-08`, `D-11`) remain outside Phase 5 compensation math.
