# Hiring Outlook Decision Rules Specification: Talent Market Scout Agent

| Document Metadata | Value |
| --- | --- |
| **Product Name** | Talent Market Scout Agent |
| **Organization** | Joveo (AI Enablement Intern Technical Assessment) |
| **Document Path** | `docs/HIRING_OUTLOOK_RULES.md` |
| **Authoritative Sources** | `docs/PRD.md` (§5G, §11, §11.1), `docs/DATA_CONTRACTS.md` (`TalentMarketBrief`), `docs/STATE_SCHEMA.md` (§2.9), `docs/CONFIDENCE_THRESHOLDS.md`, `docs/ARCHITECTURE.md` |
| **Target Branch** | `develop` |
| **Status** | Approved Engineering Baseline — **Decision D-13 RESOLVED (User approved)** |
| **Last Updated** | 2026-12-13 |

> **Calibration & Status Disclaimer:** Joveo's PRD (`docs/PRD.md` §11) defines the three standardized Hiring Outlook labels (`FAVOURABLE`, `COMPETITIVE`, `HARD TO FILL`) qualitatively. Under **Decision D-13 (`RESOLVED — User approved`)**, the deterministic observed-sample signal-derivation thresholds (`derive_outlook_signals()`) and classification hierarchy in this document are formally **approved engineering baselines** for Phase 6 (`Task 53`). These signals describe the **observed posting sample only**—not the entire labour market or actual candidate availability—are **not** official Joveo corporate standards, introduce **no** external salary benchmarks, and remain subject to post-validation recalibration (§12). Tasks 49–56 remain unimplemented in Python.

---

## 1. Purpose and Alignment with PRD Section 11

Section `G` of every `TalentMarketBrief` must assign **exactly one** of Joveo's three standardized Hiring Outlook classifications (`PRD` §5G, §11), preserved verbatim:

| Classification | Joveo Definition (Verbatim) |
| --- | --- |
| **`FAVOURABLE`** | Plenty of talent relative to demand; standard pay is competitive. |
| **`COMPETITIVE`** | Many employers are chasing the same profile; pay and job-ad quality matter. |
| **`HARD TO FILL`** | Scarce talent or high demand; expect longer time-to-hire or premium pay. |

Every brief must pair the selected classification with a **concise one-line justification** directly grounded in observed evidence. Because `TalentMarketBrief.hiring_outlook` requires one of these three literals in every valid brief (including degraded runs), the rules below ensure the classification is deterministic, transparent about uncertainty, and never supported by fabricated claims.

---

## 2. Evidence Inputs

Hiring Outlook evaluation draws strictly from validated state analytics and data-quality metadata—never from raw uncleaned API counts or LLM invention:

| Evidence Input | Source Field(s) (`DATA_CONTRACTS` / `STATE_SCHEMA`) | What It Signals & Integrity Constraint |
| --- | --- | --- |
| **Relevant analysed posting volume** | `DemandStats.analysed_postings_count` (`len(filtered_postings)`), `analysis_mode` | Measures observed active demand in the cleaned sample. **Never** treat Adzuna's raw index `api_total_count` (`count`) as analysed posting volume (`PRD` §9.3). |
| **Employer competition & concentration** | `DemandStats.top_employers`, `missing_company_count`, `DemandStats.newest_posting_at` / `oldest_posting_at` | Measures **employer competition** across distinct identifiable hiring firms in the **observed posting sample** (not candidate competition or actual labour supply), indicating whether many active employers are pursuing the same profile vs. demand concentrated in a few employers. |
| **Salary levels, dispersion & disclosed coverage** | `CompensationStats.median_salary`, `p25_salary`, `p75_salary`, `disclosure_pct`, `disclosed_salary_count` | Indicates pay competitiveness and spread (narrow standard band vs. wide/premium dispersion). Missing salary data must **never** be interpreted as low pay. |
| **Predicted vs. disclosed salary distinction** | `CompensationStats.predicted_salary_count`, `predicted_share_pct`, `unknown_classification_salary_count`, `salary_basis_note` | Prevents predicted pay (`salary_is_predicted=True`, e.g., `92%` in US Austin probe) or unknown metadata from being treated as verified employer-disclosed budgets. |
| **Skill requirements, frequency & specialization signals** | `TalentMarketBrief.skills` (`NormalizedSkillFrequency`), `normalized_skill_counts` | Reveals **employer demand**—distinguishing widely common skill sets from specialized, uncommon, or stacked requirements. Job postings alone cannot directly prove candidate supply scarcity, and low skill frequency or low overlap across postings does **not** independently prove scarce talent. |
| **Zero-result & low-volume signals** | `analysis_mode` (`"degraded_sparse"`, `"degraded_zero"`), `retry_count`, `broadening_history` | Distinguishes **insufficient/absent market evidence** (after max 2 broadening retries) from verified tight talent supply. Low volume alone does **not** prove `HARD TO FILL`. |
| **Confidence tags & data-quality limitations** | `TalentMarketBrief.overall_confidence`, `ConfidenceFactors`, `RunNotes.data_limitations` (`truncated_description_pct`) | Governs how assertively the one-line justification states conclusions. Confidence (`HIGH`/`MEDIUM`/`LOW`) and Hiring Outlook are **separate** concepts: `LOW` confidence constrains certainty and requires explicit directional caveats. |

