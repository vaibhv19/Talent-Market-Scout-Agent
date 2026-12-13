"""Deterministic JSON and Markdown brief renderer (Task 55, FR-21, NFR-08).

Transforms one validated ``TalentMarketBrief`` into matching JSON and Markdown
deliverables covering Sections A through H without performing additional math,
modifying classifications, or fabricating unsupported claims.
"""

from __future__ import annotations

from dataclasses import dataclass
import re

from talent_scout.schemas.brief import TalentMarketBrief

_MD_INLINE_ESCAPE_RE = re.compile(r"([\\`*_{}\[\]#<>])")
_MD_TABLE_ESCAPE_RE = re.compile(r"([\\`*_{}\[\]|#<>])")


@dataclass(frozen=True)
class RenderedBriefOutputs:
    """Pair of synchronized JSON and Markdown renderings from the same validated brief."""

    brief_json: str
    brief_markdown: str


def escape_markdown(text: str, *, in_table: bool = False) -> str:
    """Safely escape Markdown formatting characters and collapse table newlines."""
    normalized = str(text).replace("\r\n", "\n").replace("\r", "\n")
    if in_table:
        normalized = re.sub(r"\s*\n+\s*", " ", normalized.strip())
        return _MD_TABLE_ESCAPE_RE.sub(r"\\\1", normalized)
    return _MD_INLINE_ESCAPE_RE.sub(r"\\\1", normalized.strip())


def build_brief_slug(role: str, location: str) -> str:
    """Build a deterministic safe filename stem from ``role`` and ``location``."""
    raw = f"{role}_{location}".strip().lower()
    slug = re.sub(r"[^a-z0-9]+", "_", raw).strip("_")
    return slug or "talent_market_brief"


def render_brief_json(brief: TalentMarketBrief) -> str:
    """Serialize ``TalentMarketBrief`` cleanly as formatted UTF-8 JSON (FR-21)."""
    return brief.model_dump_json(indent=2)


