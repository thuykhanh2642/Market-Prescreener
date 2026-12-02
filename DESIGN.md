---
name: Market Screener
description: A morning forecast on a night board for premarket movers and their sourced catalysts.
colors:
  night-ground: "#14171C"
  raised-panel: "#1C2027"
  sidebar-rail: "#0F1216"
  hairline: "#2C323C"
  bone-text: "#EEF1F4"
  muted-slate: "#9AA3AF"
  forecast-blue: "#5B9BE6"
  action-blue: "#3A74BC"
  link-blue: "#8DB8EE"
  board-amber: "#E3A93B"
  sourced-green: "#4FB286"
  failure-red: "#E5675C"
  selected-row: "#24395A"
  gap-down-strong: "#2F5C93"
  gap-down: "#26405F"
  gap-up: "#6B4321"
  gap-up-strong: "#9A4E18"
typography:
  headline:
    fontFamily: "Source Sans, sans-serif"
    fontSize: "2.25rem"
    fontWeight: 700
    lineHeight: 1.2
  verdict:
    fontFamily: "Source Sans, sans-serif"
    fontSize: "20px"
    fontWeight: 600
  title:
    fontFamily: "Source Sans, sans-serif"
    fontSize: "18px"
    fontWeight: 700
  label:
    fontFamily: "Source Sans, sans-serif"
    fontSize: "16px"
    fontWeight: 700
  body:
    fontFamily: "Source Sans, sans-serif"
    fontSize: "16px"
    fontWeight: 400
    lineHeight: 1.55
  meta:
    fontFamily: "Source Sans, sans-serif"
    fontSize: "14px"
    fontWeight: 400
    fontFeature: "tnum"
  small:
    fontFamily: "Source Sans, sans-serif"
    fontSize: "13px"
    fontWeight: 400
  data-mono:
    fontFamily: "ui-monospace, Consolas, monospace"
    fontSize: "13px"
    fontWeight: 400
    letterSpacing: "0.02em"
rounded:
  key: "2px"
  band: "4px"
  base: "6px"
  pill: "999px"
spacing:
  hair: "6px"
  sm: "8px"
  md: "12px"
  lg: "14px"
  panel-y: "18px"
  panel-x: "22px"
components:
  button-primary:
    backgroundColor: "{colors.action-blue}"
    textColor: "#FFFFFF"
    rounded: "{rounded.base}"
  panel:
    backgroundColor: "{colors.raised-panel}"
    textColor: "{colors.bone-text}"
    rounded: "{rounded.base}"
    padding: "18px 22px"
  coverage-band:
    backgroundColor: "{colors.night-ground}"
    rounded: "{rounded.band}"
    height: "22px"
  badge-documented:
    backgroundColor: "#17291F"
    textColor: "{colors.sourced-green}"
    rounded: "{rounded.pill}"
    padding: "2px 9px"
  badge-conflicting:
    backgroundColor: "#2A2213"
    textColor: "{colors.board-amber}"
    rounded: "{rounded.pill}"
    padding: "2px 9px"
  badge-incomplete:
    backgroundColor: "#2A1615"
    textColor: "{colors.failure-red}"
    rounded: "{rounded.pill}"
    padding: "2px 9px"
  badge-no-catalyst:
    textColor: "{colors.muted-slate}"
    rounded: "{rounded.pill}"
    padding: "2px 9px"
  badge-category:
    backgroundColor: "#172235"
    textColor: "{colors.link-blue}"
    rounded: "{rounded.pill}"
    padding: "2px 9px"
  movers-row-selected:
    backgroundColor: "{colors.selected-row}"
    textColor: "{colors.bone-text}"
---

# Design System: Market Screener

<!-- impeccable:design-map -->
Name: Market Screener
Colors: primary: forecast-blue #5B9BE6; secondary: board-amber #E3A93B; tertiary: sourced-green #4FB286; neutral: night-ground #14171C; gap-ramp: gap-down-strong #2F5C93; primary: action-blue #3A74BC (+11 more in the sidecar)
Fonts: Source Sans (headline, verdict, title, label, body, meta, small); ui-monospace (data-mono)
Spacing: hair 6px, sm 8px, md 12px, lg 14px, panel-y 18px, panel-x 22px
Radius: key 2px, band 4px, base 6px, pill 999px
North Star: "The Morning Forecast on a Night Board"
Rules:
- The Temperature Map Rule. Price gaps are shown only on the five fixed blue-to-orange bands.
- The Hatched Stale Rule. Stale data is amber, hatched, and labelled with a count.
- The Amber Means Look Again Rule. Amber marks staleness, low coverage, closed-market notices, and rank changes.
- The Tabular Figures Rule. Every metric, table cell, count and gap uses `font-variant-numeric: tabular-nums`.
- The 65 Character Rule. Write-up prose and citation lines never run wider than 65ch.
- The Flat Board Rule. Surfaces separate by tone and hairline only; nothing casts a shadow.
Don't:
- Don't use green or red for price direction; they are reserved for research outcome.
- Don't add a light theme or a grey default Streamlit surface; the board is dark only, by the user's choice.
- Don't add shadows or extra radii; tone, a 1px Hairline and 6px corners carry every surface.
- Don't signal stale or missing data with colour alone.
Do:
- Do pass all theming through `theme.py` theme options and its single injected stylesheet; keep every control a standard Streamlit control.
- Do band gaps with `gap_fill` on the five fixed steps so a value reads the same in every scan.
- Do pair every trust state with a pattern or word: hatched stale, labelled counts, aria-label on the band.
- Do use tabular figures for every number and hold prose to 65ch.
- Do use Action Blue, not Forecast Blue, behind white button text.
Map: market_screener/theme.py
Full: .impeccable/design-full.md (read a section when you need its detail)