---

## 3. Explicit Qualitative Decision Rules

Each classification applies when the qualitative evidence profile matches its Joveo definition:

### 3.1 `HARD TO FILL`
- **Core Signal Profile:** Job-posting data observes employer demand rather than qualified candidate supply directly. Accordingly, `HARD TO FILL` requires either:
  1. **Corroborated specialized skill requirements:** Specialized, uncommon, or stacked skill demands **combined with** corroborating elevated demand pressure or verified upward/premium compensation pressure; **or**
  2. **Strong high-demand and verified premium-pay evidence:** Independently strong high-demand pressure paired with verified premium or wide upward disclosed pay dispersion.
- **Required Guardrails:**
  - Specialized or uncommon skill requirements **alone** (without corroborating demand or verified pay pressure) must **not** trigger `HARD TO FILL`, because postings do not measure candidate supply directly.
  - Low posting volume alone must **never** trigger `HARD TO FILL`.

### 3.2 `COMPETITIVE`
- **Core Signal Profile:** Evidence shows **multiple employers actively chasing the same profile** (broad employer participation and recurring core skill overlap across postings), where standard compensation alone may not stand out unless job-ad quality, clarity, and competitive pay positioning are emphasized.
- **Conservative Neutral Baseline:** Also serves as the conservative directional fallback when market evidence is mixed, incomplete, or insufficient to establish either abundant supply (`FAVOURABLE`) or verified scarcity (`HARD TO FILL`).

### 3.3 `FAVOURABLE`
- **Core Signal Profile:** Evidence indicates **plenty of talent relative to employer demand**—moderate/manageable employer competition (no intense multi-employer bidding pressure for scarce niche stacks), commonly available core skills, and **verified employer-disclosed compensation** showing stable, standard pay alignment without premium dispersion pressure.
- **Required Guardrail:** Cannot be assigned when evidence is missing, heavily degraded (`degraded_zero`), or lacks verified compensation/demand support (`FAVOURABLE` makes an affirmative claim that talent is plentiful and standard pay is competitive, which requires positive supporting evidence).

---

## 4. Deterministic Decision Hierarchy for Conflicting Evidence

When signals conflict (e.g., high posting volume alongside missing salary disclosure, or moderate volume alongside scarce specialized skills), the classifier applies the following strict **top-down deterministic precedence**:

```mermaid
flowchart TD
    Start(["Evaluate OutlookSignals + analysis_mode + overall_confidence"]) --> ZeroCheck{"analysis_mode == degraded_zero?"}
    ZeroCheck -- "Yes (0 postings)" --> ZeroFallback["Assign COMPETITIVE (Conservative Fallback) + LOW-Confidence No-Data Justification"]
    ZeroCheck -- "No (>0 postings)" --> HardCheck{"(Specialized Skills AND (High Demand OR Verified Pay Pressure)) OR (High Demand AND Verified Premium/Wide Pay)?"}

    HardCheck -- "Yes (Corroborated)" --> HardOut["Assign HARD TO FILL (+ Caveat if LOW Confidence / Missing Pay)"]
    HardCheck -- "No" --> CompCheck{"Multi-Employer Competition for Overlapping Profile OR Conflicting/Incomplete Core Signals?"}

    CompCheck -- "Yes" --> CompOut["Assign COMPETITIVE (+ Caveat if LOW Confidence / Missing Pay)"]
    CompCheck -- "No" --> FavCheck{"Manageable Demand + Common Skills + Verified Standard Pay Alignment?"}

    FavCheck -- "Yes (Positive Evidence)" --> FavOut["Assign FAVOURABLE (+ Caveat if LOW Confidence)"]
    FavCheck -- "No (Insufficient Positive Proof)" --> CompOut
```

