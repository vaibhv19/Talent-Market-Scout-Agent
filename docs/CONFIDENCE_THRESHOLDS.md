# Confidence-Tag Thresholds & Calibration Specification: Talent Market Scout Agent

| Document Metadata | Value |
| --- | --- |
| **Product Name** | Talent Market Scout Agent |
| **Organization** | Joveo (AI Enablement Intern Technical Assessment) |
| **Document Path** | `docs/CONFIDENCE_THRESHOLDS.md` |
| **Authoritative Sources** | `docs/PRD.md` (§10, §10.1), `docs/DATA_CONTRACTS.md` (`ConfidenceFactors`, `MarketInsight`, `TalentMarketBrief`), `docs/STATE_SCHEMA.md` (§2.9), `docs/REQUIREMENTS_TRACEABILITY.md` |
| **Target Branch** | `develop` |
| **Status** | Approved Engineering Baseline — **Decision D-12 RESOLVED (User approved)** |
| **Last Updated** | 2026-12-13 |

> **Calibration & Status Disclaimer:** Joveo's PRD (`docs/PRD.md` §10) defines the three standardized confidence tags (`HIGH`, `MEDIUM`, `LOW`) qualitatively. Under **Decision D-12 (`RESOLVED — User approved`)**, the numerical thresholds, skill/demand/compensation consistency rules, safeguards, and core-dimension aggregation logic specified in this document are formally **approved engineering baselines** for deterministic Phase 6 implementation in Python (`NFR-02`, `FR-18`). They are **engineering baselines**, **not** official Joveo corporate standards, and remain subject to documented post-validation recalibration (§7.5) after live sample evaluation. Tasks 49–56 remain unimplemented in Python.

---

## 1. Purpose and PRD Alignment

Every analytical insight in Section `E` (`MarketInsight`) and the overall brief (`TalentMarketBrief.overall_confidence`) must carry exactly one confidence tag (`PRD` §10):

| Confidence Tag | PRD Definition |
| --- | --- |
| **`HIGH`** | Strong, consistent evidence across many postings. |
| **`MEDIUM`** | Partial or mixed evidence; conclusions require caveats. |
| **`LOW`** | Thin evidence; conclusions are directional only. |

Confidence tagging exists to prevent the Talent Market Scout Agent from presenting thin, incomplete, heavily predicted, or contradictory job-board samples to Joveo Customer Success Managers (CSMs) with false certainty. All confidence calculations must be **deterministic, evidence-grounded, and reproducible** in Python—never upgraded by LLM prose confidence.

---

## 2. Evaluation Dimensions (`PRD` §10.1)

Every confidence classification evaluates three mandatory dimensions together:

### A. Evidence Quantity
- **Definition:** For an individual insight, the integer count of **unique, relevant postings** in `filtered_postings` that directly support that specific finding (`MarketInsight.supporting_postings_count`).
- **Ownership Distinction (`ConfidenceFactors` vs. `MarketInsight`):** `ConfidenceFactors.evidence_quantity` (`DATA_CONTRACTS` §2E.5) stores the **overall analysed unique-posting sample size** (`len(filtered_postings)`) for brief-level summary and `recommended_baseline_confidence`. By contrast, every individual `MarketInsight` MUST use its own finding-specific `supporting_postings_count`—never substituting `ConfidenceFactors.evidence_quantity` for a finding's true support count.
- **Strict Rules:**
  - Never substitute Adzuna's raw index count (`api_total_count`, e.g., `634` or `2,437`) or raw uncleaned records (`raw_postings`) for unique, relevance-filtered postings.
  - Even if `ConfidenceFactors.evidence_quantity == 50`, a compensation finding supported by only `8` disclosed salaries has finding evidence quantity `8` (`LOW`).

### B. Coverage
- **Definition:** The percentage share (`0.0%`–`100.0%`) of eligible analysed postings that contain a valid, usable signal required to evaluate the finding:
  $$\text{coverage\_pct} = \begin{cases} 0.0 & \text{if } \text{eligible\_postings\_count} = 0 \\ \left(\dfrac{\text{signal\_bearing\_postings\_count}}{\text{eligible\_postings\_count}}\right) \times 100.0 & \text{otherwise} \end{cases}$$
- **Coverage by Insight Type:**

