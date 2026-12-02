from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import pytest
from pydantic import ValidationError
from streamlit.testing.v1 import AppTest

from market_screener import diagnostics
from market_screener.diagnostics import DataCheck, gap_percentage, parse_symbols
from market_screener.settings import Settings, load_settings, save_settings
from market_screener.storage import recent_data_checks, save_data_checks


@pytest.mark.parametrize("price,close,gap", [(105, 100, 5), (90, 100, -10), (10, 10, 0)])
def test_gap(price, close, gap):
    assert gap_percentage(price, close) == pytest.approx(gap)


@pytest.mark.parametrize("price,close", [(0, 10), (10, 0), (float("nan"), 10), (float("inf"), 10)])
def test_gap_rejects_invalid_prices(price, close):
    with pytest.raises(ValueError):
        gap_percentage(price, close)


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com",
        "http://169.254.169.254",
        "http://localhost@evil.com",
        "http://localhost:80/private",
        "http://localhost?redirect=1",
    ],
)
def test_ollama_rejects_nonlocal_addresses(url):
    with pytest.raises(ValidationError):
        Settings(ollama_url=url)


def test_settings_roundtrip_and_no_secrets(tmp_path):
    value = Settings(model="qwen3.5:9b")
    save_settings(value, tmp_path)
    assert load_settings(tmp_path) == value
    with pytest.raises(ValidationError):
        Settings(api_key="test-only-secret")
    assert "secret" not in (tmp_path / "settings.json").read_text()


def test_symbols_normalize_and_limit():
    assert parse_symbols("aapl, MSFT aapl BRK-B") == ["AAPL", "MSFT", "BRK-B"]
    with pytest.raises(ValueError):
        parse_symbols("AAPL; curl example.com")
    with pytest.raises(ValueError):
        parse_symbols(" ")


def test_history_roundtrip(tmp_path):
    check = DataCheck(symbol="AAPL", checked_at=datetime.now(UTC), status="Unavailable")
    save_data_checks([check], tmp_path)
    assert recent_data_checks(tmp_path)[0]["symbol"] == "AAPL"
    assert recent_data_checks(tmp_path)[0]["premarket_price"] is None


def test_missing_premarket_does_not_use_regular_price(monkeypatch):
    daily = pd.DataFrame(
        {"Close": [100.0]}, index=pd.DatetimeIndex(["2020-01-02 00:00"], tz="America/New_York")
    )
    now = datetime.now(diagnostics.NEW_YORK)
    regular = pd.DataFrame(
        {"Close": [150.0]},
        index=pd.DatetimeIndex([now.replace(hour=10, minute=0, second=0, microsecond=0)]),
    )

    class Ticker:
        def history(self, *, interval, **kwargs):
            return daily if interval == "1d" else regular

    monkeypatch.setattr(diagnostics.yf, "Ticker", lambda symbol: Ticker())
    result = diagnostics.check_market_data("AAPL")
    assert result.status == "No premarket data today"
    assert result.premarket_price is None
    assert result.gap_pct is None


def test_provider_failure_is_explicit(monkeypatch):
    def fail(symbol):
        raise RuntimeError("private upstream details")

    monkeypatch.setattr(diagnostics.yf, "Ticker", fail)
    result = diagnostics.check_market_data("AAPL")
    assert result.status == "Retrieval failed"
    assert "private" not in result.model_dump_json()


def test_dashboard_empty_and_settings_navigation(tmp_path, monkeypatch):
    monkeypatch.setenv("MARKET_SCREENER_DATA_DIR", str(tmp_path))
    monkeypatch.setattr("market_screener.ui.saved_key", lambda account: None)
    script = Path(__file__).resolve().parent.parent / "market_screener" / "app.py"
    app = AppTest.from_file(script).run()
    assert not app.exception
    assert any("No scans yet" in item.value for item in app.subheader)
    app.switch_page("pages/data_check.py").run()
    assert any("No data checks yet" in item.value for item in app.subheader)
    app.switch_page("pages/connections.py").run()
    assert not app.exception
    app.selectbox[0].set_value("Claude API").run()
    assert not app.exception
    assert any(field.label == "Claude API key" for field in app.text_input)


def test_serve_disables_development_mode(monkeypatch):
    # Frozen bundles are outside site-packages, so Streamlit would otherwise enable
    # development mode and reject --server.port.
    from streamlit.web import cli

    from market_screener import launcher

    monkeypatch.setattr(cli, "main", lambda: None)
    monkeypatch.setattr(launcher.sys, "argv", [])
    launcher.serve(18574)
    assert "--global.developmentMode=false" in launcher.sys.argv
    assert "--server.port=18574" in launcher.sys.argv