### Precedence Rules Explained
1. **Zero-Posting Fallback First (`degraded_zero`):** With `0` analysed postings, there is zero empirical evidence to prove either abundant supply (`FAVOURABLE`) or scarce supply (`HARD TO FILL`). The classifier assigns `COMPETITIVE` as a neutral baseline fallback, paired with `overall_confidence="LOW"` and an explicit caveat that zero postings were found.
2. **Corroborated `HARD TO FILL` Takes Priority Over Generic Competition:** Because job postings reflect employer demand rather than candidate supply, specialized skill requirements alone do not prove scarce talent. `HARD TO FILL` wins only when specialized skill requirements are corroborated by elevated demand or verified compensation pressure, or when independently strong high demand is paired with verified premium/wide pay pressure (never from low volume alone).
3. **Multi-Employer Competition & Unresolved Conflict Route to `COMPETITIVE`:** When multiple employers target overlapping standard skills, OR when demand/supply signals conflict or lack verified salary support (preventing confirmation of `FAVOURABLE`), `COMPETITIVE` is selected deterministically.
4. **`FAVOURABLE` Requires Affirmative Support:** Assigned **only** when employer competition is manageable, requested skills are broadly standard, and verified compensation/demand signals are present without scarcity or pay-premium pressure.

---

## 5. Evidence Requirements and Justification Rules

Every brief's `hiring_outlook_justification` (`PRD` §5G) must obey five strict rules:
1. **Single-line format:** Exactly one concise sentence (no multi-paragraph commentary or newline breaks).
2. **Strictly grounded in state metrics:** May cite only observed counts/facts from `DemandStats`, `CompensationStats`, `skills`, and `RunNotes` (never inventing hiring timelines in weeks/days, salary premiums, or unseen competitors).
3. **Confidence-aligned tone:**
   - When `overall_confidence == "HIGH"`: Direct evidence-backed statement (e.g., citing employer competition, skill overlap, and pay consistency).
   - When `overall_confidence == "MEDIUM"`: Must reference the relevant caveat (e.g., partial salary disclosure or snippet truncation).
   - When `overall_confidence == "LOW"`: **Must explicitly mark the outlook as directional/inconclusive** due to thin, degraded, or unverified evidence—never phrasing a `LOW`-confidence brief as a settled market verdict.
4. **No fabricated compensation or supply claims:** If disclosed salaries are absent (`disclosed_salary_count == 0`), the justification must explicitly note limited/missing disclosed pay rather than inferring "low pay" or "premium pay."
5. **Adzuna count clarity:** Never cite `api_total_count` as the number of analysed postings.

---

## 6. Handling Missing, Sparse, Contradictory, or Unreliable Evidence

| Evidence Condition | Deterministic Handling Rule |
| --- | --- |
| **Missing salary data** (`disclosed_salary_count == 0` or low disclosure) | **Never** treat missing salary as low pay or cheap talent. Disallow `FAVOURABLE` if standard pay competitiveness cannot be verified; route to `COMPETITIVE` (or `HARD TO FILL` only if independent skill/demand scarcity evidence is strong) and explicitly mention missing disclosed pay in the justification. |
| **Predicted-heavy or unknown salary metadata** | Exclude `salary_is_predicted=True` and `None` from verified employer-disclosed compensation evidence (`CONFIDENCE_THRESHOLDS` §4.5). Do not cite predicted pay as proof of standard or premium employer budgets in the outlook justification. |
| **Low posting volume alone** | Low volume does **not** automatically equal `HARD TO FILL`. Distinguish genuine scarce-skill/high-pressure evidence from narrow search scope, regional size, or incomplete Adzuna coverage. |
| **Truncated descriptions** | When `description_truncated_pct` limits skill visibility, avoid claiming rare/scarce multi-skill requirements unless clearly evidenced in visible text; reflect uncertainty via lowered confidence (`CONFIDENCE_THRESHOLDS` §4.4). |
| **Contradictory demand/supply signals** | Follow Section 4 precedence: conflicting signals that prevent clear `HARD TO FILL` or `FAVOURABLE` resolution fall deterministically to `COMPETITIVE` with `MEDIUM`/`LOW` confidence and a transparent justification note. |
| **Confidence vs. Outlook separation** | `overall_confidence` measures *evidence reliability* (`HIGH`/`MEDIUM`/`LOW`), whereas `hiring_outlook` measures *market conditions* (`FAVOURABLE`/`COMPETITIVE`/`HARD TO FILL`). A `LOW`-confidence brief still outputs one permitted classification, but its justification must state that the assessment is directional only. |

---

## 7. Degraded-Mode Handling (`degraded_sparse`, `degraded_zero`)

