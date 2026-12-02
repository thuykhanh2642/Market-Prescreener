from __future__ import annotations

import hashlib
import html
import json
import sqlite3
from datetime import datetime
from datetime import time as clock

import pandas as pd
import streamlit as st
from pydantic import ValidationError

from market_screener import pipeline
from market_screener.credentials import CredentialError, forget_key, remember_key, saved_key
from market_screener.diagnostics import (
    NEW_YORK,
    check_market_data,
    parse_symbols,
)
from market_screener.models import ModelListError, available_models
from market_screener.settings import (
    DEFAULT_MODELS,
    Provider,
    Settings,
    load_settings,
    save_settings,
)
from market_screener.storage import (
    delete_all_history,
    delete_data_checks,
    delete_scans,
    recent_data_checks,
    recent_scans,
    save_data_checks,
    scan_candidates,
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
    gap_fill,
)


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

    title, controls = st.columns([5, 5], vertical_alignment="top")
    with title:
        st.header("Premarket scan", anchor=False)
        st.caption("Scan every US-listed stock, then research the biggest movers.")
    with controls:
        # One row for the picker and Run scan, so both 40px controls share their edges.
        # This empty element adds Streamlit's block gap above the row, which lines the
        # controls up with the page title; it needs no CSS of its own.
        st.html("<div></div>")
        picker, action = st.columns([3, 2], vertical_alignment="center")
        chosen = None
        if scans:
            ids = [scan["id"] for scan in scans]
            current = st.session_state.get("current_scan_id")
            labels = {
                scan["id"]: f"{eastern(scan['started_at'])} ET · "
                f"{plural(scan['candidates'], 'candidate')}"
                for scan in scans
            }
            chosen = picker.selectbox(
                "Showing scan",
                ids,
                index=ids.index(current) if current in ids else 0,
                format_func=labels.get,
                label_visibility="collapsed",
            )
        run = action.button(
            "Run scan",
            type="primary",
            icon=":material/play_arrow:",
            key="run_scan",
            width="stretch",
        )
        toggle, adjust = st.columns([3, 2], vertical_alignment="center")
        research = toggle.toggle("Write up movers", value=True, key="scan_research")
        with adjust.popover("Screening settings", icon=":material/tune:", width="stretch"):
            screening_settings(settings)
    if run:
        run_scan_now(settings, research)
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
        return
    show_scan(chosen, settings, previous_with_movers(scans, chosen))


SCREEN_FILTERS = (
    "minimum_gap",
    "maximum_candidates",
    "minimum_price",
    "minimum_average_volume",
    "freshness_minutes",
)


def screening_settings(settings: Settings) -> None:
    """Edit the scan filters; they apply to the next scan and are saved on this computer."""
    with st.form("screening"):
        values = {
            "minimum_gap": st.number_input(
                "Minimum gap, up or down (%)",
                0.0,
                1000.0,
                float(settings.minimum_gap),
                0.5,
            ),
            "maximum_candidates": st.number_input(
                "Movers to keep (top by gap)", 1, 100, settings.maximum_candidates
            ),
            "minimum_price": st.number_input(
                "Minimum premarket price (USD)",
                0.0,
                10000.0,
                float(settings.minimum_price),
                0.5,
            ),
            "minimum_average_volume": st.number_input(
                "Minimum average daily volume (shares)",
                0,
                1_000_000_000,
                settings.minimum_average_volume,
                10_000,
            ),
            "freshness_minutes": st.number_input(
                "Fresh means a price at most this old (minutes)",
                1,
                60,
                settings.freshness_minutes,
            ),
            "news_lookback_hours": st.number_input(
                "News lookback (hours)", 1, 168, settings.news_lookback_hours
            ),
            "web_search_max_credits": st.number_input(
                "Firecrawl credits per scan, at most", 0, 1000, settings.web_search_max_credits
            ),
        }
        st.caption("Changes apply to the next scan. Saved scans keep the filters they used.")
        save, reset = st.columns(2)
        saved = save.form_submit_button("Save", type="primary", width="stretch")
        restored = reset.form_submit_button("Reset to defaults", width="stretch")
    if not (saved or restored):
        return
    defaults = Settings().model_dump(include=set(values))
    try:
        updated = Settings(**{**settings.model_dump(), **(defaults if restored else values)})
        save_settings(updated)
    except (ValidationError, ValueError):
        st.error("Check the values: each must be within the range shown.")
        return
    except OSError:
        st.error("Settings could not be saved. Check permissions for your app data folder.")
        return
    st.session_state.settings = updated
    st.session_state.scan_flash = (
        "Screening settings reset to defaults." if restored else "Screening settings saved."
    ) + " They apply to the next scan."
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


