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

## Overview

**Creative North Star: "The Morning Forecast on a Night Board"**

Each scan reads like a weather forecast posted on a departures board before dawn: conditions and confidence first, then the outlook per mover. The ground is charcoal night, the text is bone, and colour is spent only where it carries meaning: blue for action and fresh prices, amber for stale prices and changes, a fixed blue-to-orange temperature ramp for gaps. The board refuses both the neon green/red trading terminal and the default grey Streamlit dashboard.

The system lives inside Streamlit. Every control is a standard Streamlit control (header, caption, selectbox, toggle, button, radio navigation, dataframe, expander, info/success callouts) restyled through theme options passed on the command line in `market_screener/theme.py`, so source runs and frozen bundles look identical without a config file. Custom HTML is used only for the parts Streamlit cannot draw: the Conditions panel with its coverage band, the gap-ramp legend, the write-up panel and its outcome badges. Dark is the only theme, by the user's choice; there is no light mode to keep in sync.

Density is calm, not cramped: one wide column of Conditions, then a five-to-three split of movers table and write-up, prose held to 65 characters. Data quality is always visible and never carried by colour alone.

**Key Characteristics:**
- Dark-only charcoal ground with one raised panel tone and one hairline border.
- Forecast blue for action and freshness; board amber for staleness, warnings and rank changes.
- Gaps banded on five fixed steps, so a +12% reads the same in every scan.
- Stale coverage is hatched and labelled, never colour alone.
- One sans with tabular figures; tickers and model ids in mono where Streamlit allows.
- One 6px radius and one hairline border for every panel, table and control.

## Colors

A night palette: near-black neutrals, one cool action hue, one warm warning hue, and a diverging temperature ramp reserved for price gaps.

### Primary
- **Forecast Blue** (forecast-blue): Fresh prices in the coverage band and legend, focus rings, and Streamlit's blue accent. It means "this is current and actionable".
- **Action Blue** (action-blue): The fill of primary buttons and toggles (Streamlit `primaryColor`). Darker than Forecast Blue so white button text reaches 4.8:1.
- **Link Blue** (link-blue): Links (theme `linkColor`, write-up citations) and the category badge text.