| Insight Type | Numerator (`signal_bearing_postings_count`) | Denominator (`eligible_postings_count`) | Special Integrity Constraints |
| --- | --- | --- | --- |
| **Skill Insights** | Analysed postings containing usable skill text (non-empty description / `extraction_status` in `{"ok", "partial"}`). | Total analysed postings (`len(filtered_postings)`). | Distinct from `supporting_postings_count`: measures usable-text coverage across the sample, not just postings mentioning one skill. Empty descriptions or failed extractions do not count; deterministic truncation caps apply in Section 4. |
| **Compensation Insights** | Analysed postings with valid numeric salary (`salary_min` or `salary_max` present), verified **employer-disclosed** status (`salary_is_predicted is False`), and verified/consistent pay period (`salary_period != "unknown"`). | Total analysed postings (`len(filtered_postings)`). | Predicted salaries (`salary_is_predicted=True`), unknown classifications (`None`), and unknown pay periods (`"unknown"`) **never** count as verified disclosed compensation coverage. |
| **Employer / Demand Insights** | Analysed postings with identifiable employer (`company is not None`) for top-employer findings, or parseable `created_at` timestamps for recency findings. | Total analysed postings (`len(filtered_postings)`). | Postings with missing `company` or unparseable `created_at` are excluded from the numerator while remaining in the denominator. |

### C. Consistency
- **Definition:** The degree of agreement across supporting postings (`"strong"`, `"moderate"`, or `"weak"`), accounting for dispersion, consensus, fragmentation, and contradictions:

| Consistency Level | Compensation Findings | Skill Findings | Employer / Demand Findings |
| --- | --- | --- | --- |
| **`strong`** | Valid `median > 0` (`p25 <= median <= p75`), tight interquartile spread (`(p75 - p25) / median <= 0.50`), consistent currency/period, and no conflicting disclosed-vs-predicted discrepancy. | At least one normalized technical skill appears in **`>= 50.0%` of usable postings**, without material extraction or truncation caveats (`description_truncated_pct < 70.0%`, non-empty usable extraction). | Employer coverage (`identifiable_employers / analysed_postings`) and timestamp coverage (`parseable_dates / analysed_postings`) are **each `>= 70.0%`**, with coherent posting-age distribution (e.g., `recent_postings_share_pct >= 50.0%` without extreme stale outliers). |
| **`moderate`** | Valid `median > 0` (`p25 <= median <= p75`), noticeable but interpretable spread (`0.50 < (p75 - p25) / median <= 1.00`), or minor caveats (e.g., partial truncation or modest predicted-salary presence). | Applies when **either**: (1) at least one normalized technical skill appears in **`>= 25.0%` but `< 50.0%` of usable postings**; **or** (2) **multiple recurring technical skills form a reasonably coherent pattern, even if no individual skill reaches `25.0%`** (or `>= 50.0%` coverage under moderate `70.0% <= description_truncated_pct < 90.0%` / minor extraction caveats). | Employer coverage and timestamp coverage are **both `>= 40.0%`** with at least one `< 70.0%`, or moderate posting-age variation exists. |
| **`weak`** | Zero or unavailable median (`median is None` or `median <= 0`), missing quartiles (`p25 is None` or `p75 is None`), invalid quartile ordering (`p75 < p25`), wide dispersion (`(p75 - p25) / median > 1.00`), bimodal pay bands, predicted-heavy / unknown salary metadata, or conflicting salary signals. | No technical skill reaches **`25.0%` of usable postings** **and** recurring technical skills do **not** form a reasonably coherent pattern, severe truncation (`>= 90.0%`) applies, or evidence is insufficient (`usable_postings_count == 0`). | **Either** employer coverage or timestamp coverage is **`< 40.0%`**, or demand/recency evidence is materially contradictory or insufficient. |

- **Deterministic Zero-Median Fallback:** The dispersion ratio `(p75 - p25) / median` is undefined when `median == 0` (and cannot be evaluated when `median`, `p25`, or `p75` is `None`). Whenever `median is None`, `median <= 0`, `p25 is None`, `p75 is None`, or `p75 < p25`, consistency **must deterministically fall back to `"weak"`**—preventing division by zero and ensuring zero or invalid compensation benchmarks are never classified as `"strong"` or `"moderate"`.

*(Note: Dispersion bounds `0.50`/`1.00`, skill consistency share bounds `50.0%`/`25.0%`, and demand coverage bounds `70.0%`/`40.0%` are **approved engineering baselines (`Decision D-12`)**, distinct from official Joveo corporate standards and subject to §7.5 recalibration after validation.)*

---

## 3. Approved Baseline Thresholds (Conjunctive Rules — `D-12`)

All three dimensions operate as **conjunctive (AND) gates**, never an average score. A finding must satisfy **every** requirement in its row to earn that classification:

| Classification | Supporting Evidence (Unique Postings) | Coverage | Consistency |
| --- | ---: | ---: | --- |
| **`HIGH`** | At least `30` unique postings | At least `70%` | `Strong` |
| **`MEDIUM`** | At least `10` unique postings | At least `40%` | `Moderate` or better (`Strong` or `Moderate`) |
| **`LOW`** | Below `MEDIUM` requirements (`< 10` postings or `< 40%` coverage), or conflicting/thin evidence | Any | `Weak`, insufficient, or uncertain |

### Rationale and Known Limitations of These Proposed Cutoffs
- **Rationale:** Requiring `n >= 30` and `>= 70%` coverage for `HIGH` mirrors common empirical stability heuristics where medians, percentiles, and top-skill shares resist single-posting noise, while `n >= 10` and `>= 40%` coverage for `MEDIUM` captures useful directional-plus patterns when partial disclosure or niche volume prevents `HIGH`.
- **Limitations:**
  - A single Adzuna probe page retrieves up to `50` records (`results_per_page=50`), and deduplication (e.g., `44` unique in the Bangalore probe) leaves tight headroom above `30` unless multiple pages are fetched—meaning `HIGH` will rightly be uncommon on single-page searches with partial disclosure (`52%` in Bangalore -> `MEDIUM` at best for compensation).
  - Because `94%`–`100%` of Adzuna descriptions in baseline probes were truncated at `500` characters, skill insights will frequently face truncation caveats (Section 4).
  - These cutoffs are **approved engineering baselines (`Decision D-12`)**, not official Joveo corporate standards.

---

## 4. Mandatory Classification Safeguards

The deterministic classifier must enforce all nine safeguards below without exception:

1. **Finding-specific evidence quantity:** Quantity is measured by the postings actually supporting the individual insight (`supporting_postings_count`), not the overall retrieved sample size.
2. **Hard `n < 10` ceiling:** Any finding supported by fewer than `10` unique postings **must** receive `LOW`—never `HIGH` or `MEDIUM`.
3. **Missing data is not negative evidence:** Omitted salary fields do not imply `$0` compensation, and an unmentioned skill in a truncated `500`-char snippet does not prove the employer does not require it.
4. **Deterministic truncation rules for skill insights:**
   - `description_truncated_pct >= 90.0`: skill insight confidence **must be `LOW`**.
   - `70.0 <= description_truncated_pct < 90.0`: skill insight confidence is capped at **maximum `MEDIUM`** (and remains `LOW` if quantity, coverage, or consistency do not meet `MEDIUM`).
   - `description_truncated_pct < 70.0`: **no truncation-based cap** applies.
5. **Predicted salaries are not employer-disclosed evidence (Explicit Predicted-Heavy Rule):**
   - Salary-bearing postings must be partitioned strictly into **employer-disclosed** (`salary_is_predicted is False`), **predicted** (`salary_is_predicted is True`), and **unknown classification** (`salary_is_predicted is None`).
   - Neither predicted nor unknown-classification salaries ever count toward `disclosed_salary_count` or `disclosure_pct`. Consequently, if `disclosed_salary_count < 10` or `disclosure_pct < 40.0%` (e.g., `92%` predicted in the US Austin probe), compensation confidence **must remain `LOW`**.
   - **Predicted-heavy threshold (`Decision D-12` Approved):** Let `salary_available_count` be the total number of analysed postings containing valid numeric salary data (`salary_min` or `salary_max` present), regardless of prediction classification (`False`/`True`/`None`) or pay-period eligibility (`annual`/`monthly`/`hourly`/`unknown`). Compensation evidence is classified as **predicted-heavy** whenever `salary_available_count > 0` and `(predicted_salary_count + unknown_classification_salary_count) / salary_available_count > 0.25`. Even if verified `disclosed_salary_count >= 30` and verified disclosed coverage `>= 70.0%`, predicted-heavy compensation evidence is capped at **`MEDIUM`** (never `HIGH`). Meanwhile, verified disclosed compensation coverage continues to use only verified, usable employer-disclosed postings (`signal_bearing_count`) in its numerator—excluding records with unknown pay periods.
6. **Unknown salary metadata cannot raise confidence:** Postings with `salary_is_predicted is None` or `salary_period == "unknown"` must never strengthen compensation confidence or count toward verified compensation coverage.
7. **Contradictory or widely dispersed evidence blocks `HIGH`:** Even if `n >= 30` and coverage `>= 70%`, `"weak"` consistency forces `LOW` (and `"moderate"` caps at `MEDIUM`).
8. **Degraded modes enforce `LOW`:** Both `analysis_mode == "degraded_sparse"` and `analysis_mode == "degraded_zero"` (or `degraded_mode=True`) strictly enforce `LOW` on `overall_confidence` and all insights.
9. **No LLM confidence inflation:** The LLM may never override deterministic confidence tags upward based on persuasive phrasing.

