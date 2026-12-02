from __future__ import annotations

import json
import sqlite3
from datetime import datetime

import streamlit as st
from pydantic import ValidationError

from market_screener.credentials import CredentialError, forget_key, remember_key, saved_key
from market_screener.diagnostics import (
    NEW_YORK,
    check_market_data,
    local_models,
    parse_symbols,
)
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
    initial_model = settings.model if provider == settings.provider else DEFAULT_MODELS[provider]
    model = st.text_input("Model", value=initial_model, key=f"model_{provider.value}")
    address = settings.ollama_url
    if provider == Provider.OLLAMA:
        address = st.text_input("Ollama address", value=address)
        st.caption("Ollama runs on this computer. A local model must be installed separately.")
    else:
        credential_input(provider.value)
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
    if provider == Provider.OLLAMA and st.button("Check installed models"):
        try:
            checked_settings = Settings(ollama_url=address)
        except ValidationError:
            checked_settings = None
            st.error("Use a local Ollama address, such as http://127.0.0.1:11434")
        if checked_settings is not None:
            try:
                names = local_models(checked_settings)
                if model in names:
                    st.success(f"{model} is installed.")
                elif names:
                    st.warning("The selected model was not found. Installed models:")
                    st.write(names)
                else:
                    st.info("Ollama is running, but no models are installed yet.")
            except Exception:
                st.error("Could not reach Ollama. Start Ollama and check its local address.")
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
        "Check timestamped premarket prices for up to 10 tickers.",
        "Full-market scans and AI write-ups run from the command line for now "
        "(launch.py --scan --analyze) and are not in this app yet.",
    )
    with st.expander("Screening defaults"):
        st.write(
            f"Minimum gap: {settings.minimum_gap:g}% · "
            f"Maximum candidates: {settings.maximum_candidates} · "
            f"Minimum price: ${settings.minimum_price:g} · "
            f"Minimum average volume: {settings.minimum_average_volume:,} shares"
        )
        st.write(
            f"Price freshness: {settings.freshness_minutes} minutes · "
            f"News lookback: {settings.news_lookback_hours} hours"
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
                    "Stocks scanned": scan["universe_size"],
                    "Fresh prices": scan["fresh"],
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
        st.caption("Scans run with launch.py --scan appear here.")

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
    settings = st.session_state.settings
    with st.sidebar:
        st.title("Market Screener")
        page = st.radio(
            "Workspace", ["Data check", "Connections", "History"], label_visibility="collapsed"
        )
        st.divider()
        st.caption("Write-ups")
        st.write(f"{settings.provider.value} · {settings.model}")
        st.caption("Runs on this computer. Use the launcher window to quit the app.")
    if page == "Connections":
        connections(settings)
    elif page == "History":
        history()
    else:
        workbench(settings)