### Secondary
- **Board Amber** (board-amber): Stale prices (hatched with #4A3A1C), the low-coverage verdict, out-of-hours warnings in the Conditions head, rank changes in the movers table, and the conflicting-evidence badge. Amber is the board's only "look again" colour.

### Tertiary
- **Sourced Green** (sourced-green): Research outcome only: a documented event, in the Research column and its badge.
- **Failure Red** (failure-red): Research outcome only: research incomplete.

### Gap Ramp
- **Deep Cold** (gap-down-strong): down 20% or more.
- **Cold** (gap-down): down 5 to 20%.
- No fill: within 5%.
- **Warm** (gap-up): up 5 to 20%.
- **Hot** (gap-up-strong): up 20% or more.

### Neutral
- **Night Ground** (night-ground): App background, the coverage band's empty track, the "no price" legend key.
- **Raised Panel** (raised-panel): Panels, dataframe headers, Streamlit secondary background.
- **Sidebar Rail** (sidebar-rail): The navigation sidebar, one step darker than the ground.
- **Hairline** (hairline): Every border: panels, band, dataframe grid, sidebar edge, write-up footer rule.
- **Bone Text** (bone-text): Primary text, bold counts, headings.
- **Muted Slate** (muted-slate): Captions, metadata, legends, filters, source numbers, no-catalyst outcome.
- **Selected Row** (selected-row): The # and Symbol cells of the movers row whose write-up is shown.

### Named Rules
**The Temperature Map Rule.** Price gaps are shown only on the five fixed blue-to-orange bands. Green and red never encode price direction; on this board they mean research outcome (documented, incomplete).

**The Hatched Stale Rule.** Stale data is amber, hatched, and labelled with a count. Any state that matters for trust needs a pattern or a word in addition to its colour.

**The Amber Means Look Again Rule.** Amber marks staleness, low coverage, closed-market notices, and rank changes. It is never decoration.

## Typography

**Body Font:** Source Sans (Streamlit's default sans, with sans-serif fallback)
**Label/Mono Font:** ui-monospace, Consolas, monospace

**Character:** One plain humanist sans carries everything, with tabular figures on every number so columns of prices and counts line up; mono appears only for data identifiers (tickers in the write-up heading, the active model id in the sidebar).

### Hierarchy
- **Headline** (Streamlit `st.header`, about 2.25rem): Page titles ("Premarket scan", "Connections", "History"), always followed by a one-line caption via `page_intro`.
- **Verdict** (600, 20px): The Conditions panel's one-sentence coverage verdict; amber when coverage is low.
- **Title** (700, 18px): The write-up heading: ticker plus gap.
- **Label** (700, 16px): In-panel labels ("Conditions", "Movers") with a muted 600-weight count beside them.
- **Body** (400, 16px, 1.55): Write-up prose, held to 65ch.
- **Meta** (400, 14px): Conditions head metadata, legends, company line, uncertainty notes, citation list.
- **Small** (400, 13px): Filters line, write-up footer, gap-ramp legend, badges (600).
- **Data mono** (13px): Model ids; tickers in the write-up heading at the title size with 0.02em tracking.

### Named Rules
**The Tabular Figures Rule.** Every metric, table cell, count and gap uses `font-variant-numeric: tabular-nums`.

**The 65 Character Rule.** Write-up prose and citation lines never run wider than 65ch.

## Layout

Streamlit wide layout with a dark sidebar holding the app name, Streamlit page navigation (Scan, Connections, History; icons, current page highlighted), a live "Scan running" line while a background scan runs, and the active write-up model. The Scan page header is a 3 / 2 top-aligned row: the title and caption on the left; on the right the full-width Run scan button, the market-hours note under it, then a row with the write-up model note and the Scan settings popover (options for the next scan). Viewing is separate from running: a labelled "Showing scan" picker sits directly above the Conditions panel it changes. While a scan runs, a progress bar with the latest results sits between the header and the picker. The Conditions panel spans the full width as the dominant region; an amber notice with a Research remaining or Retry button follows it when write-ups are incomplete. Then a 5 / 3 split with large gap: movers label, dataframe and gap-ramp legend (below the table, clear of its toolbar) on the left; the selected mover's write-up panel on the right.

Spacing is small and specific rather than a strict scale: panels pad 18px by 22px; header rows gap 6px vertically and 22px horizontally; legends gap 8px by 26px; vertical steps inside panels are 10 to 16px. At phone width Streamlit stacks every column in source order (title, caption, Run scan, market-hours note, model note, Scan settings, picker, Conditions, movers, write-up) and collapses the sidebar behind its toggle, hidden from keyboard focus while collapsed; the movers dataframe scrolls horizontally inside its own frame, never the page.

## Elevation & Depth

Flat. There are no shadows. Depth is tonal: Sidebar Rail is darker than Night Ground, and Raised Panel sits one step lighter, outlined by a 1px Hairline. Selection is a tonal fill (Selected Row), not a lift. Focus is a 2px Forecast Blue outline offset 2px.

### Named Rules
**The Flat Board Rule.** Surfaces separate by tone and hairline only; nothing casts a shadow.

## Shapes

One gentle corner everywhere: 6px on panels, inputs, buttons and widget borders (Streamlit `baseRadius` and `buttonRadius`). The coverage band is a slightly tighter 4px strip, legend keys are 12px squares at 2px, and outcome badges are full pills. Every panel, table and widget shares the same 1px Hairline border (`showWidgetBorder` on).

## Components

### Buttons
- **Shape:** Gentle 6px corners.
- **Primary:** Action Blue fill with white text and a leading Material icon where Streamlit supplies one (Run scan, delete actions).
- **Secondary:** Streamlit's default bordered button on the dark ground.
- **Focus:** 2px Forecast Blue outline, 2px offset.

### Chips (outcome badges)
- **Style:** Pill, 13px semibold, 2px by 9px, 1px border in a darker shade of the text colour over a near-black tint of the same hue.
- **Variants:** Documented (green), Conflicting (amber), Incomplete (red), No catalyst (muted, untinted), Category (link blue).

### Cards / Containers
- **Corner Style:** 6px.
- **Background:** Raised Panel.
- **Shadow Strategy:** None (see Elevation).
- **Border:** 1px Hairline.
- **Internal Padding:** 18px by 22px.

### Inputs / Fields
- **Style:** Streamlit selectbox, text input and toggle on the theme: Raised Panel fill, Hairline border, 6px corners; toggles fill Action Blue when on.

### Navigation
- **Style:** Streamlit sidebar radio on Sidebar Rail, app name as a subheader, a divider, then a muted "Write-up model" caption with the provider and the model id in mono. Collapses behind the sidebar toggle on phones.

### Conditions Panel (signature)
A full-width panel: the coverage verdict, a head row (Conditions label, issue time, stock count and duration, amber warnings), the 22px coverage band, a legend with counts, and the filters line. The band stacks Fresh (solid Forecast Blue), Stale (amber hatch at 135deg) and Not checked (grey hatch at 45deg, #59616D on #2A3039) over the empty Night Ground track, each segment at least 6px; missing prices show as the empty track. The band carries an aria-label with every count.

### Movers Table (signature)
A Streamlit dataframe with single-row selection. The Gap column fills on the five-band ramp in 600 weight; the Research column is coloured by outcome. A Change column follows Symbol only when an earlier scan exists that same New York day; it shows New, Up n or Down n in Board Amber at 600 weight. The shown row's # and Symbol cells take Selected Row in 700 weight. A gap-ramp legend sits above and a muted caption below names the shown symbol. Per-column fonts are not available in `st.dataframe`, so tickers in the table stay in the sans.

### Write-up Panel (signature)
A Raised Panel with the ticker in mono and the gap as its title, the company and price line, outcome and category badges, the summary at body size, uncertainty in muted meta, a numbered source list (E1, E2... in muted tabular figures, links underlined at 3px offset), and a footer above a hairline rule with news count, web search and model timing. A caption below separates a sourced event from the inferred link to the move.

## Do's and Don'ts

### Do:
- **Do** pass all theming through `theme.py` theme options and its single injected stylesheet; keep every control a standard Streamlit control.
- **Do** band gaps with `gap_fill` on the five fixed steps so a value reads the same in every scan.
- **Do** pair every trust state with a pattern or word: hatched stale, labelled counts, aria-label on the band.
- **Do** use tabular figures for every number and hold prose to 65ch.
- **Do** use Action Blue, not Forecast Blue, behind white button text.

### Don't:
- **Don't** use green or red for price direction; they are reserved for research outcome.
- **Don't** add a light theme or a grey default Streamlit surface; the board is dark only, by the user's choice.
- **Don't** add shadows or extra radii; tone, a 1px Hairline and 6px corners carry every surface.
- **Don't** signal stale or missing data with colour alone.
