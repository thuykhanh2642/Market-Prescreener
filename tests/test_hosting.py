"""Running on a server such as a Synology NAS: keys, Ollama address, schedule, wording."""

from datetime import datetime
from datetime import time as clock
from pathlib import Path

import pytest
from pydantic import ValidationError
from streamlit.testing.v1 import AppTest

from market_screener import credentials
from market_screener.credentials import saved_key
from market_screener.diagnostics import NEW_YORK
from market_screener.scheduler import next_run, parse_times, run_schedule
from market_screener.settings import Settings
from market_screener.ui import cached_models

SCRIPT = Path(__file__).resolve().parent.parent / "market_screener" / "app.py"
TIMES = [clock(7, 30), clock(9, 15)]


def et(day, hour, minute=0):
    return datetime(2026, 12, day, hour, minute, tzinfo=NEW_YORK)  # Dec 2026: 4th is a Friday


def test_parse_times_sorts_and_checks_premarket_hours():
    assert parse_times(" 9:15,07:30, 07:30") == TIMES
    for bad in ("7.30", "", "10:00", "03:59"):
        with pytest.raises(ValueError):
            parse_times(bad)


@pytest.mark.parametrize(
    "now, expected",
    [
        (et(2, 6), et(2, 7, 30)),  # Wednesday morning: today's first time
        (et(2, 7, 30), et(2, 9, 15)),  # exactly at a time: the next one
        (et(4, 9, 16), et(7, 7, 30)),  # Friday after the last scan: Monday
        (et(5, 8), et(7, 7, 30)),  # Saturday: Monday
    ],
)
def test_next_run_skips_weekends(now, expected):
    assert next_run(now, TIMES) == expected


def test_schedule_keeps_going_after_a_failed_scan():
    clock_now = [et(2, 7, 29)]
    calls = []

    def sleep(seconds):
        clock_now[0] = clock_now[0].fromtimestamp(clock_now[0].timestamp() + seconds, NEW_YORK)

    def scan():
        calls.append(clock_now[0].strftime("%H:%M"))
        if len(calls) == 1:
            raise RuntimeError("network down")
        return 0

    run_schedule(TIMES, scan, now=lambda: clock_now[0], sleep=sleep, runs=2)
    assert calls == ["07:30", "09:15"]


@pytest.mark.parametrize(
    "url",
    [
        "http://192.168.1.20:11434",
        "http://10.0.0.5:11434",
        "http://gaming-pc:11434",
        "http://pc.local:11434",
        "http://100.101.1.2:11434",
        "http://127.0.0.1:11434",
        "http://my-pc.tail1234.ts.net:11434",
    ],
)
def test_ollama_on_the_home_network_is_allowed(url):
    assert Settings(ollama_url=url).ollama_url == url


@pytest.mark.parametrize(
    "url", ["http://8.8.8.8:11434", "http://ollama.example.com", "http://0.0.0.0:11434"]
)
def test_ollama_on_the_internet_is_rejected(url):
    with pytest.raises(ValidationError):
        Settings(ollama_url=url)


def test_environment_key_is_used_without_a_credential_store(monkeypatch):
    monkeypatch.setattr(credentials.sys, "platform", "linux")
    assert saved_key("Firecrawl") is None
    monkeypatch.setenv("MARKET_SCREENER_FIRECRAWL_KEY", " fc-env ")
    assert saved_key("Firecrawl") == "fc-env"


def test_hosted_connections_explain_server_keys(tmp_path, monkeypatch):
    monkeypatch.setenv("MARKET_SCREENER_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MARKET_SCREENER_HOSTED", "1")
    monkeypatch.setenv("MARKET_SCREENER_FIRECRAWL_KEY", "fc-env")
    monkeypatch.setattr(credentials.sys, "platform", "linux")
    monkeypatch.setattr("market_screener.ui.available_models", lambda *args: [("m", "m")])
    cached_models.clear()
    app = AppTest.from_file(SCRIPT).run()
    assert any("Runs on your server" in item.value for item in app.sidebar.caption)
    app.switch_page("views/connections.py").run()
    assert not app.exception
    captions = [item.value for item in app.caption]
    assert "A key is set in the server's settings (MARKET_SCREENER_FIRECRAWL_KEY)." in captions
    assert not app.checkbox  # no credential store to remember keys in
    assert not [b for b in app.button if b.label == "Forget saved key"]
