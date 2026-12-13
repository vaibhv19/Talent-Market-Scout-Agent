"""Design tokens, restrained CSS styling, and safe HTML badge/callout helpers (Task 24 / Task 67).

Implements the exact visual tokens and accessibility constraints from ``docs/UI_DESIGN.md``:
- Calm institutional B2B research workstation aesthetic (no gradients, neon, glassmorphism, or emojis).
- WCAG 2.1 AA contrast, visible ``:focus-visible`` outlines, and ``tabular-nums`` numerical alignment.
- HTML-escaped dynamic labels for all inline badges, callouts, and range indicators.
"""

from __future__ import annotations

from collections.abc import Sequence
import html
from typing import Literal

StatusTone = Literal["positive", "warning", "alert", "info", "neutral"]

DESIGN_TOKENS: dict[str, str] = {
    "bg_canvas": "#F7F8FA",
    "bg_surface": "#FFFFFF",
    "bg_subtle": "#F1F3F6",
    "text_primary": "#111827",
    "text_secondary": "#4B5563",
    "text_muted": "#6B7280",
    "border_default": "#E5E7EB",
    "border_strong": "#D1D5DB",
    "accent_primary": "#1D4ED8",
    "accent_hover": "#1E40AF",
    "status_positive_fg": "#166534",
    "status_positive_bg": "#DCFCE7",
    "status_positive_border": "#86EFAC",
    "status_warning_fg": "#92400E",
    "status_warning_bg": "#FEF3C7",
    "status_warning_border": "#FCD34D",
    "status_alert_fg": "#991B1B",
    "status_alert_bg": "#FEE2E2",
    "status_alert_border": "#FCA5A5",
    "status_info_fg": "#1E3A8A",
    "status_info_bg": "#DBEAFE",
    "status_info_border": "#93C5FD",
}

_TONE_COLORS: dict[StatusTone, tuple[str, str, str]] = {
    "positive": (
        DESIGN_TOKENS["status_positive_fg"],
        DESIGN_TOKENS["status_positive_bg"],
        DESIGN_TOKENS["status_positive_border"],
    ),
    "warning": (
        DESIGN_TOKENS["status_warning_fg"],
        DESIGN_TOKENS["status_warning_bg"],
        DESIGN_TOKENS["status_warning_border"],
    ),
    "alert": (
        DESIGN_TOKENS["status_alert_fg"],
        DESIGN_TOKENS["status_alert_bg"],
        DESIGN_TOKENS["status_alert_border"],
    ),
    "info": (
        DESIGN_TOKENS["status_info_fg"],
        DESIGN_TOKENS["status_info_bg"],
        DESIGN_TOKENS["status_info_border"],
    ),
    "neutral": (
        DESIGN_TOKENS["text_secondary"],
        DESIGN_TOKENS["bg_subtle"],
        DESIGN_TOKENS["border_strong"],
    ),
}