---

## 5. Overall Brief Confidence (`TalentMarketBrief.overall_confidence`)

Overall brief confidence must be deterministic, conservative, reproducible, and immune to single-metric masking (where one high-volume count hides broken compensation or truncated skill data):

### Deterministic Core-Dimension & Overall Aggregation Rules (`Decision D-12 — Approved`)
1. **Degraded-mode override:** If `analysis_mode in {"degraded_sparse", "degraded_zero"}` or `degraded_mode is True` or `len(filtered_postings) < 10`, `overall_confidence = "LOW"`.
2. **Core-dimension aggregation (Demand, Compensation, Skills):** Each of the three core dimensions may produce one or multiple findings (`MarketInsight` tags):
   - **Conservative minimum rule:** A core dimension's aggregated tag equals the **lowest** confidence tag among all findings belonging to that dimension (`"LOW" < "MEDIUM" < "HIGH"`). This guarantees that one strong finding (e.g., high total posting volume) cannot conceal a weak finding within the same dimension (e.g., stale multi-year recency outliers or poor employer coverage).
   - **Missing/unavailable dimension handling:** If a core dimension has zero findings (e.g., `0%` salary data or skipped extraction), its dimension tag defaults deterministically to **`"LOW"`**.
3. **Overall brief confidence gate (`D-12`):** Let `core_dimension_tags` be the three aggregated tags `[demand_tag, compensation_tag, skills_tag]` and `all_insight_tags` be all individual `MarketInsight.confidence` tags:
   - **`HIGH`** requires:
     - All three core analytical dimensions (`Demand`, `Compensation`, `Skills`) are **`HIGH`** (which implies `len(filtered_postings) >= 30`, with majority `>= 50%` of individual `MarketInsight` items `HIGH` when insights are present).
   - **`MEDIUM`** requires:
     - `len(filtered_postings) >= 10`, AND
     - At least two of the three core analytical dimensions (`>= 2/3`) are **`MEDIUM` or `HIGH`** (i.e., at most `1` of `3` core dimensions is `LOW`).
   - **`LOW`** applies in all other cases (including when `2` or `3` core dimensions are `LOW`, or `len(filtered_postings) < 10`, or degraded modes apply).
4. **One-way safety invariant:** Narrative generation (`BriefGenerator`) may downgrade confidence if material limitations are detected, but may **never** upgrade `overall_confidence` above `ConfidenceFactors.recommended_baseline_confidence`.

---

## 6. Illustrative Scenarios

### Scenario 1 — High-Volume, High-Coverage, Consistent Skill Evidence
- **Inputs:** `45` unique relevant postings analysed (`eligible_count = 45`, `degraded_mode=False`); `42` postings have usable skill text (`signal_bearing_count = 42`, coverage = `42 / 45 = 93.3%`, `description_truncated_pct = 20.0% < 70.0%`), `35` postings explicitly require `SQL` (`supporting_count = 35`), consistency = `"strong"`.
- **Classification:** **`HIGH`**
- **Reasoning:** Satisfies all three conjunctive gates (`supporting_count = 35 >= 30`, coverage `93.3% >= 70%`, consistency `"strong"`), with `description_truncated_pct < 70.0%` (no truncation cap).

### Scenario 2 — Moderate Evidence with Mixed Findings
- **Inputs:** `40` unique relevant postings analysed (`eligible_count = 40`); `18` postings disclose comparable annual salaries (`signal_bearing_count = 18`, coverage = `18 / 40 = 45.0%`, `predicted_salary_count = 0`, `unknown_classification_salary_count = 0`), `16` postings support a specific senior-band finding (`supporting_count = 16`), IQR dispersion ratio = `0.68` -> consistency = `"moderate"`.
- **Classification:** **`MEDIUM`**
- **Reasoning:** Finding quantity `16 >= 10` (below `30`), disclosed coverage `45.0% >= 40%` (below `70%`), and consistency is `"moderate"`.

### Scenario 3 — Niche Role with Very Few Postings
- **Inputs:** `4` unique relevant postings retained after 2 broadening retries (`eligible_count = 4`, `analysis_mode="degraded_sparse"`). All `4` have usable text (`signal_bearing_count = 4`, coverage = `100.0%`) and mention `Rust` (`supporting_count = 4`), consistency = `"strong"`.
- **Classification:** **`LOW`**
- **Reasoning:** Fails the hard `supporting_count < 10` gate (`4 < 10`) and runs in `degraded_sparse` mode.

