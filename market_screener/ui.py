from __future__ import annotations

import hashlib
import html
import json
import sqlite3
from datetime import datetime
from datetime import time as clock
from pathlib import Path
from urllib.parse import urlsplit

import pandas as pd
import streamlit as st
from pydantic import ValidationError

from market_screener import runner
from market_screener.credentials import (
    ENVIRONMENT_NAMES,
    CredentialError,
    environment_key,
    forget_key,
    remember_key,
    saved_key,
    secure_storage,
)
from market_screener.diagnostics import (
    NEW_YORK,
)
from market_screener.evidence import EvidenceSet
from market_screener.models import ModelListError, available_models
from market_screener.settings import (
    DEFAULT_MODELS,
    WATCHLIST_LIMIT,
    Provider,
    Settings,
    data_directory,
    hosted,
    load_settings,
    save_settings,
    ticker,
)
from market_screener.sources import SourceKind, label, support_note
from market_screener.storage import (
    delete_all_history,
    delete_data_checks,
    delete_scans,
    recent_data_checks,
    recent_scans,
    scan_candidates,
    scan_json_path,
    scan_summary,
)
from market_screener.theme import (
    AMBER,
    CSS,
    GAP_BANDS,
    GREEN,
    MUTED,
    RED,
    SELECTED,
    TEXT,
    gap_fill,
)
from market_screener.universe import cached_listings, load_funds
from market_screener.websearch import company_name


def phone() -> bool:
    """Whether the browser is a phone, from its User-Agent ("Mobile" on iPhone and Android).

    Streamlit cannot report the screen width, so tables use this to keep the columns
    that matter within a phone's width instead of hiding them behind a sideways scroll.
    """
    try:
        return "Mobi" in (st.context.headers.get("User-Agent") or "")
    except Exception:  # no browser, such as in tests
        return False


def page_intro(title: str, purpose: str, notice: str | None = None) -> None:
    """The same header on every page: title, one-line purpose, and any limit to know."""
    st.header(title, anchor=False)
    st.caption(purpose)
    if notice:
        st.info(notice, icon=":material/info:")


