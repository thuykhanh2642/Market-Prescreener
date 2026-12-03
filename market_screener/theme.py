"""The dashboard's visual system: a morning forecast on a night board.

Charcoal ground, bone text, forecast blue for action and fresh prices, board amber for
stale prices, and gaps banded on a fixed blue-to-orange ramp (never green/red). The
theme is passed to Streamlit as command-line options, so source runs and frozen
bundles look the same without a config file on disk.
"""

from __future__ import annotations

GROUND = "#14171C"
PANEL = "#1C2027"
RAIL = "#0F1216"
BORDER = "#2C323C"
TEXT = "#EEF1F4"
MUTED = "#9AA3AF"
BLUE = "#5B9BE6"  # fresh prices and highlights
ACTION = "#3A74BC"  # buttons and toggles: white text on it reaches 4.8:1
AMBER = "#E3A93B"
GREEN = "#4FB286"
RED = "#E5675C"
SELECTED = "#24395A"  # the movers row whose write-up is shown

THEME = {
    "base": "dark",
    "primaryColor": ACTION,
    "backgroundColor": GROUND,
    "secondaryBackgroundColor": PANEL,
    "textColor": TEXT,
    "borderColor": BORDER,
    "linkColor": "#8DB8EE",
    "baseRadius": "6px",
    "buttonRadius": "6px",
    "showWidgetBorder": "true",
    "dataframeBorderColor": BORDER,
    "dataframeHeaderBackgroundColor": PANEL,
    "blueColor": BLUE,
    "greenColor": GREEN,
    "orangeColor": AMBER,
    "yellowColor": AMBER,
    "redColor": RED,
    "grayColor": MUTED,
    "sidebar.backgroundColor": RAIL,
    "sidebar.secondaryBackgroundColor": PANEL,
    "sidebar.borderColor": BORDER,
}

# Five fixed bands, so a +12% reads the same in every scan: (upper bound, fill).
GAP_BANDS = (
    (-20.0, "#2F5C93"),  # down 20% or more
    (-5.0, "#26405F"),  # down 5-20%
    (5.0, None),  # within 5%: no fill
    (20.0, "#6B4321"),  # up 5-20%
    (float("inf"), "#9A4E18"),  # up 20% or more
)


def gap_fill(gap: float | None) -> str | None:
    if gap is None:
        return None
    for upper, fill in GAP_BANDS:
        if gap < upper:
            return fill
    return None


def theme_flags() -> list[str]:
    return [f"--theme.{name}={value}" for name, value in THEME.items()]