def coverage_verdict(fresh: int, stale: int, started_at: str) -> str:
    """One line on how far to trust this scan, judged at the time it ran.

    Coverage is the share of stocks with a premarket price today whose price is fresh;
    most listed stocks never trade before the open, so they do not count against it.
    Thresholds: first live scan (05:23 ET, Dec 2 2026) was 17.5%. Retune with more scans.
    """
    if not premarket_open(datetime.fromisoformat(started_at)):
        return f"Low coverage: scanned outside premarket hours, {fresh:,} fresh prices"
    priced = fresh + stale
    if not priced:
        return "No coverage: no stock had a premarket price yet"
    share = fresh / priced
    figures = f"{fresh:,} of {priced:,} premarket prices are fresh ({share:.0%})"
    if share >= 0.4:
        return f"Good coverage: {figures}"
    if share >= 0.15:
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
    """The Conditions panel: when the scan was issued and how trustworthy its prices are."""
    session = (
        "Premarket is open now"
        if premarket_open()
        else "<span class='ms-warn'>Premarket is closed now (opens 04:00 ET weekdays): "
        "a new scan finds no fresh prices</span>"
    )
    filters = filters_line(
        (summary or {}).get("filters") or settings.model_dump(include=set(SCREEN_FILTERS))
    )
    if summary is not None and not summary.get("filters"):
        filters += " (current settings; this scan did not record its own)"
    if summary is None:
        st.html(
            f"<div class='ms-panel'><div class='ms-head'><strong>Conditions</strong>"
            f"<span>No scan yet</span><span>{session}</span></div>"
            f"<div class='ms-filters'>{html.escape(filters)}</div></div>"
        )
        return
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
    low = verdict.startswith("Low")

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
        f"<div class='ms-head'><strong>Conditions</strong>"
        f"<span>Issued {eastern(summary['started_at'])} ET</span>"
        f"<span class='ms-num'>{total:,} stocks in {summary.get('seconds', 0):.1f}s</span>"
        f"<span>{session}</span>{failed_note}</div>"
        f"<div class='ms-band' role='img' aria-label='{fresh:,} fresh, {stale:,} stale, "
        f"{missing:,} with no premarket price, {other:,} other'>"
        f"{segment('ms-fresh', fresh)}{segment('ms-stale', stale)}"
        f"{segment('ms-other', other)}</div>"
        f"<div class='ms-legend'>"
        f"<span><i class='ms-key ms-fresh'></i>Fresh <b>{fresh:,}</b></span>"
        f"<span><i class='ms-key ms-stale'></i>Stale <b>{stale:,}</b></span>"
        f"<span><i class='ms-key ms-none'></i>No premarket price <b>{missing:,}</b></span>"
        f"<span><i class='ms-key ms-other'></i>Not checked or not a stock <b>{other:,}</b></span>"
        f"</div><div class='ms-filters'>{html.escape(filters)}</div></div>"
    )


def run_scan_now(settings: Settings, research: bool) -> None:
    """Run a scan with live progress, then redraw the page showing its results."""
    with st.status("Scanning the market…", expanded=True) as status:
        bar = st.progress(0.0, text="Loading the stock list…")

        def scanned(done: int, total: int) -> None:
            bar.progress(done / total, text=f"Fetched {done} of {total} quote batches")

        try:
            result, scan_id, _ = pipeline.scan_and_save(settings, on_progress=scanned)
        except Exception:
            status.update(label="Scan failed", state="error")
            st.error("The scan could not run. Check your internet connection and try again.")
            return
        st.session_state.current_scan_id = scan_id
        fresh = result.status_counts.get("Fresh", 0)
        st.write(
            f"Scanned {result.universe_size:,} stocks in {result.seconds:.1f}s: "
            f"{fresh:,} fresh prices, {plural(len(result.candidates), 'candidate')}."
        )
        if research and result.candidates:
            provider, problem = pipeline.check_model(settings)
            if provider is None:
                st.session_state.scan_flash = (
                    f"Write-ups skipped: {problem} Set the model in Connections."
                )
            else:
                keys = st.session_state.get("session_keys", {})
                search = pipeline.web_searcher(settings, keys.get("Firecrawl"))
                total = len(result.candidates)
                status.update(label=f"Researching {plural(total, 'candidate')}…")
                done: list[str] = []

                def researched(row, evidence, analysis) -> None:
                    done.append(row.symbol)
                    bar.progress(len(done) / total, text=f"Researched {len(done)} of {total}")
                    st.write(f"{row.symbol} {row.gap_pct:+.2f}%: {analysis.outcome.value}")

                bar.progress(0.0, text=f"Researched 0 of {total}")
                pipeline.research_candidates(
                    scan_id, result, settings, provider, on_result=researched, search=search
                )
                if search:
                    st.session_state.scan_flash = (
                        f"Web search used {plural(search.credits_used, 'Firecrawl credit')}."
                    )
        status.update(label="Scan complete", state="complete")
    st.rerun()