### 7.1 `degraded_sparse` (`> 0` relevant postings after max 2 retries)
- `overall_confidence` is enforced as `"LOW"` (`CONFIDENCE_THRESHOLDS` §4.8).
- Evaluate whatever sparse signals exist using the Section 4 hierarchy:
  - If visible postings show specialized skill requirements **corroborated by** elevated demand or verified premium/wide pay pressure, `HARD TO FILL` may be assigned with an explicit `LOW`-confidence directional caveat noting potential hiring friction rather than claiming proven scarcity.
  - If visible postings show uncorroborated specialized skills, multiple employers competing for common skills, or mixed/incomplete signals, assign `COMPETITIVE` with a `LOW`-confidence directional caveat.
  - Because evidence is sparse (`degraded_sparse`), avoid asserting `FAVOURABLE` without positive multi-signal support; when uncertain, default to `COMPETITIVE`.

### 7.2 `degraded_zero` (`0` relevant postings after max 2 retries)
- `overall_confidence` is enforced as `"LOW"`.
- Skill extraction and posting-dependent compensation statistics are skipped (`ARCHITECTURE` §2–§3).
- **Deterministic Classification:** Assign **`COMPETITIVE`** as the conservative baseline fallback (avoiding both unverified `FAVOURABLE` abundance claims and unverified `HARD TO FILL` conclusions derived solely from zero results).
- **Mandatory Justification Rule:** The one-line justification must explicitly state that **`0` relevant postings were retrieved after broadening retries, leaving insufficient evidence to verify market supply or pay (`LOW` confidence; directional fallback only).**

---

## 8. Illustrative Scenarios

*(Note: Scenarios below use qualitative evidence profiles aligned with `PRD` §11 without inventing numerical thresholds.)*

| # | Scenario | Observed Evidence Profile | Assigned Outlook | Confidence | Illustrative One-Line Justification |
| --- | --- | --- | --- | --- | --- |
| **1** | **Abundant talent with manageable employer competition** | Normal sample; manageable employer concentration, broadly common core skills (`SQL`, `Excel`), and consistent employer-disclosed pay aligned around standard market median. | **`FAVOURABLE`** | `HIGH` | *Broadly standard skill requirements, manageable employer competition, and consistent disclosed compensation indicate sufficient talent supply at standard pay.* |
| **2** | **High employer competition for common skills** | Normal sample; many distinct employers hiring for overlapping core skills (e.g., `SQL`, `Python`, `Power BI`) with varied pay bands across firms. | **`COMPETITIVE`** | `MEDIUM` / `HIGH` | *Multiple employers are actively competing for overlapping analyst skill sets across the analysed postings, making clear pay positioning and job-ad quality essential.* |
| **3** | **Specialized requirements with strong demand** | Normal sample with strong demand for specialized/stacked skills corroborated by elevated hiring demand and upward/wide disclosed salary spread. | **`HARD TO FILL`** | `MEDIUM` / `HIGH` | *Specialized requirements, elevated hiring demand, and wide upward disclosed salary dispersion suggest potential hiring friction and competitive pay pressure.* |
| **4** | **High posting volume, weak salary disclosure** | Normal posting volume with multiple competing employers, but `0%` or very low employer-disclosed compensation (or heavily predicted pay in US markets). | **`COMPETITIVE`** | `LOW` / `MEDIUM` | *Directional assessment: active multi-employer hiring is observed across analysed postings, though limited disclosed compensation prevents verifying pay competitiveness.* |
| **5** | **Zero or very few relevant postings** | **Case 5a (`degraded_zero`):** `0` postings after 2 retries (e.g., niche role/city).<br>**Case 5b (`degraded_sparse`):** `3` postings showing specialized stack without demand/pay corroboration. | **5a:** `COMPETITIVE`<br>**5b:** `COMPETITIVE` *(or `HARD TO FILL` only if corroborated)* | `LOW` | **5a:** *Zero relevant postings were retrieved after broadening retries, providing insufficient evidence to confirm market supply or pay (`LOW` confidence).*<br>**5b:** *Directional only (`LOW` confidence): sparse postings note specialized skill requirements without corroborating demand or pay pressure, so candidate supply cannot be confirmed.* |
| **6** | **Conflicting demand and supply signals** | High employer concentration (one firm accounts for most postings) alongside mixed standard/niche skills and wide salary dispersion with partial disclosure. | **`COMPETITIVE`** | `MEDIUM` | *Mixed employer concentration and dispersed compensation across partial disclosures indicate a competitive market where job-ad differentiation and transparent pay matter.* |

---

## 9. Deterministic Classification Pseudocode