def plural(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def shown(value: float | None, pattern: str) -> str:
    """Format a number for a table, with a dash for a missing value."""
    return "—" if value is None else pattern.format(value)


def eastern(value: str | None) -> str:
    if not value:
        return "—"
    return datetime.fromisoformat(value).astimezone(NEW_YORK).strftime("%b %d, %Y %H:%M")


def md(text: str) -> str:
    """Escape text from articles or the model so Streamlit shows it literally.

    Streamlit renders $...$ as math and [..](..) as links, which would garble prices
    such as "$13.8 million" and let source text inject links.
    """
    for char in ("\\", "$", "[", "]", "*", "_", "`", "<", ">", "#", "~"):
        text = text.replace(char, "\\" + char)
    return text


def premarket_open(now: datetime | None = None) -> bool:
    """Weekday 04:00-09:30 New York time. Market holidays are not checked."""
    local = (now or datetime.now(NEW_YORK)).astimezone(NEW_YORK)
    return local.weekday() < 5 and clock(4) <= local.time() < clock(9, 30)


OUTCOME_CLASSES = {
    "Documented event": "ms-documented",
    "No verified catalyst found": "ms-nocatalyst",
    "Conflicting evidence": "ms-conflicting",
    "Research incomplete": "ms-incomplete",
}
SHORT_OUTCOMES = {
    "Documented event": "Documented",
    "No verified catalyst found": "No catalyst found",
    "Conflicting evidence": "Conflicting",
    "Research incomplete": "Incomplete",
}

# Shorter names for the narrow Research column; write-ups show the full category.
TABLE_CATEGORIES = {
    "management_change": "management",
    "merger_acquisition": "M&A",
    "offering_financing": "financing",
    "contract_partnership": "contract",
    "analyst_action": "analyst",
    "sector_macro": "sector",
}


def clock_et(value: str | None) -> str:
    if not value:
        return "—"
    return datetime.fromisoformat(value).astimezone(NEW_YORK).strftime("%H:%M")


def scan_page(settings: Settings) -> None:
    try:
        scans = recent_scans(limit=50)
    except (OSError, sqlite3.Error, ValueError):
        scans = None
    running = runner.busy()

    # Running a new scan lives top right with its options; viewing a saved scan lives
    # next to the results it changes, further down.
    title, action = st.columns([3, 2], vertical_alignment="top")
    with title:
        st.header("Premarket scan", anchor=False)
        st.caption("Scan every US-listed stock, then research the biggest movers.")
    with action:
        run = st.button(
            "Run scan",
            type="primary",
            icon=":material/play_arrow:",
            key="run_scan",
            width="stretch",
            disabled=running,
        )
        st.html(market_hours_note())
        option, adjust = st.columns([3, 2], vertical_alignment="center")
        option.html(write_up_note(settings))
        with adjust.popover("Scan settings", icon=":material/tune:", width="stretch"):
            screening_settings(settings)
    if run and not running:
        keys = st.session_state.get("session_keys", {})
        runner.start_scan(settings, settings.write_ups, keys.get("Firecrawl"))
        st.rerun()
    job_status()
    if message := st.session_state.pop("scan_flash", None):
        st.info(message, icon=":material/info:")

    if scans is None:
        st.error("Saved scans could not be read. Your saved files have not been changed.")
        return
    if not scans:
        conditions(None, settings)
        st.subheader("No scans yet", anchor=False)
        st.write(
            "Run a scan to check every US-listed stock's premarket price. Conditions will "
            "show how many prices are fresh, and the biggest movers appear here with an AI "
            "write-up of why each may be moving."
        )
        watchlist_section(None, settings)
        return
    chosen = scan_picker(scans)
    show_scan(chosen, settings, previous_with_movers(scans, chosen))


WATCH_STATUS = {
    "Stale": "Stale price",
    "No premarket price today": "No premarket trading yet",
    "No previous close": "No previous close",
    "Not a stock": "Not a stock or ETF",
    "No quote returned": "Not found on Yahoo Finance",
    "Retrieval failed": "Could not fetch",
}


def watch_status(quote: dict, movers: dict[str, int], minimum_gap: float) -> str:
    """Where a watchlist stock stood in a scan, in a few words."""
    if rank := movers.get(quote["symbol"]):
        return f"Mover #{rank}"
    if quote["status"] == "Fresh":
        gap = quote.get("gap_pct")
        if gap is not None and abs(gap) >= minimum_gap and not quote.get("watchlist"):
            return "Not a mover: added after this scan"
        return f"Under the {minimum_gap:g}% gap"
    return WATCH_STATUS.get(quote["status"], quote["status"])


@st.cache_data(max_entries=4, show_spinner=False)
def scan_file_rows(path: str, modified: float) -> dict[str, dict]:
    """Every stock's row in a saved scan file, by symbol (`modified` keys the cache)."""
    data = json.loads(Path(path).read_text("utf-8"))
    return {row["symbol"]: row for row in data.get("rows") or []}


def watch_rows(summary: dict | None, symbols: list[str]) -> dict[str, dict]:
    """The shown scan's row for each watchlist stock, including ones added after it.

    The scan summary keeps the stocks that were on the watchlist then; the scan's file
    keeps every stock, so a stock added later still shows the price that scan saw.
    """
    rows = {quote["symbol"]: quote for quote in (summary or {}).get("watchlist") or []}
    missing = [symbol for symbol in symbols if symbol not in rows]
    if summary and missing:
        path = scan_json_path(datetime.fromisoformat(summary["started_at"]))
        try:
            saved = scan_file_rows(str(path), path.stat().st_mtime)
        except (OSError, ValueError, KeyError):
            saved = {}
        rows.update({symbol: saved[symbol] for symbol in missing if symbol in saved})
    return rows


def watchlist_section(scan_id: int | None, settings: Settings) -> None:
    """The watchlist's prices in the shown scan, and the editor for the next scan."""
    summary = scan_summary(scan_id) if scan_id else None
    entries = (summary or {}).get("watchlist") or []
    st.html("<div class='ms-gap'></div>")
    head, edit = st.columns([4, 1], vertical_alignment="center")
    head.html(f"<div class='ms-label'>Watchlist <span>{len(settings.watchlist)}</span></div>")
    empty = not settings.watchlist
    with edit.popover(
        "Add stocks" if empty else "Edit watchlist",
        icon=":material/add:" if empty else ":material/edit:",
        type="primary" if empty else "secondary",
        width="stretch",
    ):
        watchlist_editor(settings)
    if message := st.session_state.pop("watchlist_flash", None):
        st.success(message, icon=":material/check:")
    if message := st.session_state.pop("watch_toast", None):
        st.toast(message, icon=":material/arrow_downward:")
    if not settings.watchlist:
        st.caption(
            "Add stocks you always want checked. Every scan shows their premarket price, "
            "and they count as movers, with a write-up, whenever they gap at least the "
            "minimum, even if they are below your price or volume floor."
        )
        return
    symbols = settings.watchlist
    rows = watch_rows(summary, symbols)
    names = watch_choices(str(data_directory()))
    order = [item["quote"]["symbol"] for item in scan_candidates(scan_id)] if scan_id else []
    movers = {symbol: rank for rank, symbol in enumerate(order, 1)}
    minimum = ((summary or {}).get("filters") or {}).get("minimum_gap", settings.minimum_gap)
    watched_then = {quote["symbol"] for quote in entries}
    key = f"watch_{scan_id}"

    def pick_watched() -> None:
        """A mover opens its write-up below; anything else says why there is none."""
        cells = st.session_state[key].selection.cells
        if not cells or cells[0][0] >= len(symbols):
            return
        symbol = symbols[cells[0][0]]
        if symbol in movers:
            st.session_state[f"picked_{scan_id}"] = order.index(symbol)
            st.session_state.watch_toast = f"Showing {symbol}'s write-up below"
        else:
            st.session_state.watch_note = (
                f"{symbol} is not a mover in this scan, so it has no write-up."
            )

    def status(symbol: str) -> str:
        if summary is None:
            return "Checked from your first scan"
        if symbol in rows:
            return watch_status(rows[symbol], movers, minimum)
        return "Not in this scan" if symbol in watched_then else "Added after this scan"

    frame = pd.DataFrame(
        [
            {
                "Symbol": symbol,
                "Name": company_name(symbol, rows.get(symbol, {}).get("name") or "")
                if symbol in rows
                else names.get(symbol, ""),
                "Gap": rows.get(symbol, {}).get("gap_pct"),
                "Price": rows.get(symbol, {}).get("premarket_price"),
                "Time (ET)": clock_et(rows.get(symbol, {}).get("premarket_time")),
                "Status": status(symbol),
            }
            for symbol in symbols
        ]
    )
    styled = (
        frame.style.map(
            lambda gap: (
                f"background-color: {fill}; font-weight: 600" if (fill := gap_fill(gap)) else ""
            ),
            subset=["Gap"],
        )
        .map(
            lambda text: (
                f"color: {TEXT}; font-weight: 600"
                if text.startswith("Mover")
                else f"color: {MUTED}"
            ),
            subset=["Status"],
        )
        .format({"Gap": "{:+.1f}%", "Price": "{:,.2f}"}, na_rep="—")
        .hide(axis="index")
    )
    st.dataframe(
        styled,
        hide_index=True,
        width="stretch",
        on_select=pick_watched,
        column_order=["Symbol", "Gap", "Price", "Status"] if phone() else None,
        selection_mode="single-cell",
        key=key,
        column_config={
            "Symbol": st.column_config.TextColumn(width=72),
            "Name": st.column_config.TextColumn(width="medium"),
            "Gap": st.column_config.Column(width=76),
            "Price": st.column_config.Column(width=70),
            "Time (ET)": st.column_config.TextColumn(width=70),
            "Status": st.column_config.TextColumn(
                help="Movers have a write-up with the movers below."
            ),
        },
    )
    added = [symbol for symbol in symbols if summary and symbol not in watched_then]
    notes = []
    if note := st.session_state.pop("watch_note", None):
        notes.append(note)
    elif movers.keys() & set(symbols):
        notes.append("Click a mover to show its write-up below.")
    if added:
        notes.append(
            f"Added after this scan: {', '.join(added)}. Prices are from this scan; "
            "from the next scan on they count as movers whenever they gap enough."
        )
    for text in notes:
        st.caption(text)


@st.cache_data(ttl=600, show_spinner=False)
def watch_choices(folder: str) -> dict[str, str]:
    """Every US stock and ETF from the latest symbol download: symbol -> short name.

    Read from the files a scan saves, so opening the editor never downloads anything.
    `folder` is the data folder, part of the cache key, so each folder gets its own list.
    """
    try:
        funds = load_funds(Path(folder))
        stocks = {
            item.symbol: company_name(item.symbol, item.name)
            for item in cached_listings(Path(folder))
        }
    except (OSError, ValueError):
        return {}
    return dict(sorted({**funds, **stocks}.items()))


def watchlist_editor(settings: Settings) -> None:
    """Pick stocks by company name or ticker; a ticker not in the list can be typed too."""
    names = watch_choices(str(data_directory()))
    if not names:
        watch_choices.clear()  # retry after the first scan saves the list
    options = list(dict.fromkeys([*settings.watchlist, *names]))
    with st.form("watchlist_form", border=False):
        chosen = st.multiselect(
            "Stocks to always check",
            options,
            default=settings.watchlist,
            format_func=lambda symbol: f"{symbol} · {names[symbol]}" if symbol in names else symbol,
            accept_new_options=True,
            max_selections=WATCHLIST_LIMIT,
            filter_mode="contains",
            select_all=False,  # "select all matches" would add dozens by mistake
            placeholder="Search by company or ticker, such as Apple or AAPL",
        )
        saved = st.form_submit_button("Save watchlist", type="primary", width="stretch")
        st.caption(
            f"Search {len(names):,} US stocks and ETFs by name or ticker, or type any ticker. "
            f"Up to {WATCHLIST_LIMIT}. Applies to the next scan."
            if names
            else f"Type a ticker, then press Enter. Up to {WATCHLIST_LIMIT}. Run a scan once "
            "to search by company name too."
        )
    if not saved:
        return
    bad = []
    for symbol in chosen:
        try:
            clean = ticker(symbol)
        except ValueError:
            bad.append(symbol)
            continue
        # A typed word such as "microsoft" is a search, not a ticker: US tickers have at
        # most five letters before any class suffix.
        if names and clean not in names and len(clean.split("-")[0]) > 5:
            bad.append(symbol)
    if bad:
        st.error(
            f"Not a ticker symbol: {', '.join(bad)}. Search by company name and pick it from "
            "the list, or type a ticker such as AAPL or BRK.B."
        )
        return
    try:
        updated = Settings(**{**settings.model_dump(), "watchlist": chosen})
        save_settings(updated)
    except (ValidationError, ValueError):
        st.error(f"Use at most {WATCHLIST_LIMIT} ticker symbols.")
        return
    except OSError:
        st.error("The watchlist could not be saved. Check permissions for your app data folder.")
        return
    st.session_state.settings = updated
    unknown = [symbol for symbol in updated.watchlist if names and symbol not in names]
    added = [symbol for symbol in updated.watchlist if symbol not in settings.watchlist]
    removed = [symbol for symbol in settings.watchlist if symbol not in updated.watchlist]
    changes = " · ".join(
        part
        for part in (
            f"Added {', '.join(added)}" if added else "",
            f"Removed {', '.join(removed)}" if removed else "",
        )
        if part
    )
    st.session_state.watchlist_flash = (
        (changes or "Watchlist saved")
        + "."
        + (
            f" Not in the US stock list: {', '.join(unknown)}. If that isn't a real ticker, "
            "the scan will show it as not found."
            if unknown
            else ""
        )
    )
    st.rerun()


def ago(value: str, now: datetime | None = None) -> str:
    """How long ago a timestamp was, in words: 'just now', '12 min ago', '2 h 7 min ago'."""
    minutes = int(
        ((now or datetime.now(NEW_YORK)) - datetime.fromisoformat(value)).total_seconds() // 60
    )
    if minutes < 1:
        return "just now"
    if minutes < 60:
        return f"{minutes} min ago"
    if minutes < 24 * 60:
        hours, rest = divmod(minutes, 60)
        return f"{hours} h {rest} min ago" if rest else f"{hours} h ago"
    return plural(minutes // (24 * 60), "day") + " ago"


def write_up_note(settings: Settings) -> str:
    """Who writes up the movers after a scan, or that write-ups are off (set in Scan settings)."""
    if not settings.write_ups:
        return "<div class='ms-session'>Write-ups are off for new scans</div>"
    return (
        f"<div class='ms-session'>Write-ups by {html.escape(settings.provider.value)}: "
        f"<code>{html.escape(settings.model)}</code></div>"
    )


def market_hours_note(now: datetime | None = None) -> str:
    if premarket_open(now):
        return "<div class='ms-session'>Premarket is open now · closes 09:30 ET</div>"
    return (
        "<div class='ms-session ms-warn'>Premarket is closed (04:00–09:30 ET weekdays): "
        "a scan now finds no fresh prices</div>"
    )


def scan_picker(scans: list[dict]) -> int:
    """Which saved scan the results below show; newest first."""
    ids = [scan["id"] for scan in scans]
    current = st.session_state.get("current_scan_id")
    labels = {
        scan["id"]: f"{eastern(scan['started_at'])} ET · {plural(scan['candidates'], 'mover')}"
        f" · {ago(scan['started_at'])}"
        for scan in scans
    }
    # The labels say "12 min ago", so they change every minute, and Streamlit rebuilds a
    # select box whose labels change, resetting it to the newest scan. Keep the chosen scan
    # in current_scan_id and restore it on every run, so clicking a table cell later never
    # jumps to another scan.
    st.session_state.scan_picker = current if current in ids else ids[0]

    def remember() -> None:
        st.session_state.current_scan_id = st.session_state.scan_picker

    picker, _ = st.columns([2, 3])
    return picker.selectbox(
        "Showing scan",
        ids,
        format_func=labels.get,
        key="scan_picker",
        on_change=remember,
        help="Pick a saved scan to view. Older scans are also listed on History.",
    )


@st.fragment(run_every=1.0)
def job_status(compact: bool = False) -> None:
    """Live progress of a background scan; redraws the app once when it finishes."""
    job = runner.current()
    if job is None:
        return
    if job.finished:
        if st.session_state.get("seen_job") != job.id:
            st.session_state.seen_job = job.id
            if job.scan_id:
                st.session_state.current_scan_id = job.scan_id
            if job.error or job.note:
                st.session_state.scan_flash = job.error or job.note
            st.rerun(scope="app")
        return
    if job.total:
        progress = f"{job.stage}: {job.done} of {job.total}"
        fraction = min(job.done / job.total, 1.0)
    else:
        progress, fraction = job.stage, 0.0
    if compact:
        st.caption(f"Scan running · {progress}")
        return
    st.progress(fraction, text=progress)
    if job.recent:
        st.caption("Latest: " + " · ".join(job.recent))
    st.caption("It keeps running while you use the app. Results fill in as each finishes.")


SCREEN_FILTERS = (
    "minimum_gap",
    "maximum_candidates",
    "minimum_price",
    "minimum_average_volume",
    "freshness_minutes",
)
SCAN_SETTINGS = (*SCREEN_FILTERS, "write_ups", "news_lookback_hours", "web_search_max_credits")


def load_defaults() -> None:
    """Fill the settings form with the defaults; nothing is saved until Save."""
    for name in SCAN_SETTINGS:
        st.session_state.pop(f"ss_{name}", None)
    st.session_state.ss_defaults = True


def screening_settings(settings: Settings) -> None:
    """Edit the next scan's settings; saved when you press Save."""
    base = Settings() if st.session_state.get("ss_defaults") else settings
    with st.form("screening"):
        filters, research = st.columns(2, gap="medium")
        with filters:
            st.html("<div class='ms-label'>Which movers</div>")
            values = {
                "minimum_gap": st.number_input(
                    "Minimum gap, up or down (%)",
                    0.0,
                    1000.0,
                    float(base.minimum_gap),
                    0.5,
                    key="ss_minimum_gap",
                    help="How far the premarket price must be from yesterday's close.",
                ),
                "maximum_candidates": st.number_input(
                    "Movers to keep",
                    1,
                    100,
                    base.maximum_candidates,
                    key="ss_maximum_candidates",
                    help="The biggest moves are kept and researched; the rest are counted.",
                ),
                "minimum_price": st.number_input(
                    "Minimum premarket price (USD)",
                    0.0,
                    10000.0,
                    float(base.minimum_price),
                    0.5,
                    key="ss_minimum_price",
                    help="Skips penny stocks.",
                ),
                "minimum_average_volume": st.number_input(
                    "Minimum average daily volume (shares)",
                    0,
                    1_000_000_000,
                    base.minimum_average_volume,
                    10_000,
                    key="ss_minimum_average_volume",
                    help="Three-month average. Skips thinly traded stocks.",
                ),
                "freshness_minutes": st.number_input(
                    "Fresh price: at most this old (minutes)",
                    1,
                    60,
                    base.freshness_minutes,
                    key="ss_freshness_minutes",
                    help="Older premarket prices count as stale and are not ranked.",
                ),
            }
        with research:
            st.html("<div class='ms-label'>Research</div>")
            values["write_ups"] = st.checkbox(
                "Write up movers after each scan",
                value=base.write_ups,
                key="ss_write_ups",
                help="Fetch news for the movers and have your AI model write up each one.",
            )
            values["news_lookback_hours"] = st.number_input(
                "News from the last (hours)",
                1,
                168,
                base.news_lookback_hours,
                key="ss_news_lookback_hours",
            )
            values["web_search_max_credits"] = st.number_input(
                "Firecrawl credits per scan, at most",
                0,
                1000,
                base.web_search_max_credits,
                key="ss_web_search_max_credits",
                help="Web search runs only for movers with no Yahoo Finance news. "
                "0 turns web search off.",
            )
            if values["web_search_max_credits"] == 0:
                st.caption("Web search is off for scans.")
        save, reset = st.columns(2)
        saved = save.form_submit_button("Save", type="primary", width="stretch")
        reset.form_submit_button("Load defaults", width="stretch", on_click=load_defaults)
        st.caption(
            "Defaults loaded: press Save to use them."
            if st.session_state.get("ss_defaults")
            else "Applies to the next scan. Saved scans keep the settings they used."
        )
    if not saved:
        return
    try:
        updated = Settings(**{**settings.model_dump(), **values})
        save_settings(updated)
    except (ValidationError, ValueError):
        st.error("Check the values: each must be within the range shown.")
        return
    except OSError:
        st.error("Settings could not be saved. Check permissions for your app data folder.")
        return
    st.session_state.settings = updated
    st.session_state.ss_defaults = False
    st.session_state.scan_flash = "Scan settings saved. They apply to the next scan."
    st.rerun()


def previous_with_movers(scans: list[dict], scan_id: int) -> int | None:
    """The latest earlier scan from the same New York day that found movers, if any.

    Scans with no movers (for example overnight runs) would make every mover look new.
    """
    ids = [scan["id"] for scan in scans]  # newest first
    day = eastern(scans[ids.index(scan_id)]["started_at"])[:12]
    for scan in scans[ids.index(scan_id) + 1 :]:
        if eastern(scan["started_at"])[:12] != day:
            return None
        if scan["candidates"]:
            return scan["id"]
    return None


GOOD_COVERAGE, PARTIAL_COVERAGE = 0.4, 0.15


def coverage_verdict(fresh: int, stale: int, started_at: str) -> str:
    """One line on how far to trust this scan, judged at the time it ran.

    Coverage is the share of stocks with a premarket price today whose price is fresh;
    most listed stocks never trade before the open, so they do not count against it.
    Thresholds: first live scan (05:23 ET, Dec 2 2026) was 17.5%. Retune with more scans.
    """
    if not premarket_open(datetime.fromisoformat(started_at)):
        if not fresh:
            return "No coverage: scanned outside premarket hours"
        return f"Low coverage: scanned outside premarket hours, {fresh:,} fresh prices"
    priced = fresh + stale
    if not priced:
        return "No coverage: no stock had a premarket price yet"
    share = fresh / priced
    figures = f"{fresh:,} of {priced:,} premarket prices are fresh ({share:.0%})"
    if share >= GOOD_COVERAGE:
        return f"Good coverage: {figures}"
    if share >= PARTIAL_COVERAGE:
        return f"Partial coverage: {figures}"
    return f"Low coverage: {figures}"


def filters_line(filters: dict) -> str:
    return (
        f"Filters: gap at least {filters['minimum_gap']:g}% · top "
        f"{filters['maximum_candidates']:g} · price at least ${filters['minimum_price']:g} · "
        f"average volume at least {filters['minimum_average_volume']:,.0f} · fresh means at "
        f"most {filters['freshness_minutes']:g} minutes old"
    )


def conditions(summary: dict | None, settings: Settings) -> None:
    """The Conditions panel: when the scan ran and how trustworthy its prices are."""
    if summary is None:
        filters = filters_line(settings.model_dump(include=set(SCREEN_FILTERS)))
        st.html(
            "<div class='ms-panel'><div class='ms-head'><strong>Conditions</strong>"
            "<span>No scan yet</span></div>"
            f"<div class='ms-filters'>{html.escape(filters)}</div></div>"
        )
        return
    filters = (
        filters_line(summary["filters"])
        if summary.get("filters")
        else "Filters: not recorded for this scan"
    )
    counts = summary.get("status_counts") or {}
    total = max(summary.get("universe_size") or 0, 1)
    fresh = counts.get("Fresh", 0)
    stale = counts.get("Stale", 0)
    missing = counts.get("No premarket price today", 0)
    other = total - fresh - stale - missing

    def segment(css: str, count: int) -> str:
        if not count:
            return ""
        return f"<span class='{css}' style='width:{100 * count / total:.3f}%'></span>"

    verdict = coverage_verdict(fresh, stale, summary["started_at"])
    low = verdict.startswith(("Low", "No"))
    recorded = (summary.get("filters") or {}).get("freshness_minutes")
    fresh_minutes = recorded or settings.freshness_minutes
    started = datetime.fromisoformat(summary["started_at"])
    old = fresh and (datetime.now(NEW_YORK) - started).total_seconds() > 15 * 60
    age = (
        f"<span class='ms-warn'>Scanned {ago(summary['started_at'])}: prices have moved "
        "since</span>"
        if old
        else f"<span>Scanned {ago(summary['started_at'])}</span>"
    )
    failed = summary.get("failed_batches") or 0
    failed_note = (
        f"<span class='ms-warn'>{plural(failed, 'quote batch')} failed, so some stocks "
        "were not checked</span>"
        if failed
        else ""
    )
    st.html(
        f"<div class='ms-panel'>"
        f"<div class='ms-verdict{' ms-low' if low else ''}'>{html.escape(verdict)}</div>"
        f"<div class='ms-ref'>Coverage is the share of stocks with a premarket price today "
        f"whose price is at most {fresh_minutes:g} minutes old"
        f"{'' if recorded else ' (current setting)'}: good from "
        f"{GOOD_COVERAGE:.0%}, partial from {PARTIAL_COVERAGE:.0%}. It rises toward the open."
        f"</div>"
        f"<div class='ms-head'><strong>Conditions</strong>"
        f"<span>{eastern(summary['started_at'])} ET</span>{age}"
        f"<span class='ms-num'>{total:,} stocks in {summary.get('seconds', 0):.1f}s</span>"
        f"{failed_note}</div>"
        f"<div class='ms-band' role='img' aria-label='{fresh:,} fresh, {stale:,} stale, "
        f"{missing:,} with no premarket price, {other:,} other'>"
        f"{segment('ms-fresh', fresh)}{segment('ms-stale', stale)}"
        f"{segment('ms-other', other)}</div>"
        f"<div class='ms-legend'>"
        f"<span><i class='ms-key ms-fresh'></i>Fresh <b>{fresh:,}</b></span>"
        f"<span><i class='ms-key ms-stale'></i>Stale <b>{stale:,}</b></span>"
        f"<span><i class='ms-key ms-none'></i>No premarket price <b>{missing:,}</b></span>"
        f"<span><i class='ms-key ms-other'></i>Not a stock or not checked <b>{other:,}</b></span>"
        f"</div><div class='ms-filters'>{html.escape(filters)}</div></div>"
    )


def research_label(analysis: dict | None) -> str:
    if analysis is None:
        return "Not researched"
    label = SHORT_OUTCOMES.get(analysis["outcome"], analysis["outcome"])
    category = analysis.get("category")
    if category and category != "none":
        label += f" · {TABLE_CATEGORIES.get(category, category.replace('_', ' '))}"
    return label


def rank_changes(rows: list[dict], previous: list[dict] | None) -> list[str]:
    """How each mover's rank moved since the previous scan that day."""
    if previous is None:
        return [""] * len(rows)
    before = {item["quote"]["symbol"]: item["rank"] for item in previous}
    changes = []
    for item in rows:
        old = before.get(item["quote"]["symbol"])
        if old is None:
            changes.append("New")
        elif old > item["rank"]:
            changes.append(f"▲ {old - item['rank']}")
        elif old < item["rank"]:
            changes.append(f"▼ {item['rank'] - old}")
        else:
            changes.append("")
    return changes


RESEARCH_COLOURS = {
    "Documented": GREEN,
    "No catalyst found": MUTED,
    "Conflicting": AMBER,
    "Incomplete": RED,
    "Not researched": MUTED,
}


def movers_table(rows: list[dict], previous: list[dict] | None = None, picked: int = 0):
    """The movers: gaps shaded on the fixed ramp, changes in amber, the shown row marked."""
    changes = rank_changes(rows, previous)
    frame = pd.DataFrame(
        [
            {
                "#": item["rank"],
                "Symbol": ("★ " if item["quote"].get("watchlist") else "")
                + item["quote"]["symbol"],
                **({"Change": change} if previous is not None else {}),
                "Gap": item["quote"].get("gap_pct"),
                "Price": item["quote"].get("premarket_price"),
                "Time (ET)": clock_et(item["quote"].get("premarket_time")),
                "Research": research_label(item["analysis"]),
            }
            for item, change in zip(rows, changes, strict=True)
        ]
    )

    def shade(gap):
        fill = gap_fill(gap)
        return f"background-color: {fill}; font-weight: 600" if fill else ""

    def research(label):
        colour = RESEARCH_COLOURS.get(str(label).split(" · ")[0], MUTED)
        return f"color: {colour}"

    def shown_row(column):
        return [
            f"background-color: {SELECTED}; font-weight: 700" if i == picked else ""
            for i in range(len(column))
        ]

    styled = (
        frame.style.map(shade, subset=["Gap"])
        .map(research, subset=["Research"])
        .apply(shown_row, subset=["#", "Symbol"])
        .format({"Gap": "{:+.1f}%", "Price": "{:,.2f}"}, na_rep="—")
        .hide(axis="index")
    )
    if previous is not None:
        styled = styled.map(
            lambda value: f"color: {AMBER}; font-weight: 600" if value else "",
            subset=["Change"],
        )
    return styled


def not_researched_reason(status: str | None, running: bool) -> str:
    """Why a mover has no write-up, from the scan's recorded research status."""
    if running:
        return "Being written up now. It appears here when it is done."
    if status == "off":
        return "Write-ups were off for this scan."
    if status and status.startswith("skipped:"):
        return f"Write-ups were skipped: {status.removeprefix('skipped:').strip()}"
    return "Not written up: the write-ups stopped before this mover. Use Research remaining."


def research_notice(scan_id: int, summary: dict, rows: list[dict], settings: Settings) -> None:
    """Say when write-ups are incomplete and offer to finish them."""
    status = summary.get("research")
    job = runner.current()
    running = runner.busy() and job is not None and job.scan_id == scan_id
    missing = sum(1 for item in rows if item["analysis"] is None)
    retry = sum(1 for item in rows if runner.needs_research(item))
    # A scan run with write-ups off is complete as it is; only offer to finish real gaps.
    if not retry or running or (status == "off" and retry == missing):
        return
    if status and status.startswith("skipped:"):
        text = f"Write-ups were skipped: {status.removeprefix('skipped:').strip()}"
    elif missing:
        text = f"Write-ups stopped after {len(rows) - missing} of {plural(len(rows), 'mover')}."
    else:
        text = (
            f"{plural(retry, 'write-up')} could not finish. Retry "
            f"{'it' if retry == 1 else 'them'} after fixing web search or the model."
        )
    note, button = st.columns([4, 1], vertical_alignment="center")
    note.html(f"<div class='ms-alert'>{html.escape(text)}</div>")
    if button.button(
        f"Research remaining {retry}" if missing else f"Retry {retry}",
        icon=":material/refresh:",
        key=f"research_remaining_{scan_id}",
        disabled=runner.busy(),
        width="stretch",
    ):
        keys = st.session_state.get("session_keys", {})
        runner.start_research(scan_id, settings, keys.get("Firecrawl"))
        st.rerun()


def show_scan(scan_id: int, settings: Settings, previous_id: int | None = None) -> None:
    summary = scan_summary(scan_id)
    if summary is None:
        conditions(None, settings)
        st.warning("This scan was deleted.")
        return
    rows = scan_candidates(scan_id)
    conditions(summary, settings)
    watchlist_section(scan_id, settings)  # your own stocks first, then the movers
    if not rows:
        started = datetime.fromisoformat(summary["started_at"])
        if not premarket_open(started):
            st.info(
                f"Scanned at {clock_et(summary['started_at'])} ET, outside premarket hours "
                "(04:00–09:30 ET weekdays), so no prices were fresh. Run a scan during "
                "premarket.",
                icon=":material/schedule:",
            )
            return
        filtered = summary.get("filtered_out") or {}
        reason = (
            " Filtered out: "
            + ", ".join(f"{name.lower()} {count:,}" for name, count in filtered.items())
            + "."
            if filtered
            else ""
        )
        st.info(f"No fresh movers passed the filters in this scan.{reason}", icon=":material/info:")
        return
    research_notice(scan_id, summary, rows, settings)

    key = f"movers_{scan_id}"

    def pick_mover() -> None:
        # Clicking any cell picks its row. Clicking the same cell again clears Streamlit's
        # selection, so the last picked row is remembered rather than jumping back to #1.
        # A callback acts only on a click, so a pick from the watchlist table also sticks.
        cells = st.session_state[key].selection.cells
        if cells and cells[0][0] < len(rows):
            st.session_state[f"picked_{scan_id}"] = cells[0][0]

    picked = min(st.session_state.get(f"picked_{scan_id}", 0), len(rows) - 1)
    previous = scan_candidates(previous_id) if previous_id else None
    job = runner.current()
    running = runner.busy() and job is not None and job.scan_id == scan_id

    table, detail = st.columns([5, 3], gap="large")
    with table:
        st.html(f"<div class='ms-label'>Movers <span>{len(rows)}</span></div>")
        styled = movers_table(rows, previous, picked)
        st.dataframe(
            styled,
            hide_index=True,
            width="stretch",
            on_select=pick_mover,
            # On a phone the research verdict shows in the write-up card underneath.
            column_order=[
                name for name in styled.data.columns if name not in ("Time (ET)", "Research")
            ]
            if phone()
            else None,
            selection_mode="single-cell",
            key=key,
            column_config={
                "#": st.column_config.NumberColumn(width=36, help="Rank by size of gap"),
                "Symbol": st.column_config.TextColumn(width=72, help="★ on your watchlist"),
                "Change": st.column_config.TextColumn(
                    width=66,
                    help=(
                        "Rank change since this morning's previous scan with movers: "
                        "▲ moved up, ▼ moved down, New wasn't listed"
                    ),
                ),
                "Gap": st.column_config.Column(width=76),
                "Price": st.column_config.Column(width=60),
                "Time (ET)": st.column_config.TextColumn(width=70, help="When the price was set"),
                "Research": st.column_config.TextColumn(width="large"),
            },
        )
        ramp = " ".join(
            f"<span><i class='ms-key' style='background:{fill}'></i>{label}</span>"
            for (_, fill), label in zip(
                [band for band in GAP_BANDS if band[1]],
                ("down 20%+", "down 5–20%", "up 5–20%", "up 20%+"),
                strict=True,
            )
        )
        if any(item["quote"].get("watchlist") for item in rows):
            ramp += "<span>★ on your watchlist</span>"
        st.html(f"<div class='ms-ramp'>Gap: {ramp}</div>")
        st.caption(f"Showing {rows[picked]['quote']['symbol']}. Click any row to switch.")
    with detail:
        write_up(rows[picked], not_researched_reason(summary.get("research"), running))


WEB_SEARCH_WORDS = {
    "searched": "web search ran",
    "not set up": "no web search (no Firecrawl key)",
    "skipped: credit cap reached": "web search skipped: this scan's credit cap was used up",
    "off": "web search off (Firecrawl credits per scan is 0)",
    "skipped: too long after the scan": "web search skipped: too long after the scan",
}


SOURCE_CLASSES = {
    SourceKind.FILING: "ms-src-primary",
    SourceKind.COMPANY: "ms-src-company",
    SourceKind.NEWS: "ms-src-news",
    SourceKind.COMMENTARY: "ms-src-commentary",
    SourceKind.OTHER: "ms-src-other",
}


def source_line(item: dict) -> str:
    """Publisher, source kind and wording flags for one news item, as a small line."""
    tag = label(item)
    bits = []
    if tag.publisher:
        bits.append(f"<span class='ms-pub'>{html.escape(tag.publisher)}</span>")
    bits.append(f"<span class='ms-src {SOURCE_CLASSES[tag.kind]}'>{tag.kind.value}</span>")
    if tag.unconfirmed:
        bits.append("<span class='ms-src ms-src-warn'>Unconfirmed wording</span>")
    if tag.move_story:
        bits.append("<span class='ms-src ms-src-warn'>Price-move headline</span>")
    return f"<div class='ms-srcline'>{''.join(bits)}</div>"


def write_up(item: dict, missing_reason: str = "") -> None:
    """One mover's write-up: outcome, explanation, doubt about the link, and sources."""
    quote, analysis, evidence = item["quote"], item["analysis"], item["evidence"] or {}
    gap = shown(quote.get("gap_pct"), "{:+.1f}%")
    parts = [
        "<div class='ms-panel ms-writeup'>",
        f"<h3><span class='ms-sym'>{html.escape(quote['symbol'])}</span> "
        f"<span class='ms-num'>{gap}</span></h3>",
        f"<div class='ms-name'>{html.escape(quote['name'])} · "
        f"{shown(quote.get('premarket_price'), '{:.2f}')} at "
        f"{clock_et(quote.get('premarket_time'))} ET</div>",
    ]
    if analysis is None:
        parts.append(f"<p class='ms-unc'>{html.escape(missing_reason)}</p>")
    else:
        outcome = analysis["outcome"]
        parts.append(
            f"<span class='ms-badge {OUTCOME_CLASSES.get(outcome, 'ms-nocatalyst')}'>"
            f"{html.escape(outcome)}</span>"
        )
        if analysis.get("category") not in (None, "none"):
            parts.append(
                f"<span class='ms-badge ms-category'>"
                f"{html.escape(analysis['category'].replace('_', ' '))}</span>"
            )
        if analysis.get("summary"):
            parts.append(f"<p>{html.escape(analysis['summary'])}</p>")
        if analysis.get("uncertainty"):
            parts.append(f"<p class='ms-unc'>{html.escape(analysis['uncertainty'])}</p>")
        if analysis.get("problem"):
            parts.append(f"<p class='ms-unc'>{html.escape(analysis['problem'])}</p>")

        def link(title: str, url: str) -> str:
            if not url.startswith("https://"):
                return html.escape(title)
            return (
                f"<a href='{html.escape(url, quote=True)}' target='_blank' "
                f"rel='noopener noreferrer'>{html.escape(title)}</a>"
            )

        citations = analysis.get("citations") or []
        by_id = {e.get("id"): e for e in evidence.get("items") or []}
        if citations:
            parts.append("<div class='ms-sub'>Sources</div><ol>")
            cited_items = [by_id.get(c["id"], c) for c in citations]
            for citation, source in zip(citations, cited_items, strict=True):
                parts.append(
                    f"<li><span class='ms-eid'>{html.escape(citation['id'])}</span>"
                    f"{link(citation['title'], citation['url'])}{source_line(source)}</li>"
                )
            parts.append("</ol>")
            note = support_note([label(source) for source in cited_items])
            if note:
                parts.append(f"<p class='ms-srcnote'>{html.escape(note)}</p>")
        cited = {citation["id"] for citation in citations}
        others = [e for e in evidence.get("items") or [] if e.get("id") not in cited][:5]
        if others:
            parts.append("<div class='ms-sub'>Also looked at</div><ol>")
            for other in others:
                parts.append(
                    f"<li><span class='ms-eid'>{html.escape(other.get('id', ''))}</span>"
                    f"{link(other.get('title', ''), other.get('url', ''))}"
                    f"{source_line(other)}</li>"
                )
            parts.append("</ol>")
        notes = [plural(len(evidence.get("items") or []), "news item")]
        if evidence.get("web_search"):
            status = evidence["web_search"]
            web = WEB_SEARCH_WORDS.get(status, f"web search {status}")
            if evidence.get("web_credits"):
                web += f" ({plural(evidence['web_credits'], 'credit')})"
            notes.append(web)
        if evidence.get("retrieved_at") and EvidenceSet.model_validate(evidence).late:
            notes.append("news fetched over an hour after the scan")
        if analysis.get("model"):
            notes.append(f"{analysis['model']}, {analysis.get('seconds') or 0:.1f}s")
        parts.append(f"<div class='ms-foot'>{html.escape(' · '.join(notes))}</div>")
    parts.append("</div>")
    st.html("".join(parts))
    st.caption(
        "A documented event is sourced; that it caused the move is an interpretation. "
        "Check the sources before relying on it."
    )


def place() -> str:
    """Where the app keeps its data: this computer, or the server it is hosted on."""
    return "this server" if hosted() else "this computer"


def credential_input(account: str) -> None:
    from_environment = environment_key(account) is not None
    try:
        stored = bool(saved_key(account))
    except CredentialError:
        stored = False
    in_session = account in st.session_state.get("session_keys", {})
    status = (
        "A key is set for this session, replacing the server's key."
        if from_environment and in_session
        else f"A key is set in the server's settings ({ENVIRONMENT_NAMES[account]})."
        if from_environment
        else "A key is saved on this computer."
        if stored
        else "A key is set for this session only."
        if in_session
        else "No key yet."
    )
    st.caption(status)
    supplied = st.text_input(
        f"{account} key",
        type="password",
        key=f"key_{account}",
        placeholder="Paste a new key to replace it" if stored or in_session else "Paste your key",
    )
    remember = secure_storage() and st.checkbox(
        "Remember securely on this computer", key=f"remember_{account}"
    )
    label = "Save on this computer" if remember else "Use for this session"
    if st.button(label, key=f"save_{account}"):
        if not supplied.strip():
            st.error("Enter an API key first.")
            return
        st.session_state.setdefault("session_keys", {})[account] = supplied.strip()
        if remember:
            try:
                remember_key(account, supplied)
            except (CredentialError, ValueError):
                st.warning("Secure storage is unavailable. The key is available for this session.")
                return
        st.success("Key saved securely." if remember else "Key available for this session.")
    if not secure_storage() and not from_environment:
        st.caption(
            f"To keep a key on the server, set {ENVIRONMENT_NAMES[account]} in the "
            "container's settings and restart it."
        )
    if stored and not from_environment:
        if st.button("Forget saved key", key=f"forget_{account}"):
            try:
                forget_key(account)
                st.session_state.get("session_keys", {}).pop(account, None)
                st.success("Saved key removed from this computer.")
            except CredentialError:
                st.error("The saved key could not be removed. Try again.")


@st.cache_data(ttl=60, show_spinner="Loading models…")
def cached_models(
    provider: str, address: str, key_fingerprint: str, _key: str | None
) -> list[tuple[str, str]]:
    """Model list per provider, address and key; the key itself is never a cache key."""
    return available_models(Provider(provider), Settings(ollama_url=address), _key)


OLLAMA_ADDRESS_HINT = (
    "Use an Ollama address on this computer or your home network, such as "
    "`http://127.0.0.1:11434` or `http://192.168.1.20:11434`"
)


def model_picker(provider: Provider, current: str, address: str, key: str | None) -> str:
    """A dropdown of the provider's models, or a text box when they cannot be listed."""
    fingerprint = hashlib.sha256(key.encode()).hexdigest()[:16] if key else ""
    problem = None
    try:
        options = cached_models(provider.value, address, fingerprint, key)
    except ValidationError:
        options, problem = None, OLLAMA_ADDRESS_HINT
    except ModelListError as exc:
        options, problem = None, str(exc)
        if hosted() and urlsplit(address).hostname in {"localhost", "127.0.0.1", "::1"}:
            problem = (
                "On a server, 127.0.0.1 is the server itself. Enter the address of the PC "
                "that runs Ollama, such as `http://192.168.1.20:11434`, then save."
            )
    if options == [] and provider == Provider.OLLAMA:
        problem = (
            "Ollama is running but has no models yet. Install one in a terminal, for "
            "example `ollama pull qwen3.5:9b`, then refresh."
        )
    picker, refresh = st.columns([5, 1], vertical_alignment="bottom")
    if (provider == Provider.OLLAMA or key) and refresh.button(
        "Refresh",
        icon=":material/refresh:",
        key="refresh_models",
        width="stretch",
        help="Reload the list of models",
    ):
        cached_models.clear()
        st.rerun()
    if options:
        ids = [model_id for model_id, _ in options]
        names = dict(options)
        chosen = current if current in ids else ids[0]
        if current and current not in ids:
            st.caption(f"The saved model, {current}, is not in this list. Pick one and save.")
        return picker.selectbox(
            "Model",
            ids,
            index=ids.index(chosen),
            format_func=lambda i: i if names[i] == i else f"{names[i]} ({i})",
            key=f"model_{provider.value}",
        )
    st.info(problem or "No models were found.", icon=":material/info:")
    return picker.text_input("Model name", value=current, key=f"model_text_{provider.value}")


def connections(settings: Settings) -> None:
    page_intro(
        "Connections",
        f"Choose the model that writes up catalysts, and store API keys on {place()}.",
        (
            "Write-ups run on Ollama, on a PC on your home network. "
            if hosted()
            else "Write-ups run on Ollama, on this computer or another on your home network. "
        )
        + "Firecrawl searches the web when Yahoo "
        "Finance has no news. Claude and OpenAI keys can be stored now for when they are "
        "supported.",
    )
    st.subheader("AI model", anchor=False)
    provider = Provider(
        st.selectbox(
            "AI provider",
            [item.value for item in Provider],
            index=list(Provider).index(settings.provider),
            format_func=lambda name: name if name == Provider.OLLAMA else f"{name} (coming soon)",
        )
    )
    current = settings.model if provider == settings.provider else DEFAULT_MODELS[provider]
    address = settings.ollama_url
    key = None
    if provider == Provider.OLLAMA:
        address = st.text_input("Ollama address", value=address)
        st.caption(
            "The address of the PC on your home network that runs Ollama, such as "
            "`http://192.168.1.20:11434`. Ollama there must accept network connections "
            "(see docs/synology.md). Models are installed with Ollama itself."
            if hosted()
            else "The address of the computer running Ollama: `http://127.0.0.1:11434` for this "
            "one, or another computer's address on your home network. Models are installed "
            "with Ollama itself."
        )
    else:
        credential_input(provider.value)
        key = st.session_state.get("session_keys", {}).get(provider.value)
        if not key:
            try:
                key = saved_key(provider.value)
            except CredentialError:
                key = None
    if provider != Provider.OLLAMA:
        st.caption("API usage is billed separately from ordinary Claude or ChatGPT subscriptions.")
        st.info(
            f"Write-ups can't use {provider.value} yet. You can store your key now; choosing "
            "its models and saving it as the write-up model arrive with support.",
            icon=":material/construction:",
        )
        news_search()
        return
    model = model_picker(provider, current, address, key)
    if message := st.session_state.pop("connections_flash", None):
        st.success(message, icon=":material/check:")
    if st.button("Save connection", type="primary"):
        try:
            updated = Settings(
                **{
                    **settings.model_dump(),
                    "provider": provider,
                    "model": model,
                    "ollama_url": address,
                }
            )
            save_settings(updated)
            st.session_state.settings = updated
            # Rerun so notes drawn from the old settings, above the button, are redrawn.
            st.session_state.connections_flash = "Connection settings saved."
            st.rerun()
        except (ValidationError, ValueError):
            st.error(f"Check the model name and Ollama address. {OLLAMA_ADDRESS_HINT}.")
        except OSError:
            st.error("Settings could not be saved. Check permissions for your app data folder.")
    news_search()


def news_search() -> None:
    st.divider()
    st.subheader("News search", anchor=False)
    cap = st.session_state.settings.web_search_max_credits
    st.caption(
        "Firecrawl searches the web when Yahoo Finance has no news for a mover. Use your "
        "own free Firecrawl account. "
        + (
            f"Scans use up to {plural(cap, 'credit')} each (Scan settings)."
            if cap
            else "Web search is off: Firecrawl credits per scan is 0 in Scan settings."
        )
    )
    credential_input("Firecrawl")
    st.caption("Saving a key makes no requests and does not check that the key works.")


@st.dialog("Delete history?")
def confirm_delete(kind: str, ids: list[int], counts: dict[str, int]) -> None:
    if kind == "all":
        st.write(
            f"This permanently deletes {plural(counts['scans'], 'scan')} (with their write-ups "
            f"and scan files) and {plural(counts['checks'], 'data check')}. Settings and saved "
            "keys are kept."
        )
    else:
        label = "scan" if kind == "scans" else "data check"
        st.write(f"This permanently deletes {plural(len(ids), 'selected ' + label)}.")
    st.write("**This can't be undone.**")
    delete, cancel = st.columns(2)
    if delete.button("Delete", type="primary", width="stretch"):
        try:
            if kind == "all":
                delete_all_history()
                message = "All history deleted."
            elif kind == "scans":
                message = f"Deleted {plural(delete_scans(ids), 'scan')}."
            else:
                message = f"Deleted {plural(delete_data_checks(ids), 'data check')}."
        except (OSError, sqlite3.Error):
            st.error("History could not be deleted. Close other copies of the app and try again.")
            return
        # New table keys redraw both tables with nothing selected. Clearing the old keys
        # is not enough: the browser keeps showing the previous checkboxes.
        st.session_state.history_version = st.session_state.get("history_version", 0) + 1
        st.session_state.history_flash = message
        st.rerun()
    if cancel.button("Cancel", width="stretch"):
        st.rerun()


def history() -> None:
    page_intro(
        "History",
        f"Scans saved on {place()}. Select one to open it, or select any to delete them.",
    )
    if message := st.session_state.pop("history_flash", None):
        st.success(message, icon=":material/check:")
    try:
        scans = recent_scans()
        checks = recent_data_checks()
    except (OSError, sqlite3.Error, ValueError):
        st.error("History could not be read. Your saved files have not been changed.")
        return
    counts = {"scans": len(scans), "checks": len(checks)}

    st.subheader(f"Market scans ({len(scans)})", anchor=False)
    if scans:
        table = pd.DataFrame(
            [
                {
                    "Scanned (ET)": eastern(scan["started_at"]),
                    "Stocks scanned": scan["universe_size"],
                    "Fresh prices": scan["fresh"],
                    "Movers": scan["candidates"],
                    "Researched": (
                        f"{scan['researched']} of {scan['candidates']}"
                        if scan["candidates"]
                        else "—"
                    ),
                }
                for scan in scans
            ]
        )
        incomplete = [scan["researched"] < scan["candidates"] for scan in scans]
        event = st.dataframe(
            table.style.apply(
                lambda column: [
                    f"color: {AMBER}; font-weight: 600" if flag else "" for flag in incomplete
                ],
                subset=["Researched"],
            ).hide(axis="index"),
            hide_index=True,
            width="stretch",
            on_select="rerun",
            selection_mode="multi-row",
            key=f"scan_table_{st.session_state.get('history_version', 0)}",
            column_order=["Scanned (ET)", "Movers", "Researched"] if phone() else None,
            column_config={
                "Stocks scanned": st.column_config.NumberColumn(format="localized"),
                "Fresh prices": st.column_config.NumberColumn(format="localized"),
            },
        )
        chosen = [scans[i]["id"] for i in event.selection.rows]
        open_scan, delete, _ = st.columns([1, 1, 3])
        if open_scan.button(
            "Open on Scan page",
            disabled=len(chosen) != 1,
            icon=":material/open_in_new:",
            key="open_scan",
            help="Select one scan to open it.",
        ):
            st.session_state.current_scan_id = chosen[0]
            st.switch_page("views/scan.py")
        if delete.button(
            f"Delete {len(chosen)} selected" if chosen else "Delete selected",
            disabled=not chosen,
            icon=":material/delete:",
            key="delete_scans",
        ):
            confirm_delete("scans", chosen, counts)
    else:
        st.caption("Scans from the Scan page or launch.py --scan appear here.")

    if checks:  # from the Data check page, which was removed; kept until deleted
        with st.expander(f"Older data checks ({len(checks)})", icon=":material/inventory_2:"):
            st.caption(
                "Saved by the former Data check page. Nothing adds to this list any more; "
                "delete these when you no longer need them."
            )
            event = st.dataframe(
                [
                    {
                        "Checked (ET)": eastern(check.get("checked_at")),
                        "Symbol": check.get("symbol"),
                        "Status": check.get("status"),
                        "Gap %": shown(check.get("gap_pct"), "{:+.2f}"),
                        "Premarket price": shown(check.get("premarket_price"), "{:.2f}"),
                        "Previous close": shown(check.get("previous_close"), "{:.2f}"),
                        "Bar time (ET)": eastern(check.get("price_at")),
                    }
                    for check in checks
                ],
                hide_index=True,
                width="stretch",
                on_select="rerun",
                selection_mode="multi-row",
                key=f"check_table_{st.session_state.get('history_version', 0)}",
            )
            chosen = [checks[i]["id"] for i in event.selection.rows]
            if st.button(
                f"Delete {len(chosen)} selected" if chosen else "Delete selected",
                disabled=not chosen,
                icon=":material/delete:",
                key="delete_checks",
            ):
                confirm_delete("checks", chosen, counts)

    st.divider()
    st.subheader("Delete all history", anchor=False)
    st.caption(
        "Removes every saved scan, write-up and data check, including scan files. "
        "Settings and saved keys are kept."
    )
    if st.button(
        "Delete all history",
        disabled=not (scans or checks),
        icon=":material/delete_forever:",
        key="delete_all",
    ):
        confirm_delete("all", [], counts)


def settings() -> Settings:
    """The settings loaded for this browser session by render()."""
    return st.session_state.settings


PAGES = (
    ("views/scan.py", "Scan", ":material/radar:"),
    ("views/connections.py", "Connections", ":material/key:"),
    ("views/history.py", "History", ":material/history:"),
)


def render() -> None:
    st.set_page_config(page_title="Market Screener", page_icon=":material/finance:", layout="wide")
    if "settings" not in st.session_state:
        try:
            st.session_state.settings = load_settings()
        except (ValueError, OSError):
            st.error(
                "Saved settings could not be loaded. "
                "Repair settings.json in your app data folder and restart."
            )
            st.stop()
    st.html(CSS)
    # Streamlit's own page menu: each page gets an icon, a highlighted current item and
    # its own address. The section label doubles as the app name above the menu.
    navigation = st.navigation(
        {
            "Market Screener": [
                st.Page(path, title=title, icon=icon, default=index == 0)
                for index, (path, title, icon) in enumerate(PAGES)
            ]
        },
        position="sidebar",
    )
    current = st.session_state.settings
    with st.sidebar:
        job_status(compact=True)
        st.caption("Write-up model")
        st.html(
            f"<div class='ms-model'>{html.escape(current.provider.value)}"
            f"<code>{html.escape(current.model)}</code></div>"
        )
        st.caption(
            "Runs on your server. Open it from any device on your home network."
            if hosted()
            else "Runs on this computer. Use the launcher window to quit the app."
        )
    navigation.run()