def research_label(analysis: dict | None) -> str:
    if analysis is None:
        return "Not researched"
    label = SHORT_OUTCOMES.get(analysis["outcome"], analysis["outcome"])
    category = analysis.get("category")
    if category and category != "none":
        label += f" · {TABLE_CATEGORIES.get(category, category.replace('_', ' '))}"
    return label


def rank_changes(rows: list[dict], previous: list[dict] | None) -> list[str]:
    """How each mover's rank moved since the previous scan that day, in words."""
    if previous is None:
        return [""] * len(rows)
    before = {item["quote"]["symbol"]: item["rank"] for item in previous}
    changes = []
    for item in rows:
        old = before.get(item["quote"]["symbol"])
        if old is None:
            changes.append("New")
        elif old > item["rank"]:
            changes.append(f"Up {old - item['rank']}")
        elif old < item["rank"]:
            changes.append(f"Down {item['rank'] - old}")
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
                "Symbol": item["quote"]["symbol"],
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
        .format({"Gap": "{:+.1f}%", "Price": "{:.2f}"}, na_rep="—")
        .hide(axis="index")
    )
    if previous is not None:
        styled = styled.map(
            lambda value: f"color: {AMBER}; font-weight: 600" if value else "",
            subset=["Change"],
        )
    return styled


def show_scan(scan_id: int, settings: Settings, previous_id: int | None = None) -> None:
    summary = scan_summary(scan_id)
    if summary is None:
        conditions(None, settings)
        st.warning("This scan was deleted.")
        return
    rows = scan_candidates(scan_id)
    conditions(summary, settings)
    if not rows:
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

    key = f"movers_{scan_id}"
    # Clicking any cell picks its row. Clicking the same cell again clears Streamlit's
    # selection, so the last picked row is remembered rather than jumping back to #1.
    state = st.session_state.get(key)
    cells = state.selection.cells if state is not None else []
    if cells and cells[0][0] < len(rows):
        st.session_state[f"picked_{scan_id}"] = cells[0][0]
    picked = st.session_state.get(f"picked_{scan_id}", 0)
    previous = scan_candidates(previous_id) if previous_id else None

    table, detail = st.columns([5, 3], gap="large")
    with table:
        st.html(f"<div class='ms-label'>Movers <span>{len(rows)}</span></div>")
        ramp = " ".join(
            f"<span><i class='ms-key' style='background:{fill}'></i>{label}</span>"
            for (_, fill), label in zip(
                [band for band in GAP_BANDS if band[1]],
                ("down 20%+", "down 5–20%", "up 5–20%", "up 20%+"),
                strict=True,
            )
        )
        st.html(f"<div class='ms-ramp'>{ramp}</div>")
        st.dataframe(
            movers_table(rows, previous, picked),
            hide_index=True,
            width="stretch",
            on_select="rerun",
            selection_mode="single-cell",
            key=key,
            column_config={
                "#": st.column_config.NumberColumn(width=36),
                "Symbol": st.column_config.TextColumn(width=64),
                "Change": st.column_config.TextColumn(width=66),
                "Gap": st.column_config.Column(width=76),
                "Price": st.column_config.Column(width=60),
                "Time (ET)": st.column_config.TextColumn(width=70),
                "Research": st.column_config.TextColumn(width="large"),
            },
        )
        st.caption(f"Showing {rows[picked]['quote']['symbol']}. Click any row to switch.")
    with detail:
        write_up(rows[picked])