```python
from dataclasses import dataclass
from typing import Literal

HiringOutlook = Literal["FAVOURABLE", "COMPETITIVE", "HARD TO FILL"]
ConfidenceLevel = Literal["HIGH", "MEDIUM", "LOW"]
AnalysisMode = Literal["normal", "degraded_sparse", "degraded_zero"]
QualitativeLevel = Literal["low", "moderate", "high", "unknown"]
PayPressureLevel = Literal["standard", "competitive_spread", "premium_or_wide", "unknown"]


### 9.1 Approved Deterministic Signal Derivation (`Decision D-13 — RESOLVED: User approved`)

All `OutlookSignals` fields are computed strictly from the **observed posting sample** (`DemandStats`, `CompensationStats`, normalized `skills`, and usable coverage metadata)—describing observed employer demand and pay dispersion, **never** the entire labour market or actual candidate availability, and **never** consulting external salary benchmarks or predicted salaries (`salary_is_predicted=True`):

| Signal | Deterministic Derivation Rule (`D-13`) |
| --- | --- |
| **`demand_pressure`** | **`high`**: `analysed_postings_count >= 30` AND `recent_postings_share_pct >= 70.0%`<br>**`moderate`**: `analysed_postings_count >= 10` AND `recent_postings_share_pct >= 40.0%` (and not high)<br>**`low`**: below moderate criteria (including unavailable/insufficient recency coverage) |
| **`employer_competition`** | Evaluates **employer competition** (distinct hiring employers chasing the profile, distinct from candidate competition):<br>**`high`**: `identifiable_employers >= 5` AND `top_employer_share_pct <= 20.0%`<br>**`moderate`**: `identifiable_employers >= 3` AND `top_employer_share_pct <= 40.0%` (and not high)<br>**`low`**: below moderate criteria |
| **`skill_specialization_signal`** | Uses primary normalized **technical** skills only (`TalentMarketBrief.skills`, excluding soft skills under `D-03`):<br>**`high`**: `>= 2` distinct technical skills each occur in `>= 20.0%` of analysed postings, with sufficient usable extraction evidence<br>**`moderate`**: `>= 1` technical skill occurs in `>= 20.0%`, with usable extraction evidence, when `high` criteria are not met<br>**`low`**: no technical skill reaches `20.0%`, or extraction evidence is insufficient |
| **`compensation_pressure`** | Uses **strictly employer-disclosed, closed-range (`D-05`, `D-10`)** compensation statistics—**never** predicted or unknown-classification salaries:<br>**`premium_or_wide`**: valid quartiles & `median_salary > 0` AND `(p75_salary - p25_salary) / median_salary > 1.00`<br>**`competitive_spread`**: valid quartiles & `median_salary > 0` AND `0.50 < (p75_salary - p25_salary) / median_salary <= 1.00`<br>**`standard`**: valid quartiles & `median_salary > 0` AND `(p75_salary - p25_salary) / median_salary <= 0.50`<br>**`unknown`**: unavailable/invalid quartiles, `median_salary <= 0`, or insufficient eligible disclosed salary evidence |
| **`has_positive_evidence_of_abundance`** | **`True` ONLY when all 6 conditions hold:** (1) `analysed_postings_count >= 30`, (2) `identifiable_employers >= 5`, (3) `employer_competition == "low"`, (4) `demand_pressure == "low"`, (5) `skill_specialization_signal == "low"`, AND (6) skill and employer evidence is sufficiently complete (`employer_coverage_pct >= 40.0%` and `usable_skill_coverage_pct >= 40.0%`, non-degraded). **Otherwise `False`.** |

```python
@dataclass(frozen=True)
class OutlookSignals:
    """Observed-sample evidence profile derived deterministically under Decision D-13.

    Signals characterize the observed job-posting sample only—not the broader
    labour market or actual candidate availability.
    """

    analysis_mode: AnalysisMode
    overall_confidence: ConfidenceLevel
    demand_pressure: QualitativeLevel
    employer_competition: QualitativeLevel
    skill_specialization_signal: QualitativeLevel
    compensation_pressure: PayPressureLevel
    has_verified_disclosed_pay: bool
    has_positive_evidence_of_abundance: bool