### Scenario 4 — High Posting Count but Severe Description Truncation
- **Inputs:** `42` unique relevant postings analysed (`eligible_count = 42`); `40` have non-empty snippets (`signal_bearing_count = 40`, coverage = `95.2%`), `32` snippets mention `Python` (`supporting_count = 32`), `consistency = "strong"`, **and** `description_truncated_pct = 95.0%` (`>= 90.0%`).
- **Classification:** **`LOW`**
- **Reasoning:** Under the deterministic truncation rule (`description_truncated_pct >= 90.0%`), skill insight confidence is deterministically **`LOW`** regardless of posting count (`32`) or snippet coverage (`95.2%`).

### Scenario 5 — Compensation Analysis with Low Disclosure or Uncertain Metadata
- **Inputs:** `50` unique relevant postings analysed (`eligible_count = 50`, mirroring the US Austin probe pattern): `50/50` have numeric salary fields (`salary_available_count = 50`), where `46` have `salary_is_predicted=True`, `2` have `salary_is_predicted=None` (`unknown_classification_salary_count = 2`), and only `2` have `salary_is_predicted=False` (`signal_bearing_count = disclosed_salary_count = 2`, `supporting_count = 2`, `disclosure_pct = 2 / 50 = 4.0%`). Non-disclosed share = `(46 + 2) / 50 = 96.0% > 25.0%`.
- **Classification:** **`LOW`**
- **Reasoning:** Safeguards 5 and 6 exclude predicted (`46`) and unknown (`2`) records from verified employer-disclosed evidence. Disclosed quantity (`2 < 10`) and disclosed coverage (`4.0% < 40%`) immediately enforce `LOW`, and the `96.0% > 25.0%` non-disclosed share independently classifies the sample as predicted-heavy (blocking `HIGH`).

---

## 7. Implementation Guidance

### 7.1 Decision Tree (Mermaid)

```mermaid
flowchart TD
    Start(["Evaluate Finding (supporting_count, signal_bearing_count, eligible_count, consistency, trunc_pct, pred_heavy, degraded)"]) --> DegCheck{"degraded OR eligible <= 0 OR supporting_count < 10 OR consistency == weak OR (skill AND trunc_pct >= 90.0)?"}
    DegCheck -- "Yes" --> LowOut(["Return LOW"])
    DegCheck -- "No" --> HighGate{"supporting_count >= 30 AND cov_pct >= 70.0 AND consistency == strong AND not (skill AND trunc_pct >= 70.0) AND not (comp AND pred_heavy)?"}
    HighGate -- "Yes" --> HighOut(["Return HIGH"])
    HighGate -- "No" --> MedGate{"supporting_count >= 10 AND cov_pct >= 40.0 AND consistency in (strong, moderate)?"}
    MedGate -- "Yes" --> MedOut(["Return MEDIUM"])
    MedGate -- "No" --> LowOut
```

### 7.2 Deterministic Classification Pseudocode