def write_up(item: dict) -> None:
    """One mover's write-up: outcome, explanation, doubt about the link, and sources."""
    quote, analysis, evidence = item["quote"], item["analysis"], item["evidence"] or {}
    gap = shown(quote.get("gap_pct"), "{:+.1f}%")
    parts = [
        "<div class='ms-panel ms-writeup'>",
        f"<h4><span class='ms-sym'>{html.escape(quote['symbol'])}</span> "
        f"<span class='ms-num'>{gap}</span></h4>",
        f"<div class='ms-name'>{html.escape(quote['name'])} · "
        f"{shown(quote.get('premarket_price'), '{:.2f}')} at "
        f"{clock_et(quote.get('premarket_time'))} ET</div>",
    ]
    if analysis is None:
        parts.append("<p class='ms-unc'>Not researched. Run a scan with write-ups on.</p>")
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
        citations = analysis.get("citations") or []
        if citations:
            parts.append("<ol>")
            for citation in citations:
                url = citation["url"]
                link = (
                    f"<a href='{html.escape(url, quote=True)}' target='_blank' "
                    f"rel='noopener noreferrer'>{html.escape(citation['title'])}</a>"
                    if url.startswith("https://")
                    else html.escape(citation["title"])
                )
                parts.append(f"<li><span>{html.escape(citation['id'])}</span>{link}</li>")
            parts.append("</ol>")
        notes = [plural(len(evidence.get("items") or []), "news item")]
        if evidence.get("web_search"):
            web = f"web search {evidence['web_search']}"
            if evidence.get("web_credits"):
                web += f" ({plural(evidence['web_credits'], 'credit')})"
            notes.append(web)
        if analysis.get("model"):
            notes.append(f"{analysis['model']}, {analysis.get('seconds') or 0:.1f}s")
        parts.append(f"<div class='ms-foot'>{html.escape(' · '.join(notes))}</div>")
    parts.append("</div>")
    st.html("".join(parts))
    st.caption(
        "A documented event is sourced; that it caused the move is an interpretation. "
        "Check the sources before relying on it."
    )


def credential_input(account: str) -> None:
    supplied = st.text_input(f"{account} key", type="password", key=f"key_{account}")
    remember = st.checkbox("Remember securely on this computer", key=f"remember_{account}")
    if st.button("Save key", key=f"save_{account}"):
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
    try:
        stored = bool(saved_key(account))
    except CredentialError:
        stored = False
    if stored:
        st.caption("A saved key is available on this computer.")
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


def model_picker(provider: Provider, current: str, address: str, key: str | None) -> str:
    """A dropdown of the provider's models, or a text box when they cannot be listed."""
    fingerprint = hashlib.sha256(key.encode()).hexdigest()[:16] if key else ""
    problem = None
    try:
        options = cached_models(provider.value, address, fingerprint, key)
    except ValidationError:
        options, problem = None, "Use a local Ollama address, such as http://127.0.0.1:11434"
    except ModelListError as exc:
        options, problem = None, str(exc)
    if options == [] and provider == Provider.OLLAMA:
        problem = (
            "Ollama is running but has no models yet. Install one in a terminal, for "
            "example `ollama pull qwen3.5:9b`, then refresh."
        )
    picker, refresh = st.columns([5, 1], vertical_alignment="bottom")
    if refresh.button("Refresh", icon=":material/refresh:", key="refresh_models", width="stretch"):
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
        "Choose the model that writes up catalysts, and store API keys on this computer.",
        "Write-ups run with Ollama only for now. Claude, OpenAI and Firecrawl keys can be "
        "saved, but nothing uses them yet.",
    )
    st.subheader("AI model", anchor=False)
    provider = Provider(
        st.selectbox(
            "AI provider",
            [item.value for item in Provider],
            index=list(Provider).index(settings.provider),
        )
    )
    current = settings.model if provider == settings.provider else DEFAULT_MODELS[provider]
    address = settings.ollama_url
    key = None
    if provider == Provider.OLLAMA:
        address = st.text_input("Ollama address", value=address)
        st.caption("Ollama runs on this computer. Models are installed with Ollama itself.")
    else:
        credential_input(provider.value)
        key = st.session_state.get("session_keys", {}).get(provider.value)
        if not key:
            try:
                key = saved_key(provider.value)
            except CredentialError:
                key = None
    model = model_picker(provider, current, address, key)
    if provider != Provider.OLLAMA:
        st.caption("API usage is billed separately from ordinary Claude or ChatGPT subscriptions.")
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
            st.success("Connection settings saved.")
        except (ValidationError, ValueError):
            st.error("Check the model name and local Ollama address.")
        except OSError:
            st.error("Settings could not be saved. Check permissions for your app data folder.")
    st.divider()
    st.subheader("News search", anchor=False)
    st.caption(
        "Firecrawl will search the web when Yahoo Finance has no news for a stock. "
        "Use your own free Firecrawl account."
    )
    credential_input("Firecrawl")
    st.caption("Saving a key makes no requests and does not check that the key works.")