def derive_outlook_signals(
    *,
    analysis_mode: AnalysisMode,
    overall_confidence: ConfidenceLevel,
    analysed_postings_count: int,
    recent_postings_share_pct: float | None,
    identifiable_employers_count: int,
    top_employer_share_pct: float | None,
    employer_coverage_pct: float,
    technical_skill_shares_pct: list[float],
    usable_skill_coverage_pct: float,
    usable_skill_postings_count: int,
    p25_salary: float | None,
    median_salary: float | None,
    p75_salary: float | None,
    verified_disclosed_salary_count: int,
    min_disclosed_for_band: int = 3,
) -> OutlookSignals:
    """Deterministically map Phase 5 stats to OutlookSignals under Decision D-13."""
    # 1. Demand pressure
    if (
        analysed_postings_count >= 30
        and recent_postings_share_pct is not None
        and recent_postings_share_pct >= 70.0
    ):
        demand_pressure: QualitativeLevel = "high"
    elif (
        analysed_postings_count >= 10
        and recent_postings_share_pct is not None
        and recent_postings_share_pct >= 40.0
    ):
        demand_pressure = "moderate"
    else:
        demand_pressure = "low"

    # 2. Employer competition (dispersed hiring demand across distinct employers)
    if (
        identifiable_employers_count >= 5
        and top_employer_share_pct is not None
        and top_employer_share_pct <= 20.0
    ):
        employer_competition: QualitativeLevel = "high"
    elif (
        identifiable_employers_count >= 3
        and top_employer_share_pct is not None
        and top_employer_share_pct <= 40.0
    ):
        employer_competition = "moderate"
    else:
        employer_competition = "low"

    # 3. Skill specialization (normalized technical skills only; D-03)
    sufficient_skill_evidence = (
        analysed_postings_count > 0
        and usable_skill_postings_count >= 10
        and usable_skill_coverage_pct >= 40.0
    )
    if not sufficient_skill_evidence:
        skill_specialization: QualitativeLevel = "low"
    else:
        skills_at_20pct = sum(1 for share in technical_skill_shares_pct if share >= 20.0)
        if skills_at_20pct >= 2:
            skill_specialization = "high"
        elif skills_at_20pct >= 1:
            skill_specialization = "moderate"
        else:
            skill_specialization = "low"

    # 4. Compensation pressure (disclosed-only closed ranges; D-05, D-10)
    has_valid_disclosed_quartiles = (
        verified_disclosed_salary_count >= min_disclosed_for_band
        and median_salary is not None
        and p25_salary is not None
        and p75_salary is not None
        and median_salary > 0.0
        and p75_salary >= p25_salary
    )
    if not has_valid_disclosed_quartiles:
        compensation_pressure: PayPressureLevel = "unknown"
    else:
        assert median_salary is not None and p25_salary is not None and p75_salary is not None
        iqr_ratio = (p75_salary - p25_salary) / median_salary
        if iqr_ratio > 1.00:
            compensation_pressure = "premium_or_wide"
        elif iqr_ratio > 0.50:
            compensation_pressure = "competitive_spread"
        else:
            compensation_pressure = "standard"

    # 5. Affirmative positive evidence of abundance (all 6 required for FAVOURABLE eligibility)
    sufficient_completeness = (
        employer_coverage_pct >= 40.0 and usable_skill_coverage_pct >= 40.0
    )
    positive_abundance = (
        analysis_mode != "degraded_zero"
        and analysed_postings_count >= 30
        and identifiable_employers_count >= 5
        and employer_competition == "low"
        and demand_pressure == "low"
        and skill_specialization == "low"
        and sufficient_completeness
    )

    return OutlookSignals(
        analysis_mode=analysis_mode,
        overall_confidence=overall_confidence,
        demand_pressure=demand_pressure,
        employer_competition=employer_competition,
        skill_specialization_signal=skill_specialization,
        compensation_pressure=compensation_pressure,
        has_verified_disclosed_pay=has_valid_disclosed_quartiles,
        has_positive_evidence_of_abundance=positive_abundance,
    )