```python
from typing import Literal

ConfidenceLevel = Literal["HIGH", "MEDIUM", "LOW"]
ConsistencyLevel = Literal["strong", "moderate", "weak"]
_CONFIDENCE_RANK: dict[ConfidenceLevel, int] = {"LOW": 0, "MEDIUM": 1, "HIGH": 2}


def classify_compensation_consistency(
    p25_salary: float | None,
    median_salary: float | None,
    p75_salary: float | None,
) -> ConsistencyLevel:
    """Deterministically evaluate salary consistency with zero/None fallback."""
    if (
        median_salary is None
        or p25_salary is None
        or p75_salary is None
        or median_salary <= 0.0
        or p75_salary < p25_salary
    ):
        return "weak"

    iqr_ratio = (p75_salary - p25_salary) / median_salary
    if iqr_ratio <= 0.50:
        return "strong"
    if iqr_ratio <= 1.00:
        return "moderate"
    return "weak"


def classify_skill_consistency(
    top_technical_skill_share_of_usable_pct: float | None,
    usable_postings_count: int,
    *,
    description_truncated_pct: float = 0.0,
    has_material_extraction_caveat: bool = False,
    has_coherent_recurring_skills: bool = False,
) -> ConsistencyLevel:
    """Deterministically evaluate skill consensus across usable postings (D-12).

    Moderate consistency applies when either:
    1. At least one technical skill appears in >=25.0% but <50.0% of usable postings
       (or >=50.0% when moderate truncation/extraction caveats apply); OR
    2. Multiple recurring technical skills form a reasonably coherent pattern
       (``has_coherent_recurring_skills=True``), even if no individual skill reaches 25.0%.
    """
    if (
        usable_postings_count <= 0
        or top_technical_skill_share_of_usable_pct is None
        or description_truncated_pct >= 90.0
    ):
        return "weak"
    if top_technical_skill_share_of_usable_pct >= 50.0:
        if description_truncated_pct < 70.0 and not has_material_extraction_caveat:
            return "strong"
        return "moderate"
    if top_technical_skill_share_of_usable_pct >= 25.0 or has_coherent_recurring_skills:
        return "moderate"
    return "weak"


def classify_demand_consistency(
    employer_coverage_pct: float,
    timestamp_coverage_pct: float,
    *,
    recent_postings_share_pct: float | None = None,
    has_material_contradiction: bool = False,
) -> ConsistencyLevel:
    """Deterministically evaluate demand/employer metadata and age coherence (D-12)."""
    if (
        has_material_contradiction
        or employer_coverage_pct < 40.0
        or timestamp_coverage_pct < 40.0
    ):
        return "weak"
    coherent_recency = (
        recent_postings_share_pct is not None and recent_postings_share_pct >= 50.0
    )
    if employer_coverage_pct >= 70.0 and timestamp_coverage_pct >= 70.0 and coherent_recency:
        return "strong"
    return "moderate"


def is_compensation_predicted_heavy(
    salary_available_count: int,
    predicted_count: int,
    unknown_classification_count: int,
) -> bool:
    """True when (predicted_count + unknown_classification_count) / salary_available_count > 0.25."""
    if salary_available_count <= 0:
        return False
    non_disclosed_share = (predicted_count + unknown_classification_count) / salary_available_count
    return non_disclosed_share > 0.25


def classify_insight_confidence(
    supporting_count: int,
    signal_bearing_count: int,
    eligible_count: int,
    consistency: ConsistencyLevel,
    *,
    degraded_mode: bool = False,
    insight_kind: Literal["skill", "compensation", "demand"] = "demand",
    description_truncated_pct: float = 0.0,
    salary_available_count: int = 0,
    predicted_salary_count: int = 0,
    unknown_classification_salary_count: int = 0,
) -> ConfidenceLevel:
    """Deterministically classify confidence using separate quantity and coverage inputs."""
    if degraded_mode or eligible_count <= 0 or supporting_count < 10 or consistency == "weak":
        return "LOW"

    if signal_bearing_count <= 0:
        return "LOW"

    # Coverage always uses insight-specific signal_bearing_count / eligible_count * 100
    coverage_pct = (signal_bearing_count / eligible_count) * 100.0

    # Deterministic truncation rules for skill insights
    max_allowed: ConfidenceLevel = "HIGH"
    if insight_kind == "skill":
        if description_truncated_pct >= 90.0:
            return "LOW"
        if description_truncated_pct >= 70.0:
            max_allowed = "MEDIUM"

    # Predicted-heavy compensation uses explicit salary_available_count denominator
    if insight_kind == "compensation":
        if is_compensation_predicted_heavy(
            salary_available_count=salary_available_count,
            predicted_count=predicted_salary_count,
            unknown_classification_count=unknown_classification_salary_count,
        ):
            max_allowed = "MEDIUM"

    if (
        supporting_count >= 30
        and coverage_pct >= 70.0
        and consistency == "strong"
        and max_allowed == "HIGH"
    ):
        return "HIGH"

    if (
        supporting_count >= 10
        and coverage_pct >= 40.0
        and consistency in ("strong", "moderate")
    ):
        return "MEDIUM"

    return "LOW"


def aggregate_dimension_confidence(
    dimension_tags: list[ConfidenceLevel],
) -> ConfidenceLevel:
    """Conservatively aggregate findings within one core dimension (missing -> LOW)."""
    if not dimension_tags:
        return "LOW"
    return min(dimension_tags, key=lambda tag: _CONFIDENCE_RANK[tag])


def derive_overall_confidence(
    analysed_count: int,
    degraded_mode: bool,
    demand_tags: list[ConfidenceLevel],
    compensation_tags: list[ConfidenceLevel],
    skills_tags: list[ConfidenceLevel],
    all_insight_tags: list[ConfidenceLevel],
) -> ConfidenceLevel:
    """Conservatively derive brief-level overall_confidence without LLM override."""
    core_dimension_tags = [
        aggregate_dimension_confidence(demand_tags),
        aggregate_dimension_confidence(compensation_tags),
        aggregate_dimension_confidence(skills_tags),
    ]

    if degraded_mode or analysed_count < 10:
        return "LOW"

    low_core_count = sum(1 for tag in core_dimension_tags if tag == "LOW")
    if low_core_count > len(core_dimension_tags) / 2:
        return "LOW"
    if low_core_count > 0:
        # Prevent strong demand from masking a LOW core dimension (e.g., broken comp)
        return "MEDIUM"

    if (
        analysed_count >= 30
        and all(tag == "HIGH" for tag in core_dimension_tags)
        and (
            not all_insight_tags
            or sum(1 for t in all_insight_tags if t == "HIGH") >= (len(all_insight_tags) / 2)
        )
    ):
        return "HIGH"

    return "MEDIUM"
```