APP_CSS = f"""
<style>
:root {{
    --bg-canvas: {DESIGN_TOKENS["bg_canvas"]};
    --bg-surface: {DESIGN_TOKENS["bg_surface"]};
    --bg-subtle: {DESIGN_TOKENS["bg_subtle"]};
    --text-primary: {DESIGN_TOKENS["text_primary"]};
    --text-secondary: {DESIGN_TOKENS["text_secondary"]};
    --text-muted: {DESIGN_TOKENS["text_muted"]};
    --border-default: {DESIGN_TOKENS["border_default"]};
    --border-strong: {DESIGN_TOKENS["border_strong"]};
    --accent-primary: {DESIGN_TOKENS["accent_primary"]};
    --accent-hover: {DESIGN_TOKENS["accent_hover"]};
}}

.stApp {{
    background-color: var(--bg-canvas);
    color: var(--text-primary);
    font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
}}

section[data-testid="stMain"] .block-container,
.block-container {{
    max-width: 960px;
    padding-top: 4.5rem;
    padding-bottom: 3rem;
}}

header[data-testid="stHeader"] {{
    background-color: var(--bg-canvas);
    border-bottom: 1px solid var(--border-default);
    color: var(--text-primary);
}}

header[data-testid="stHeader"] button {{
    color: var(--text-primary);
}}

section[data-testid="stSidebar"] {{
    background-color: var(--bg-subtle);
    border-right: 1px solid var(--border-default);
    color: var(--text-primary);
}}

section[data-testid="stSidebar"] h1,
section[data-testid="stSidebar"] h2,
section[data-testid="stSidebar"] h3,
section[data-testid="stSidebar"] p,
section[data-testid="stSidebar"] strong,
section[data-testid="stSidebar"] [data-testid="stText"] {{
    color: var(--text-primary);
}}

section[data-testid="stSidebar"] [data-testid="stCaptionContainer"],
section[data-testid="stSidebar"] [data-testid="stCaptionContainer"] p {{
    color: var(--text-secondary);
}}

button[data-testid="stBaseButton-primary"],
button[data-testid="stBaseButton-primaryFormSubmit"] {{
    background-color: var(--accent-primary);
    border: 1px solid var(--accent-primary);
    color: #FFFFFF;
}}

button[data-testid="stBaseButton-primary"] p,
button[data-testid="stBaseButton-primary"] span,
button[data-testid="stBaseButton-primaryFormSubmit"] p,
button[data-testid="stBaseButton-primaryFormSubmit"] span {{
    color: #FFFFFF;
}}

button[data-testid="stBaseButton-primary"]:hover,
button[data-testid="stBaseButton-primaryFormSubmit"]:hover {{
    background-color: var(--accent-hover);
    border-color: var(--accent-hover);
    color: #FFFFFF;
}}

button[data-testid="stBaseButton-secondary"],
button[data-testid="stBaseButton-secondaryFormSubmit"] {{
    background-color: var(--bg-surface);
    border: 1px solid var(--border-strong);
    color: var(--text-primary);
}}

button[data-testid="stBaseButton-secondary"] p,
button[data-testid="stBaseButton-secondary"] span,
button[data-testid="stBaseButton-secondaryFormSubmit"] p,
button[data-testid="stBaseButton-secondaryFormSubmit"] span {{
    color: var(--text-primary);
}}

button[data-testid="stBaseButton-secondary"]:hover,
button[data-testid="stBaseButton-secondary"]:focus-visible,
button[data-testid="stBaseButton-secondaryFormSubmit"]:hover,
button[data-testid="stBaseButton-secondaryFormSubmit"]:focus-visible {{
    background-color: var(--bg-subtle);
    border-color: var(--accent-primary);
    color: var(--text-primary);
}}

button[data-testid="stBaseButton-secondary"]:active,
button[data-testid="stBaseButton-secondaryFormSubmit"]:active {{
    background-color: var(--border-default);
    color: var(--text-primary);
}}

[data-testid="stForm"] {{
    background-color: var(--bg-surface);
    border: 1px solid var(--border-default);
    border-radius: 6px;
    padding: 1.25rem;
}}

[data-testid="stWidgetLabel"],
[data-testid="stWidgetLabel"] label,
[data-testid="stWidgetLabel"] p {{
    color: var(--text-primary);
    font-weight: 500;
}}

[data-testid="stTextInputRootElement"],
[data-testid="stTextArea"] > div > div {{
    background-color: var(--bg-surface);
    color: var(--text-primary);
}}

[data-testid="stTextInputRootElement"] input,
[data-testid="stTextArea"] textarea {{
    color: var(--text-primary);
}}

[data-testid="stExpander"] summary,
[data-testid="stExpander"] summary p {{
    background-color: var(--bg-surface);
    color: var(--text-primary);
}}

h1 {{
    font-size: 1.5rem !important;
    font-weight: 600 !important;
    letter-spacing: -0.01em;
    color: var(--text-primary);
}}

h2 {{
    font-size: 1.125rem !important;
    font-weight: 600 !important;
    color: var(--text-primary);
    padding-bottom: 0.4rem;
    border-bottom: 1px solid var(--border-default);
    margin-top: 1.5rem !important;
}}

h3 {{
    font-size: 0.9375rem !important;
    font-weight: 600 !important;
    color: var(--text-primary);
}}

code, pre, [data-testid="stCodeBlock"] {{
    font-family: "JetBrains Mono", "Consolas", monospace !important;
}}

[data-testid="stMetricValue"],
[data-testid="stDataFrame"],
.tms-tabular {{
    font-variant-numeric: tabular-nums;
}}

button:focus-visible,
input:focus-visible,
textarea:focus-visible,
select:focus-visible,
a:focus-visible,
[tabindex]:focus-visible {{
    outline: 2px solid var(--accent-primary) !important;
    outline-offset: 2px !important;
}}

.tms-badge {{
    display: inline-block;
    padding: 0.2rem 0.55rem;
    border-radius: 4px;
    font-size: 0.72rem;
    font-weight: 600;
    letter-spacing: 0.04em;
    text-transform: uppercase;
    line-height: 1.3;
    margin-right: 0.4rem;
    margin-bottom: 0.25rem;
    font-variant-numeric: tabular-nums;
}}

.tms-callout {{
    padding: 0.75rem 1rem;
    border-radius: 6px;
    margin: 0.6rem 0 1rem 0;
    font-size: 0.9rem;
    line-height: 1.5;
}}

.tms-callout-title {{
    font-weight: 600;
    margin-bottom: 0.25rem;
}}

.tms-rec-strip {{
    background-color: var(--bg-surface);
    border: 1px solid var(--border-default);
    border-left: 3px solid var(--accent-primary);
    border-radius: 4px;
    padding: 0.75rem 1rem;
    margin-bottom: 0.75rem;
}}

.tms-rec-label {{
    font-size: 0.75rem;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--text-secondary);
    margin-bottom: 0.25rem;
}}

.tms-rec-value {{
    font-size: 0.95rem;
    color: var(--text-primary);
    font-variant-numeric: tabular-nums;
}}

.tms-stepper {{
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem;
    align-items: center;
    padding: 0.65rem 0.9rem;
    background-color: var(--bg-surface);
    border: 1px solid var(--border-default);
    border-radius: 6px;
    margin: 0.25rem 0 1.25rem 0;
    font-size: 0.82rem;
}}

.tms-step {{
    padding: 0.2rem 0.55rem;
    border-radius: 4px;
    font-weight: 500;
}}

.tms-step-sep {{
    color: var(--text-muted);
    font-size: 0.78rem;
}}

.tms-range-card {{
    background-color: var(--bg-surface);
    border: 1px solid var(--border-default);
    border-radius: 6px;
    padding: 0.85rem 1rem;
    margin: 0.5rem 0 0.75rem 0;
    font-variant-numeric: tabular-nums;
}}

.tms-range-track {{
    position: relative;
    height: 8px;
    background-color: var(--bg-subtle);
    border: 1px solid var(--border-strong);
    border-radius: 4px;
    margin: 0.6rem 0;
}}

.tms-range-fill {{
    position: absolute;
    left: 15%;
    right: 15%;
    top: 0;
    bottom: 0;
    background-color: #DBEAFE;
    border-radius: 3px;
}}

.tms-range-median {{
    position: absolute;
    top: -4px;
    width: 4px;
    height: 14px;
    background-color: var(--accent-primary);
    border-radius: 2px;
    transform: translateX(-50%);
}}

.tms-range-labels {{
    display: flex;
    justify-content: space-between;
    font-size: 0.8rem;
    color: var(--text-secondary);
}}

.tms-context-strip {{
    background-color: var(--bg-surface);
    border: 1px solid var(--border-default);
    border-radius: 6px;
    padding: 0.7rem 0.95rem;
    margin-bottom: 0.9rem;
    font-size: 0.88rem;
    color: var(--text-secondary);
}}
</style>
"""


