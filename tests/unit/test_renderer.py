"""Unit and node tests for Task 55 deterministic JSON and Markdown rendering."""

from __future__ import annotations

from datetime import datetime, timezone
import json

from talent_scout.nodes.report_renderer import report_renderer_node
from talent_scout.schemas.analytics import (
    CompensationStats,
    DemandStats,
    EmployerCount,
    NormalizedSkillFrequency,
)
from talent_scout.schemas.brief import (
    DEFAULT_ADZUNA_ATTRIBUTION,
    INSUFFICIENT_DISCLOSED_SALARY_TEXT,
    EvidenceReference,
    HiringRecommendations,
    MarketInsight,
    RunNotes,
    SearchExpansion,
    TalentMarketBrief,
)
from talent_scout.schemas.state import create_initial_state
from talent_scout.services.renderer import (
    build_brief_slug,
    escape_markdown,
    render_brief,
)


def _sample_brief() -> TalentMarketBrief:
    return TalentMarketBrief(
        role="Data Analyst *Lead*",
        location="Bengaluru | India",
        generated_at=datetime(2026, 12, 13, 3, 20, tzinfo=timezone.utc),
        analysis_mode="normal",
        overall_confidence="MEDIUM",
        summary="Demand is steady across 44 postings. Disclosed pay centers at INR 1,000,000.",
        demand_and_volume=DemandStats(
            api_total_count=634,
            raw_retrieved_count=50,
            duplicates_removed_count=6,
            irrelevant_removed_count=0,
            analysed_postings_count=44,
            oldest_posting_at=datetime(2026, 11, 15, tzinfo=timezone.utc),
            newest_posting_at=datetime(2026, 12, 12, tzinfo=timezone.utc),
            recent_postings_share_pct=90.91,
            top_employers=[
                EmployerCount(employer="Alpha | Beta *Corp*", posting_count=4, share_pct=9.09)
            ],
            missing_company_count=2,
        ),
        compensation=CompensationStats(
            reporting_currency="INR",
            salary_period="annual",
            total_postings_analysed=44,
            salary_available_count=18,
            disclosed_salary_count=18,
            predicted_salary_count=0,
            disclosure_pct=40.91,
            predicted_share_pct=0.0,
            p25_salary=800000.0,
            median_salary=1000000.0,
            p75_salary=1350000.0,
            salary_basis_note="Computed strictly from closed-range disclosed INR records.",
        ),
        skills=[
            NormalizedSkillFrequency(
                skill_name="SQL",
                merged_variants=["sql", "SQL"],
                posting_count=32,
                posting_share_pct=72.73,
            )
        ],
        soft_skills=[
            NormalizedSkillFrequency(
                skill_name="Communication",
                merged_variants=["Communication"],
                posting_count=11,
                posting_share_pct=25.0,
            )
        ],
        insights=[
            MarketInsight(
                finding="SQL leads requested technical skills.",
                confidence="MEDIUM",
                supporting_postings_count=32,
                evidence_references=[
                    EvidenceReference(
                        posting_id="adz-1",
                        title="Data Analyst",
                        company="Alpha | Beta *Corp*",
                        redirect_url="https://www.adzuna.in/details/1",
                    )
                ],
            )
        ],
        recommendations=HiringRecommendations(
            suggested_job_title="Data Analyst *Lead*",
            recommended_salary_band="INR 800,000 - 1,350,000 per year",
            skills_to_emphasize=["SQL"],
        ),
        hiring_outlook="COMPETITIVE",
        hiring_outlook_justification="Multiple employers seek SQL skills across 44 postings.",
        run_notes=RunNotes(
            questions_asked=["Which seniority level?"],
            user_answers={"Which seniority level?": "Mid-level"},
            postings_analysed_summary="API total count: 634; fetched: 50; analysed: 44.",
            search_expansions=[
                SearchExpansion(
                    attempt=0,
                    query="Data Analyst",
                    location_filter="Bengaluru",
                    results_returned=50,
                )
            ],
            assumptions=["Resolved country='in'."],
            data_limitations=["94% truncated snippets."],
            data_source_attribution=DEFAULT_ADZUNA_ATTRIBUTION,
        ),
    )