def render_brief_markdown(brief: TalentMarketBrief) -> str:
    """Deterministically render ``TalentMarketBrief`` Sections A-H as Markdown."""
    demand = brief.demand_and_volume
    comp = brief.compensation
    lines: list[str] = []

    lines.append(
        f"# Talent Market Brief: {escape_markdown(brief.role)} ({escape_markdown(brief.location)})"
    )
    lines.append("")
    lines.append(f"- **Generated At (UTC):** `{brief.generated_at.isoformat()}`")
    lines.append(f"- **Analysis Mode:** `{brief.analysis_mode}`")
    lines.append(f"- **Overall Confidence:** `{brief.overall_confidence}`")
    lines.append("")

    # A. Summary
    lines.append("## A. Summary")
    lines.append("")
    lines.append(escape_markdown(brief.summary))
    lines.append("")

    # B. Demand and Volume
    lines.append("## B. Demand and Volume")
    lines.append("")
    lines.append(
        f"- **Relevant Postings Analysed:** {demand.analysed_postings_count}"
    )
    api_total_str = (
        str(demand.api_total_count) if demand.api_total_count is not None else "Unavailable"
    )
    lines.append(f"- **Raw Adzuna API Total Count (Market Context):** {api_total_str}")
    lines.append(
        f"- **Retrieval Funnel:** Fetched {demand.raw_retrieved_count}, "
        f"Duplicates removed {demand.duplicates_removed_count}, "
        f"Irrelevant removed {demand.irrelevant_removed_count}, "
        f"Missing company names {demand.missing_company_count}"
    )
    oldest_str = demand.oldest_posting_at.isoformat() if demand.oldest_posting_at else "Unavailable"
    newest_str = demand.newest_posting_at.isoformat() if demand.newest_posting_at else "Unavailable"
    recent_str = (
        f"{demand.recent_postings_share_pct:.2f}%"
        if demand.recent_postings_share_pct is not None
        else "Unavailable"
    )
    lines.append(
        f"- **Posting Recency:** Oldest `{oldest_str}`, Newest `{newest_str}`, "
        f"Recent Share `{recent_str}`"
    )
    lines.append("")
    if demand.top_employers:
        lines.append("| Employer | Posting Count | Share % |")
        lines.append("| --- | ---: | ---: |")
        for emp in demand.top_employers:
            lines.append(
                f"| {escape_markdown(emp.employer, in_table=True)} | "
                f"{emp.posting_count} | {emp.share_pct:.2f}% |"
            )
    else:
        lines.append("_No identifiable top employers recorded for this sample._")
    lines.append("")

    # C. Compensation
    lines.append("## C. Compensation")
    lines.append("")
    lines.append(
        f"- **Reporting Currency / Normalized Period:** "
        f"`{comp.reporting_currency or 'Unavailable'}` / `{comp.salary_period}`"
    )
    lines.append(
        f"- **Salary Coverage:** Available {comp.salary_available_count}/{comp.total_postings_analysed}, "
        f"Employer-Disclosed {comp.disclosed_salary_count} ({comp.disclosure_pct:.2f}%), "
        f"Predicted {comp.predicted_salary_count} ({comp.predicted_share_pct:.2f}%), "
        f"Unknown Classification {comp.unknown_classification_salary_count}, "
        f"Unknown Period Excluded {comp.unknown_period_excluded_count}"
    )
    if (
        comp.median_salary is not None
        and comp.p25_salary is not None
        and comp.p75_salary is not None
    ):
        lines.append(
            f"- **Verified Employer-Disclosed Benchmarks:** "
            f"P25 `{comp.p25_salary:,.2f}`, Median `{comp.median_salary:,.2f}`, "
            f"P75 `{comp.p75_salary:,.2f}`"
        )
    else:
        lines.append("- **Verified Employer-Disclosed Benchmarks:** Unavailable")
    lines.append(f"- **Basis & Exclusions:** {escape_markdown(comp.salary_basis_note)}")
    lines.append("")

    # D. Skills (D-03 technical vs soft separation)
    lines.append("## D. Skills")
    lines.append("")
    if brief.skills:
        lines.append("| Technical Skill | Posting Count | Share % | Merged Variants |")
        lines.append("| --- | ---: | ---: | --- |")
        for skill in brief.skills:
            variants = ", ".join(skill.merged_variants) if skill.merged_variants else skill.skill_name
            lines.append(
                f"| {escape_markdown(skill.skill_name, in_table=True)} | "
                f"{skill.posting_count} | {skill.posting_share_pct:.2f}% | "
                f"{escape_markdown(variants, in_table=True)} |"
            )
    else:
        lines.append("_No normalized technical skills recorded for this sample._")
    lines.append("")

    if brief.soft_skills:
        lines.append("### Soft Skills (Reported Separately — Decision D-03)")
        lines.append("")
        lines.append("| Soft Skill | Posting Count | Share % | Merged Variants |")
        lines.append("| --- | ---: | ---: | --- |")
        for soft in brief.soft_skills:
            variants = ", ".join(soft.merged_variants) if soft.merged_variants else soft.skill_name
            lines.append(
                f"| {escape_markdown(soft.skill_name, in_table=True)} | "
                f"{soft.posting_count} | {soft.posting_share_pct:.2f}% | "
                f"{escape_markdown(variants, in_table=True)} |"
            )
        lines.append("")

    # E. Insights
    lines.append("## E. Insights")
    lines.append("")
    for idx, insight in enumerate(brief.insights, start=1):
        lines.append(
            f"{idx}. **[{insight.confidence}]** {escape_markdown(insight.finding)} "
            f"_(Supporting postings: {insight.supporting_postings_count})_"
        )
        if insight.evidence_references:
            for ref in insight.evidence_references:
                company_part = f" — {escape_markdown(ref.company)}" if ref.company else ""
                url_part = f" ([View Posting]({ref.redirect_url}))" if ref.redirect_url else ""
                lines.append(
                    f"   - `{escape_markdown(ref.posting_id)}` — "
                    f"{escape_markdown(ref.title)}{company_part}{url_part}"
                )
        else:
            lines.append("   - _No posting evidence references available (0 supporting postings)._")
    lines.append("")

    # F. Recommendations
    lines.append("## F. Recommendations")
    lines.append("")
    recs = brief.recommendations
    lines.append(f"- **Suggested Job Title:** {escape_markdown(recs.suggested_job_title)}")
    lines.append(f"- **Recommended Salary Band:** {escape_markdown(recs.recommended_salary_band)}")
    if recs.skills_to_emphasize:
        skills_text = ", ".join(escape_markdown(s) for s in recs.skills_to_emphasize)
        lines.append(f"- **Skills to Emphasize:** {skills_text}")
    else:
        lines.append("- **Skills to Emphasize:** None available")
    lines.append("")

    # G. Hiring Outlook
    lines.append("## G. Hiring Outlook")
    lines.append("")
    lines.append(f"- **Classification:** **{brief.hiring_outlook}**")
    lines.append(f"- **Justification:** {escape_markdown(brief.hiring_outlook_justification)}")
    lines.append("")

    # H. Run Notes
    notes = brief.run_notes
    lines.append("## H. Run Notes")
    lines.append("")
    if notes.questions_asked:
        lines.append("- **Questions Asked:**")
        for q in notes.questions_asked:
            lines.append(f"  - {escape_markdown(q)}")
    else:
        lines.append("- **Questions Asked:** None")

    if notes.user_answers:
        lines.append("- **User Answers:**")
        for q, a in notes.user_answers.items():
            lines.append(f"  - {escape_markdown(q)}: {escape_markdown(a)}")
    else:
        lines.append("- **User Answers:** None")

    lines.append(f"- **Postings Analysed:** {escape_markdown(notes.postings_analysed_summary)}")
    lines.append("")
    if notes.search_expansions:
        lines.append("### Search Expansions")
        lines.append("")
        lines.append("| Attempt | Query | Location Filter | Strategy | Reason | Results Returned |")
        lines.append("| ---: | --- | --- | --- | --- | ---: |")
        for exp in notes.search_expansions:
            lines.append(
                f"| {exp.attempt} | {escape_markdown(exp.query, in_table=True)} | "
                f"{escape_markdown(exp.location_filter, in_table=True)} | "
                f"{escape_markdown(exp.strategy or 'initial', in_table=True)} | "
                f"{escape_markdown(exp.reason or 'initial_search', in_table=True)} | "
                f"{exp.results_returned} |"
            )
        lines.append("")

    if notes.assumptions:
        lines.append("- **Assumptions:**")
        for item in notes.assumptions:
            lines.append(f"  - {escape_markdown(item)}")
    else:
        lines.append("- **Assumptions:** None")

    if notes.data_limitations:
        lines.append("- **Data Limitations:**")
        for item in notes.data_limitations:
            lines.append(f"  - {escape_markdown(item)}")
    else:
        lines.append("- **Data Limitations:** None")

    lines.append(
        f"- **Data Source Attribution:** {escape_markdown(notes.data_source_attribution)}"
    )
    lines.append("")
    return "\n".join(lines)


def render_brief(brief: TalentMarketBrief) -> RenderedBriefOutputs:
    """Render synchronized JSON and Markdown strings from a validated ``TalentMarketBrief``."""
    return RenderedBriefOutputs(
        brief_json=render_brief_json(brief),
        brief_markdown=render_brief_markdown(brief),
    )