CSS = f"""
<style>
::selection {{ background: #2F5C93; color: {TEXT}; }}
html {{ scrollbar-color: #3A414C {GROUND}; }}
:focus-visible {{ outline: 2px solid {BLUE}; outline-offset: 2px; }}
[data-testid="stMetricValue"], .ms-num, td {{ font-variant-numeric: tabular-nums; }}
.ms-panel {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 6px;
  padding: 18px 22px; color: {TEXT}; }}
.ms-head {{ display: flex; flex-wrap: wrap; gap: 6px 22px; align-items: baseline;
  font-size: 14px; color: {MUTED}; margin-bottom: 14px; }}
.ms-head strong {{ font-size: 16px; color: {TEXT}; font-weight: 700; }}
.ms-head .ms-warn {{ color: {AMBER}; }}
.ms-band {{ display: flex; height: 22px; border: 1px solid {BORDER}; border-radius: 4px;
  overflow: hidden; background: {GROUND}; }}
.ms-band span {{ display: block; height: 100%; min-width: 6px; }}
.ms-fresh {{ background: {BLUE}; }}
.ms-stale {{ background: repeating-linear-gradient(135deg, {AMBER} 0 4px, #4A3A1C 4px 8px); }}
.ms-other {{ background: repeating-linear-gradient(45deg, #59616D 0 2px, #2A3039 2px 7px); }}
.ms-verdict {{ font-size: 20px; font-weight: 600; color: {TEXT}; margin-bottom: 10px; }}
.ms-verdict.ms-low {{ color: {AMBER}; }}
.ms-label {{ font-size: 16px; font-weight: 700; color: {TEXT}; margin: 6px 0 8px; }}
.ms-label span {{ color: {MUTED}; font-weight: 600; margin-left: 6px;
  font-variant-numeric: tabular-nums; }}
.ms-ref {{ font-size: 13px; color: {MUTED}; margin: -4px 0 14px; max-width: 90ch; }}
.ms-session {{ font-size: 13px; color: {MUTED}; margin: -6px 0 2px; }}
.ms-session.ms-warn {{ color: {AMBER}; }}
.ms-alert {{ border: 1px solid #6B5320; background: #2A2213; color: {AMBER}; border-radius: 6px;
  padding: 10px 14px; font-size: 15px; font-weight: 600; }}
.ms-sub {{ margin: 16px 0 0; font-size: 14px; font-weight: 700; color: {TEXT}; }}
.ms-writeup .ms-sub + ol {{ margin-top: 6px; }}
[data-testid="stSidebarNav"] a:focus-visible {{ outline: 2px solid {BLUE};
  outline-offset: 2px; }}
[data-testid="stSidebar"][data-collapsed="true"] {{ visibility: hidden; }}
button:focus-visible {{ outline: 2px solid {BLUE} !important; outline-offset: 2px; }}
.ms-session code {{ font-family: ui-monospace, Consolas, monospace; font-size: 12px;
  color: {TEXT}; background: none; padding: 0; white-space: nowrap; }}
button:disabled, button:disabled p, button:disabled span {{ color: {MUTED} !important; }}
.ms-model {{ color: {TEXT}; font-size: 15px; }}
.ms-model code {{ display: block; margin-top: 4px; font-family: ui-monospace, Consolas,
  monospace; font-size: 13px; color: {MUTED}; background: none; padding: 0; }}
.ms-legend {{ display: flex; flex-wrap: wrap; gap: 8px 26px; margin-top: 12px;
  font-size: 14px; color: {MUTED}; }}
.ms-legend b {{ color: {TEXT}; font-weight: 600; font-variant-numeric: tabular-nums; }}
.ms-key {{ display: inline-block; width: 12px; height: 12px; border-radius: 2px;
  margin-right: 7px; vertical-align: -1px; }}
.ms-key.ms-none {{ border: 1px solid #5A6370; background: {GROUND}; }}
.ms-filters {{ margin-top: 10px; font-size: 13px; color: {MUTED}; }}
.ms-gap {{ height: 18px; }}
/* Phones: less empty space above the page title. */
@media (max-width: 640px) {{
  [data-testid="stMainBlockContainer"] {{ padding-top: 3.5rem; }}
}}
/* The short watchlist table needs no search or download toolbar, which would cover
   the Edit watchlist button above it. */
[class*="st-key-watch_"] [data-testid="stElementToolbar"] {{ display: none; }}
.ms-ramp {{ display: flex; gap: 14px; font-size: 13px; color: {MUTED}; flex-wrap: wrap; }}
.ms-writeup h3 {{ margin: 0 0 4px; padding: 0; font-size: 21px; font-weight: 700;
  color: {TEXT}; }}
.ms-writeup .ms-sym {{ font-family: ui-monospace, Consolas, monospace; letter-spacing: .02em; }}
.ms-writeup .ms-name {{ color: {MUTED}; font-size: 14px; margin-bottom: 12px; }}
.ms-writeup p {{ max-width: 65ch; font-size: 16px; line-height: 1.55; margin: 12px 0 0; }}
.ms-writeup .ms-unc {{ color: {MUTED}; font-size: 14px; }}
.ms-writeup ol {{ margin: 14px 0 0; padding-left: 0; list-style: none; font-size: 14px; }}
.ms-writeup li {{ margin: 6px 0; max-width: 65ch; }}
.ms-writeup li .ms-eid {{ color: {MUTED}; margin-right: 8px; font-variant-numeric: tabular-nums; }}
.ms-writeup .ms-srcline {{ display: flex; flex-wrap: wrap; align-items: center; gap: 6px;
  margin: 3px 0 0; font-size: 12px; }}
.ms-writeup .ms-pub {{ color: {MUTED}; }}
.ms-writeup .ms-src {{ font-weight: 600; padding: 0 7px; border-radius: 999px; border: 1px solid;
  line-height: 18px; white-space: nowrap; }}
.ms-src-primary {{ color: {GREEN}; border-color: #2F6B52; }}
.ms-src-news {{ color: #8DB8EE; border-color: #2F4F78; }}
.ms-src-company {{ color: {TEXT}; border-color: #4A525E; }}
.ms-src-commentary, .ms-src-other {{ color: {MUTED}; border-color: #3A414C; }}
.ms-src-warn {{ color: {AMBER}; border-color: #6B5320; }}
.ms-writeup p.ms-srcnote {{ color: {AMBER}; font-size: 14px; margin-top: 8px; }}
.ms-writeup a {{ color: #8DB8EE; text-underline-offset: 3px; }}
.ms-writeup .ms-foot {{ margin-top: 16px; padding-top: 12px; border-top: 1px solid {BORDER};
  font-size: 13px; color: {MUTED}; }}
.ms-badge {{ display: inline-block; font-size: 13px; font-weight: 600; padding: 2px 9px;
  border-radius: 999px; border: 1px solid; margin: 0 6px 0 0; }}
.ms-documented {{ color: {GREEN}; border-color: #2F6B52; background: #17291F; }}
.ms-nocatalyst {{ color: {MUTED}; border-color: #3A414C; }}
.ms-conflicting {{ color: {AMBER}; border-color: #6B5320; background: #2A2213; }}
.ms-incomplete {{ color: {RED}; border-color: #6B2F2A; background: #2A1615; }}
.ms-category {{ color: #8DB8EE; border-color: #2F4F78; background: #172235; }}
</style>
"""
