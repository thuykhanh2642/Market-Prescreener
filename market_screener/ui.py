from __future__ import annotations

import json
import sqlite3

import streamlit as st
from pydantic import ValidationError

from market_screener.credentials import CredentialError, forget_key, remember_key, saved_key
from market_screener.diagnostics import check_market_data, local_models, parse_symbols
from market_screener.settings import (
    DEFAULT_MODELS,
    Provider,
    Settings,
    load_settings,
    save_settings,
)
from market_screener.storage import recent_data_checks, save_data_checks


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
    st.header("Connections")
    st.write("Choose where analysis runs. Cloud providers use your own API account.")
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
    st.subheader("News retrieval")
    st.write(
        "Firecrawl will provide web search and article retrieval alongside Yahoo Finance news."
    )
    credential_input("Firecrawl")
    st.caption(
        "Saving a key makes no external requests. Generation and Firecrawl retrieval "
        "are not enabled in this packaging proof."
    )


def workbench(settings: Settings) -> None:
    st.header("Market data check")
    st.write("Verify premarket data availability before a broad scan.")
    st.info(
        "Packaging preview · This checks market data only. "
        "Catalyst analysis and broad-universe scanning are the next milestone."
    )
    with st.expander("Screening defaults"):
        st.write(
            f"Minimum gap: {settings.minimum_gap:g}% · "
            f"Maximum candidates: {settings.maximum_candidates}"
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
        st.subheader("No data checks yet")
        st.write("Run a check to see prices, timestamps, and missing or stale data.")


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
        st.write(f"Analysis provider: {settings.provider.value}")
        st.caption("Runs on this computer. Use the launcher window to quit the app.")
    if page == "Connections":
        connections(settings)
    elif page == "History":
        st.header("Data check history")
        try:
            rows = recent_data_checks()
            if rows:
                st.dataframe(rows, hide_index=True, width="stretch")
            else:
                st.write("Saved data checks will appear here.")
        except Exception:
            st.error("History could not be read. Your saved files have not been changed.")
    else:
        workbench(settings)
