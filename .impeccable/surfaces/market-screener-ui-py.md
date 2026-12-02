---
version: 1
slug: "market-screener-ui-py"
primary_target: "market_screener/ui.py"
related_targets: []
---

# Market Screener dashboard

Mode: Operate. A browser workspace opened by a desktop launcher, used at a desk during morning premarket research, often before dawn beside other trading windows. Task: run a scan, judge whether it is trustworthy, scan the movers, read a mover's sourced write-up. User answers: scan health first; avoid cramped layouts and unfamiliar controls; dark, like a departures board.

## Direction contract

THESIS: Each scan reads like a morning forecast on a night board: conditions and confidence first, then the outlook per mover. It refuses both the neon green/red trading terminal and the default grey Streamlit dashboard.

OWN-WORLD: Charcoal night ground #14171C, raised panels #1C2027, hairline borders #2C323C, bone text #EEF1F4, muted #9AA3AF. Forecast blue #5B9BE6 marks action and fresh prices; board amber #E3A93B marks stale prices and changes. Gaps sit on a fixed five-step blue-to-orange temperature ramp, never green/red. One sans with tabular figures; tickers in mono as data. One border and radius system for every panel, table and card. Stale is hatched and labelled, never colour alone.

STORY: The visitor runs a scan, reads the Conditions strip (issue time, fresh/stale/no-price coverage) to decide whether to trust it, scans the banded movers table, selects a mover, and reads its write-up with numbered sources beside the table.

FIRST VIEWPORT: Dark sidebar with page navigation (Scan, Connections, History) and the active model. Main: page title with Run scan on the right; full-width Conditions panel with issue time and the stacked coverage band plus counts, the dominant region; below, movers table (five-eighths) with single-row selection, and the selected mover's write-up panel (three-eighths), prose held to 65 characters. Signature move: coverage drawn as a forecast band and gaps banded like a temperature map.

FORM: Morning Forecast, position 4 of my grounded list, with the Departures Board palette raised in by the user's steer; seed:1c111a6adb7e1943

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