```


def classify_hiring_outlook(signals: OutlookSignals) -> HiringOutlook:
    """Deterministically assign one Joveo Hiring Outlook from qualitative signals."""
    # 1. Zero-posting degraded path: never fabricate scarcity or abundance from 0 results
    if signals.analysis_mode == "degraded_zero":
        return "COMPETITIVE"

    # 2. Evidence-backed HARD TO FILL: specialized skills require corroborating demand
    #    or verified pay pressure; never triggered by specialized skills or low volume alone
    has_corroborated_specialized_demand = (
        signals.skill_specialization_signal == "high"
        and (
            signals.demand_pressure == "high"
            or (
                signals.compensation_pressure == "premium_or_wide"
                and signals.has_verified_disclosed_pay
            )
        )
    )
    has_high_demand_pay_pressure = (
        signals.demand_pressure == "high"
        and signals.compensation_pressure == "premium_or_wide"
        and signals.has_verified_disclosed_pay
    )
    if has_corroborated_specialized_demand or has_high_demand_pay_pressure:
        return "HARD TO FILL"

    # 3. Competitive / conflicting / incomplete-evidence gate
    if (
        signals.employer_competition in ("moderate", "high")
        or signals.compensation_pressure == "competitive_spread"
        or not signals.has_verified_disclosed_pay
        or signals.analysis_mode == "degraded_sparse"
    ):
        return "COMPETITIVE"

    # 4. FAVOURABLE requires affirmative evidence of plenty of talent + standard pay
    if (
        signals.has_positive_evidence_of_abundance
        and signals.demand_pressure == "low"
        and signals.employer_competition == "low"
        and signals.skill_specialization_signal == "low"
        and signals.compensation_pressure == "standard"
        and signals.has_verified_disclosed_pay
    ):
        return "FAVOURABLE"

    # Conservative fallback for any remaining ambiguous combinations
    return "COMPETITIVE"


def build_outlook_justification(
    outlook: HiringOutlook,
    signals: OutlookSignals,
    analysed_count: int,
) -> str:
    """Build a deterministic one-line fallback/baseline justification string."""
    if signals.analysis_mode == "degraded_zero" or analysed_count == 0:
        return (
            "Zero relevant postings were retrieved after search broadening retries, "
            "providing insufficient evidence to confirm market supply or pay (LOW confidence)."
        )

    caveat = (
        "Directional assessment (LOW confidence): "
        if signals.overall_confidence == "LOW"
        else ""
    )
    pay_note = (
        "with verified disclosed pay data"
        if signals.has_verified_disclosed_pay
        else "with limited or unverified disclosed compensation"
    )

    if outlook == "HARD TO FILL":
        has_specialized = signals.skill_specialization_signal == "high"
        has_high_demand = signals.demand_pressure == "high"
        has_verified_pay_pressure = (
            signals.compensation_pressure == "premium_or_wide"
            and signals.has_verified_disclosed_pay
        )
        if has_specialized and has_high_demand and has_verified_pay_pressure:
            return (
                f"{caveat}Specialized skill requirements, elevated hiring demand, and verified "
                f"upward disclosed pay pressure across {analysed_count} analysed postings "
                f"suggest potential hiring friction."
            )
        if has_specialized and has_high_demand:
            return (
                f"{caveat}Specialized skill requirements and elevated hiring demand across "
                f"{analysed_count} analysed postings ({pay_note}) suggest potential hiring friction."
            )
        if has_specialized and has_verified_pay_pressure:
            return (
                f"{caveat}Specialized skill requirements and verified upward disclosed pay "
                f"pressure across {analysed_count} analysed postings suggest potential hiring friction."
            )
        if has_high_demand and has_verified_pay_pressure:
            return (
                f"{caveat}Elevated hiring demand and verified upward disclosed pay pressure across "
                f"{analysed_count} analysed postings suggest potential hiring friction."
            )
        return (
            f"{caveat}Insufficient corroborated signals across {analysed_count} analysed postings "
            f"({pay_note}) to substantiate hiring friction; interpret this outlook with caution."
        )
    if outlook == "FAVOURABLE":
        return (
            f"{caveat}Manageable employer competition and standard skill/pay signals across "
            f"{analysed_count} analysed postings indicate sufficient talent relative to demand."
        )
    return (
        f"{caveat}Employer competition and market signals across {analysed_count} analysed "
        f"postings ({pay_note}) make competitive pay and clear job-ad positioning important."
    )
```

---

## 10. Mapping to Contracts and Graph State

- **`AgentState` (`STATE_SCHEMA` §2.9):**
  - `hiring_outlook`: Written by `brief_generator` (or deterministic outlook helper invoked before/within `brief_generator`), constrained to `Literal["FAVOURABLE", "COMPETITIVE", "HARD TO FILL"]`.
  - `hiring_outlook_justification`: Written alongside `hiring_outlook` as a single-line string (`\n` disallowed/stripped).
  - Reads `analysis_mode`, `overall_confidence`, `demand_stats`, `compensation_stats`, and `normalized_skill_counts`.
- **`TalentMarketBrief` (`DATA_CONTRACTS` §2F):**
  - `TalentMarketBrief.hiring_outlook` receives the validated literal (`PRD` Section `G`).
  - `TalentMarketBrief.hiring_outlook_justification` receives the concise one-line evidence-backed justification (`PRD` Section `G`), rendered in both JSON and Markdown (`report_renderer`).
  - **Contract Rule:** Even when Gemini authors polished narrative wording for `hiring_outlook_justification` from verified metrics, the selected `hiring_outlook` label must match `classify_hiring_outlook(signals)` and must never contradict `overall_confidence` or fabricate absent pay/scarcity facts.