def test_json_and_markdown_render_deterministically_with_cross_format_parity() -> None:
    brief = _sample_brief()
    out_one = render_brief(brief)
    out_two = render_brief(brief)

    assert out_one == out_two
    parsed = json.loads(out_one.brief_json)
    assert parsed["overall_confidence"] == "MEDIUM"
    assert parsed["hiring_outlook"] == "COMPETITIVE"

    md = out_one.brief_markdown
    for section_header in (
        "## A. Summary",
        "## B. Demand and Volume",
        "## C. Compensation",
        "## D. Skills",
        "### Soft Skills (Reported Separately — Decision D-03)",
        "## E. Insights",
        "## F. Recommendations",
        "## G. Hiring Outlook",
        "## H. Run Notes",
    ):
        assert section_header in md

    assert "1,000,000.00" in md
    assert "634" in md
    assert "adz-1" in md
    assert "https://www.adzuna.in/details/1" in md
    assert "Adzuna Jobs API" in md
    assert build_brief_slug("Data Analyst *Lead*", "Bengaluru | India") == "data_analyst_lead_bengaluru_india"


def test_markdown_escaping_neutralizes_table_pipes_and_formatting_tokens() -> None:
    assert escape_markdown("Alpha | Beta *Corp*", in_table=True) == r"Alpha \| Beta \*Corp\*"
    brief = _sample_brief()
    md = render_brief(brief).brief_markdown
    assert r"Alpha \| Beta \*Corp\*" in md


def test_degraded_zero_renders_clean_json_and_markdown_via_report_renderer_node() -> None:
    zero = TalentMarketBrief(
        role="Rust Developer",
        location="Indore",
        generated_at=datetime(2026, 12, 13, 3, 20, tzinfo=timezone.utc),
        analysis_mode="degraded_zero",
        overall_confidence="LOW",
        summary="Zero relevant postings found after search broadening. Benchmarks unavailable.",
        demand_and_volume=DemandStats(api_total_count=0, raw_retrieved_count=0, analysed_postings_count=0),
        compensation=CompensationStats(
            total_postings_analysed=0,
            salary_period="unknown",
            salary_basis_note=INSUFFICIENT_DISCLOSED_SALARY_TEXT,
        ),
        skills=[],
        soft_skills=[],
        insights=[
            MarketInsight(
                finding="Zero postings retrieved after broadening retries.",
                confidence="LOW",
                supporting_postings_count=0,
                evidence_references=[],
            )
        ],
        recommendations=HiringRecommendations(
            suggested_job_title="Rust Developer",
            recommended_salary_band=INSUFFICIENT_DISCLOSED_SALARY_TEXT,
            skills_to_emphasize=[],
        ),
        hiring_outlook="COMPETITIVE",
        hiring_outlook_justification="Zero postings retrieved; insufficient evidence (LOW confidence).",
        run_notes=RunNotes(
            postings_analysed_summary="API total: 0; analysed: 0.",
            data_source_attribution=DEFAULT_ADZUNA_ATTRIBUTION,
        ),
    )

    state = create_initial_state({"market_brief": zero, "degraded_mode": True})
    updates = report_renderer_node(state)
    assert updates["run_status"] == "degraded_completed"
    assert json.loads(updates["brief_json"])["analysis_mode"] == "degraded_zero"
    assert "_No normalized technical skills recorded" in updates["brief_markdown"]
    assert "Verified Employer-Disclosed Benchmarks:** Unavailable" in updates["brief_markdown"]