### 7.3 Mapping to Contracts & Graph State
- **`ConfidenceFactors` (`DATA_CONTRACTS` §2E.5 & `STATE_SCHEMA` §2.9 `confidence_factors`):** Populated deterministically in `analytics`:
  - `evidence_quantity` <- `len(filtered_postings)` (**overall analysed unique-posting sample**, distinct from per-insight `supporting_postings_count`)
  - `salary_disclosure_pct` <- `CompensationStats.disclosure_pct` (`disclosed_salary_count / total_postings_analysed * 100`)
  - `description_truncated_pct` <- `AgentState.truncated_description_pct`
  - `consistency_note` <- deterministic summary of compensation dispersion, skill overlap, and recency/truncation caveats
  - `recommended_baseline_confidence` <- output of `derive_overall_confidence(...)` using `aggregate_dimension_confidence(...)` for Demand, Compensation, and Skills
- **`MarketInsight.confidence` (`DATA_CONTRACTS` §2F):** Assigned from `classify_insight_confidence(...)` passing **both** the finding's own `supporting_postings_count` (`supporting_count`) **and** the insight-type-specific `signal_bearing_count` (usable skill postings for skills, verified usable employer-disclosed salary postings for compensation, identifiable company/date postings for demand/employer) over `eligible_count = len(filtered_postings)`—never substituting `ConfidenceFactors.evidence_quantity` for `supporting_count` and never defaulting `signal_bearing_count` to `supporting_count`. For compensation insights, `salary_available_count`, `predicted_salary_count`, and `unknown_classification_salary_count` are passed directly from `CompensationStats` (`DATA_CONTRACTS` §2E.3) so `is_compensation_predicted_heavy(...)` never reconstructs `salary_available_count` from `signal_bearing_count`.
- **`TalentMarketBrief.overall_confidence` & `AgentState.overall_confidence`:** Set from `ConfidenceFactors.recommended_baseline_confidence` (enforced `"LOW"` whenever `analysis_mode != "normal"`).

### 7.4 Planned Unit-Test Scenarios (`pytest`, Offline)
1. **Quantity vs. coverage separation:** `eligible_count=50`, `signal_bearing_count=42` (`84.0%` usable-text coverage), `supporting_count=18`, `consistency="strong"` -> `MEDIUM` (quantity `< 30` prevents `HIGH`, without substituting `42` for `18` or `18` for `42`); conversely, `eligible_count=50`, `signal_bearing_count=15` (`30.0%` identifiable-employer coverage), `supporting_count=15`, `consistency="strong"` -> `LOW` (coverage `< 40%`).
2. **Quantity boundaries:** `supporting_count=9`, `signal_bearing_count=45` (`90%`) -> `LOW`; `10` at `40.0%` `"moderate"` -> `MEDIUM`; `29` at `80.0%` `"strong"` -> `MEDIUM`; `30` at `70.0%` `"strong"` -> `HIGH`.
3. **Coverage boundaries:** `supporting_count=30`, `signal_bearing_count=19` out of `50` (`38.0%`) -> `LOW`; `signal_bearing_count=34` out of `50` (`68.0%`) at `supporting_count=30` `"strong"` -> `MEDIUM`; `eligible_count=0` -> `0.0%` / `LOW` without `ZeroDivisionError`.
4. **Consistency gate, zero-median fallback & skill-coherence rule:** `35` postings, `85%` coverage, `"weak"` dispersion (`>1.0` IQR/median) -> `LOW`; `"moderate"` -> `MEDIUM`; `median_salary = 0.0` (or `None` / `p75 < p25`) -> `classify_compensation_consistency` returns `"weak"` without `ZeroDivisionError` and compensation confidence returns `"LOW"` (never `"strong"`); `classify_skill_consistency` with top skill `< 25.0%` and `has_coherent_recurring_skills=True` -> `"moderate"` (while `has_coherent_recurring_skills=False` -> `"weak"`).
5. **Deterministic truncation rules:** `supporting_count=40`, `signal_bearing_count=42` (`84%` coverage), `"strong"`, `insight_kind="skill"`:
   - `description_truncated_pct = 69.9` -> `HIGH` (no truncation cap).
   - `description_truncated_pct = 70.0` or `89.9` -> `MEDIUM` (max `MEDIUM`).
   - `description_truncated_pct = 90.0` or `95.0` -> `LOW`.