def workbench(settings: Settings) -> None:
    page_intro(
        "Market data check",
        "Check timestamped premarket prices for up to 10 tickers, using one-minute bars. "
        f"A bar counts as fresh when it is at most {settings.freshness_minutes} minutes old. "
        "To scan the whole market, use the Scan page.",
    )
    symbols = st.text_input("Symbols to check", value="AAPL, MSFT, NVDA")
    st.caption(
        "Up to 10 symbols for this diagnostic. Coverage applies only to the symbols entered."
    )
    if st.button("Check market data", type="primary"):
        try:
            tickers = parse_symbols(symbols)
        except ValueError as exc:
            st.error(str(exc))
            return
        outcomes = []
        progress = st.progress(0, text="Retrieving timestamped prices…")
        for index, ticker in enumerate(tickers):
            outcomes.append(check_market_data(ticker, settings.freshness_minutes))
            progress.progress(
                (index + 1) / len(tickers), text=f"Checked {index + 1} of {len(tickers)} symbols"
            )
        st.session_state.data_checks = [item.model_dump(mode="json") for item in outcomes]
        try:
            save_data_checks(outcomes)
        except (OSError, sqlite3.Error):
            st.warning("Results are available for this session, but could not be saved.")
    rows = st.session_state.get("data_checks", [])
    if rows:
        fresh = sum(row["status"] == "Fresh bar" for row in rows)
        st.subheader(f"{fresh} of {len(rows)} symbols have fresh premarket bars")
        st.dataframe(rows, hide_index=True, width="stretch")
        st.caption(
            "Prices are one-minute bar closes. The timestamp marks the bar; "
            "this is not a streaming trade feed. Regular-session prices are never substituted."
        )
        st.download_button(
            "Export data check",
            json.dumps(rows, indent=2),
            "market-data-check.json",
            "application/json",
        )
    else:
        st.subheader("No data checks yet", anchor=False)
        st.write("Run a check to see prices, timestamps, and missing or stale data.")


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
        "Market scans and data checks saved on this computer. Select rows to delete them; "
        "deleting is permanent.",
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
        event = st.dataframe(
            [
                {
                    "Started (ET)": eastern(scan["started_at"]),
                    "Stocks scanned": shown(scan["universe_size"], "{:,}"),
                    "Fresh prices": shown(scan["fresh"], "{:,}"),
                    "Candidates": scan["candidates"],
                    "Written up": scan["researched"],
                }
                for scan in scans
            ],
            hide_index=True,
            width="stretch",
            on_select="rerun",
            selection_mode="multi-row",
            key=f"scan_table_{st.session_state.get('history_version', 0)}",
        )
        chosen = [scans[i]["id"] for i in event.selection.rows]
        if st.button(
            f"Delete {len(chosen)} selected" if chosen else "Delete selected",
            disabled=not chosen,
            icon=":material/delete:",
            key="delete_scans",
        ):
            confirm_delete("scans", chosen, counts)
    else:
        st.caption("Scans from the Scan page or launch.py --scan appear here.")

    st.subheader(f"Data checks ({len(checks)})", anchor=False)
    if checks:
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
    else:
        st.caption("Checks from the Data check page appear here.")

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
    ("pages/scan.py", "Scan", ":material/radar:"),
    ("pages/data_check.py", "Data check", ":material/fact_check:"),
    ("pages/connections.py", "Connections", ":material/key:"),
    ("pages/history.py", "History", ":material/history:"),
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
        st.caption("Write-ups")
        st.html(
            f"<div class='ms-model'>{html.escape(current.provider.value)}"
            f"<code>{html.escape(current.model)}</code></div>"
        )
        st.caption("Runs on this computer. Use the launcher window to quit the app.")
    navigation.run()