def inject_styles(st_module: object) -> None:
    """Inject the Task 24 CSS tokens and accessibility rules once per script run."""
    st_module.markdown(APP_CSS, unsafe_allow_html=True)  # type: ignore[attr-defined]


def tone_for_confidence(confidence: str | None) -> StatusTone:
    """Map confidence tag (HIGH/MEDIUM/LOW) to its semantic color tone."""
    normalized = (confidence or "").strip().upper()
    if normalized == "HIGH":
        return "positive"
    if normalized == "MEDIUM":
        return "warning"
    return "alert"


def tone_for_outlook(outlook: str | None) -> StatusTone:
    """Map hiring outlook label to its semantic color tone."""
    normalized = (outlook or "").strip().upper()
    if normalized == "FAVOURABLE":
        return "positive"
    if normalized == "COMPETITIVE":
        return "warning"
    if normalized == "HARD TO FILL":
        return "alert"
    return "neutral"


def badge_html(label: str, tone: StatusTone = "neutral") -> str:
    """Render an escaped inline semantic badge span."""
    fg, bg, border = _TONE_COLORS[tone]
    safe_label = html.escape(label)
    return (
        f'<span class="tms-badge" '
        f'style="color:{fg};background-color:{bg};border:1px solid {border};">'
        f"{safe_label}</span>"
    )