---

## 11. Planned Offline Unit-Test Scenarios (`pytest`)

1. **All permitted literals & single-line check:** Verify `classify_hiring_outlook` always returns one of `{"FAVOURABLE", "COMPETITIVE", "HARD TO FILL"}` and `build_outlook_justification` contains no newlines (`"\n" not in text`) and is non-empty.
2. **Zero-posting degraded path (`degraded_zero`):** `analysis_mode="degraded_zero"`, `analysed_count=0`, `overall_confidence="LOW"` -> returns `"COMPETITIVE"` (not `"HARD TO FILL"` and not `"FAVOURABLE"`), with justification explicitly stating zero postings and `LOW` confidence.
3. **Low-volume alone does not prove `HARD TO FILL`:** `degraded_sparse` with `skill_specialization_signal="low"` and `has_verified_disclosed_pay=False` -> returns `"COMPETITIVE"` with directional `LOW`-confidence caveat, never `"HARD TO FILL"`.
4. **Abundant talent + standard disclosed pay (`FAVOURABLE`):** `analysis_mode="normal"`, `demand_pressure="low"`, `employer_competition="low"`, `skill_specialization_signal="low"`, `compensation_pressure="standard"`, `has_verified_disclosed_pay=True`, `has_positive_evidence_of_abundance=True` -> returns `"FAVOURABLE"`.
5. **Missing salary data blocks `FAVOURABLE`:** Same inputs as Test 4 except `has_verified_disclosed_pay=False` -> returns `"COMPETITIVE"` (never assumes missing pay means low/competitive standard pay), with justification noting limited/unverified disclosed compensation.
6. **Multi-employer competition (`COMPETITIVE`):** `employer_competition="high"`, `skill_specialization_signal="moderate"`, `compensation_pressure="competitive_spread"` -> returns `"COMPETITIVE"`.
7. **Specialized skills require corroboration (anti-proxy guard) & route-accurate justification:**
   - `skill_specialization_signal="high"` **alone** (with `demand_pressure="low"`, `compensation_pressure="unknown"`, `has_verified_disclosed_pay=False`) -> returns `"COMPETITIVE"`, **not** `"HARD TO FILL"`.
   - Adding corroborating `demand_pressure="high"` (without verified pay pressure) -> returns `"HARD TO FILL"`, and `build_outlook_justification` cites specialized skill requirements and elevated hiring demand **without** claiming upward/premium pay pressure.
   - Adding corroborating `compensation_pressure="premium_or_wide"` + `has_verified_disclosed_pay=True` (with `demand_pressure="low"`) -> returns `"HARD TO FILL"`, and justification cites specialized skill requirements and verified upward disclosed pay pressure.
8. **High demand + verified premium pay route (`HARD TO FILL` without specialized skills):** `demand_pressure="high"` + `compensation_pressure="premium_or_wide"` + `has_verified_disclosed_pay=True` with `skill_specialization_signal="moderate"` -> returns `"HARD TO FILL"`, and `build_outlook_justification` cites elevated hiring demand and verified upward disclosed pay pressure **without** claiming specialized skill requirements.
9. **Confidence vs. outlook separation & insufficient-evidence justification fallback:**
   - `HARD TO FILL` in `degraded_sparse` with `skill_specialization_signal="high"`, `demand_pressure="high"`, and `overall_confidence="LOW"` includes `"LOW confidence"` / directional caveat and single-line `analysed_count`.
   - Calling `build_outlook_justification("HARD TO FILL", ...)` directly with uncorroborated signals returns cautious wording explicitly identifying insufficient corroborated signals rather than fabricating demand or pay pressure.

---

## 12. Post-Validation Recalibration Provision

Under **Decision D-13 (`RESOLVED — User approved`)**, the quantitative signal-derivation boundaries (`derive_outlook_signals()`) above are formally approved engineering baselines for Phase 6 (`Task 53`), resolving prior `PRD` §11.1 / §16.2 pending ambiguity without inventing external benchmarks. Following live sample evaluation, the following calibration refinements remain eligible for explicit user-approved updates:
1. **Multi-market normalization:** Tuning `demand_pressure` and `employer_competition` cutoffs across vastly different market sizes (e.g., Tier-1 metro vs. Tier-2 city) once multi-market sample runs are evaluated.
2. **Minimum usable skill / disclosed sample tuning:** Revisiting usable extraction coverage interactions (e.g., `>=90%` snippet truncation behavior) and `degraded_zero` advisory wording based on stakeholder review.