def test_task64_renderer_slug_escaping_optional_sections_and_node_branches() -> None:
    # Empty & punctuation-only slugs fall back cleanly
    assert build_brief_slug("", "") == "talent_market_brief"
    assert build_brief_slug("---", "***") == "talent_market_brief"

    # Inline markdown escaping & multiline table cell collapse
    escaped_inline = escape_markdown(r"C# <lead> [SQL] _draft_ *note* \ok")
    assert escaped_inline == r"C\# \<lead\> \[SQL\] \_draft\_ \*note\* \\ok"
    assert escape_markdown("Line 1\r\nLine 2 | Co", in_table=True) == r"Line 1 Line 2 \| Co"

    # Optional/empty Markdown sections & EvidenceReference lacking optional company/redirect_url
    minimal_brief = TalentMarketBrief(
        role="Engineer",
        location="India",
        generated_at=datetime(2026, 12, 13, 3, 20, tzinfo=timezone.utc),
        analysis_mode="normal",
        overall_confidence="LOW",
        summary="Ten postings analysed across India. Salary details remain unavailable.",
        demand_and_volume=DemandStats(
            api_total_count=None,
            raw_retrieved_count=10,
            analysed_postings_count=10,
            oldest_posting_at=None,
            newest_posting_at=None,
            recent_postings_share_pct=None,
            top_employers=[],
        ),
        compensation=CompensationStats(
            reporting_currency=None,
            salary_period="unknown",
            total_postings_analysed=10,
            salary_basis_note="None disclosed",
        ),
        skills=[],
        soft_skills=[],
        insights=[
            MarketInsight(
                finding="Employers did not disclose compensation.",
                confidence="LOW",
                supporting_postings_count=10,
                evidence_references=[EvidenceReference(posting_id="min-1", title="Engineer")],
            )
        ],
        recommendations=HiringRecommendations(
            suggested_job_title="Engineer",
            recommended_salary_band=INSUFFICIENT_DISCLOSED_SALARY_TEXT,
            skills_to_emphasize=[],
        ),
        hiring_outlook="COMPETITIVE",
        hiring_outlook_justification="Directional assessment across 10 postings.",
        run_notes=RunNotes(
            questions_asked=[],
            user_answers={},
            postings_analysed_summary="Analysed: 10.",
            search_expansions=[],
            assumptions=[],
            data_limitations=[],
            data_source_attribution=DEFAULT_ADZUNA_ATTRIBUTION,
        ),
    )
    rendered_md = render_brief(minimal_brief).brief_markdown
    assert "- **Raw Adzuna API Total Count (Market Context):** Unavailable" in rendered_md
    assert "Oldest `Unavailable`, Newest `Unavailable`, Recent Share `Unavailable`" in rendered_md
    assert "_No identifiable top employers recorded for this sample._" in rendered_md
    assert "`Unavailable` / `unknown`" in rendered_md
    assert "### Soft Skills" not in rendered_md
    assert "- **Questions Asked:** None" in rendered_md
    assert "- **User Answers:** None" in rendered_md
    assert "### Search Expansions" not in rendered_md
    assert "- **Assumptions:** None" in rendered_md
    assert "- **Data Limitations:** None" in rendered_md
    assert "- **Skills to Emphasize:** None available" in rendered_md
    assert "`min-1` — Engineer" in rendered_md
    assert "[View Posting]" not in rendered_md

    # report_renderer_node fatal error, missing-brief stub, and dict-coerced market_brief
    fatal_out = report_renderer_node(create_initial_state({"is_fatal_error": True, "market_brief": None}))
    assert fatal_out == {"current_stage": "report_renderer", "run_status": "failed"}

    stub_out = report_renderer_node(create_initial_state({"is_fatal_error": False, "market_brief": None}))
    assert stub_out == {"current_stage": "report_renderer", "run_status": "completed"}

    dict_out = report_renderer_node(create_initial_state({"market_brief": minimal_brief.model_dump()}))
    assert dict_out["run_status"] == "completed"
    assert json.loads(dict_out["brief_json"])["role"] == "Engineer"  # type: ignore[arg-type]

