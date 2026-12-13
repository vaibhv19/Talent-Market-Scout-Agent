"""Report rendering LangGraph node (Task 55, FR-21).

Serializes the validated ``TalentMarketBrief`` stored in ``AgentState['market_brief']``
into synchronized ``brief_json`` and ``brief_markdown`` outputs and sets the terminal
``run_status`` cleanly. Preserves stub compatibility when ``market_brief`` is ``None``
in partial/unconfigured test graphs.
"""

from __future__ import annotations

from talent_scout.schemas.brief import TalentMarketBrief
from talent_scout.schemas.state import AgentState
from talent_scout.services.renderer import render_brief


def report_renderer_node(state: AgentState) -> dict[str, object]:
    """Render validated ``market_brief`` to JSON and Markdown cleanly."""
    if state.get("is_fatal_error"):
        terminal_status = "failed"
    elif state.get("degraded_mode"):
        terminal_status = "degraded_completed"
    else:
        terminal_status = "completed"

    raw_brief = state.get("market_brief")
    if raw_brief is None:
        return {
            "current_stage": "report_renderer",
            "run_status": terminal_status,
        }

    validated_brief = (
        raw_brief
        if isinstance(raw_brief, TalentMarketBrief)
        else TalentMarketBrief.model_validate(raw_brief)
    )
    rendered = render_brief(validated_brief)

    return {
        "current_stage": "report_renderer",
        "brief_json": rendered.brief_json,
        "brief_markdown": rendered.brief_markdown,
        "completed_at": validated_brief.generated_at.isoformat(),
        "run_status": terminal_status,
    }