6. **Predicted & unknown salary safeguard (`(predicted + unknown) / salary_available_count > 0.25`):**
   - Austin-like fixture (`46` predicted, `2` unknown, `2` disclosed out of `50`, `salary_available_count=50`) -> `signal_bearing_count=2`, `disclosure_pct=4.0%`, `(46 + 2) / 50 = 96.0% > 25%`, compensation insight -> `LOW`.
   - High disclosed count with predicted/unknown share `> 25%` (`salary_available_count=50`, `35` verified disclosed, `10` predicted + `5` unknown = `15/50 = 30.0% > 25%`, `supporting_count=35`, `signal_bearing_count=35`) -> capped at `MEDIUM` (never `HIGH`).
   - **Unknown-period disclosed salary in denominator, excluded from verified coverage:** `eligible_count=50`, `salary_available_count=50` (`35` verified annual employer-disclosed + `3` employer-disclosed with `salary_period="unknown"` + `12` predicted + `0` unknown classification), `signal_bearing_count=35` (excludes the `3` unknown-period records so verified disclosed coverage = `35 / 50 = 70.0%`, not `38 / 50 = 76.0%`), `supporting_count=35`, `consistency="strong"` -> `12 / 50 = 24.0% <= 25.0%` (not predicted-heavy) -> `HIGH` (proving the `3` unknown-period records stay in `salary_available_count` rather than shrinking the denominator to `47`, which would yield `12 / 47 = 25.5%`); conversely, with `34` verified disclosed + `4` unknown-period disclosed + `12` predicted (`salary_available_count=50`, `signal_bearing_count=34` -> `68.0% < 70%`), confidence drops to `MEDIUM` because unknown-period disclosed postings are excluded from verified coverage.
7. **Core-dimension aggregation & missing dimensions:** `demand_tags=["HIGH", "LOW"]` -> `"LOW"` (strong finding cannot conceal weak finding in same dimension); `compensation_tags=[]` (missing dimension) -> `"LOW"`.
8. **Confidence-factor ownership separation:** Brief with `ConfidenceFactors.evidence_quantity=50` where an individual insight has `supporting_postings_count=8` and `signal_bearing_count=45` -> insight receives `LOW` (`8 < 10`), proving `ConfidenceFactors.evidence_quantity` does not inflate individual findings.
9. **Degraded modes & overall masking check:** `degraded_sparse` (`n=5`) and `degraded_zero` (`n=0`) enforce `overall_confidence="LOW"`; Demand `HIGH` + Skills `HIGH` + Compensation `LOW` -> `overall_confidence="MEDIUM"`; Demand `HIGH` + Skills `LOW` + Compensation `LOW` -> `overall_confidence="LOW"`.

### 7.5 Post-Validation Recalibration Provision
Decision **D-12** locks the deterministic calibration thresholds above as the **approved engineering baseline** for Phase 6 (`Tasks 49, 51`), resolving prior blocking ambiguities. After offline integration tests and approved live sample runs are evaluated, the following constants remain eligible for explicit user-approved recalibration (distinct from official Joveo corporate standards):
1. **Truncation cutoff values (`70.0%` / `90.0%`):** Whether `>= 90.0%` truncated Adzuna snippets prove overly strict if core skills reliably appear in the first 500 characters (e.g., Bangalore probe had `94%` truncated descriptions).
2. **Compensation IQR dispersion cutoffs (`0.50` / `1.00`) and skill/demand consistency cutoffs (`50%/25%`, `70%/40%`):** Tuning bounds across diverse geographies/roles.
3. **Predicted-heavy cutoff (`25.0%`) & core-dimension masking strictness:** Whether `(predicted + unknown) / salary_available > 0.25` or `LOW` compensation capping `overall_confidence` at `MEDIUM` needs adjustment for markets with structurally low disclosure.
4. **Single-page (`<=50`) vs. multi-page (`>50`) `HIGH` threshold:** Whether `n >= 30` remains practical under the 22-call Adzuna budget (`PRD` §9.4).