def callout_html(title: str, body: str, *, tone: StatusTone = "info") -> str:
    """Render a restrained, accessible status or caveat callout panel."""
    fg, bg, border = _TONE_COLORS[tone]
    safe_title = html.escape(title)
    safe_body = html.escape(body)
    return (
        f'<div class="tms-callout" '
        f'style="color:{fg};background-color:{bg};border:1px solid {border};">'
        f'<div class="tms-callout-title">{safe_title}</div>'
        f"<div>{safe_body}</div>"
        f"</div>"
    )


def stepper_html(steps: Sequence[tuple[str, Literal["done", "active", "pending", "alert"]]]) -> str:
    """Render the horizontal progressive stage stepper."""
    parts: list[str] = ['<div class="tms-stepper" aria-label="Workflow progress">']
    for idx, (label, state) in enumerate(steps):
        safe_label = html.escape(label)
        if state == "active":
            style = (
                f"color:#FFFFFF;background-color:{DESIGN_TOKENS['accent_primary']};"
                f"border:1px solid {DESIGN_TOKENS['accent_primary']};"
            )
        elif state == "done":
            fg, bg, border = _TONE_COLORS["positive"]
            style = f"color:{fg};background-color:{bg};border:1px solid {border};"
        elif state == "alert":
            fg, bg, border = _TONE_COLORS["alert"]
            style = f"color:{fg};background-color:{bg};border:1px solid {border};"
        else:
            style = (
                f"color:{DESIGN_TOKENS['text_muted']};"
                f"background-color:{DESIGN_TOKENS['bg_subtle']};"
                f"border:1px solid {DESIGN_TOKENS['border_default']};"
            )
        parts.append(f'<span class="tms-step" style="{style}">{safe_label}</span>')
        if idx < len(steps) - 1:
            parts.append('<span class="tms-step-sep">&gt;</span>')
    parts.append("</div>")
    return "".join(parts)


def recommendation_strip_html(label: str, value: str) -> str:
    """Render a clean border-left recommendation strip without card clutter."""
    safe_label = html.escape(label)
    safe_value = html.escape(value)
    return (
        '<div class="tms-rec-strip">'
        f'<div class="tms-rec-label">{safe_label}</div>'
        f'<div class="tms-rec-value">{safe_value}</div>'
        "</div>"
    )


def salary_range_html(
    *,
    p25: float,
    median: float,
    p75: float,
    currency: str | None,
    period: str,
) -> str:
    """Render a clean 1D P25-Median-P75 verified disclosed compensation band indicator."""
    if p75 > p25:
        median_ratio = max(0.0, min(1.0, (median - p25) / (p75 - p25)))
    else:
        median_ratio = 0.5
    median_pct = 15.0 + (median_ratio * 70.0)
    curr = html.escape(currency or "Unspecified")
    safe_period = html.escape(period)

    return (
        '<div class="tms-range-card">'
        f'<div style="font-size:0.8rem;color:{DESIGN_TOKENS["text_secondary"]};font-weight:600;">'
        f"Verified Disclosed Range ({curr} / {safe_period})</div>"
        '<div class="tms-range-track">'
        '<div class="tms-range-fill"></div>'
        f'<div class="tms-range-median" style="left:{median_pct:.1f}%;"></div>'
        "</div>"
        '<div class="tms-range-labels">'
        f"<span>P25: {curr} {p25:,.0f}</span>"
        f"<span><strong>Median: {curr} {median:,.0f}</strong></span>"
        f"<span>P75: {curr} {p75:,.0f}</span>"
        "</div>"
        "</div>"
    )
