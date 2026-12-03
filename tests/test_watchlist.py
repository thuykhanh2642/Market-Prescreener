"""The watchlist: always checked in every scan, and a mover whenever it gaps enough."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError
from streamlit.testing.v1 import AppTest

from market_screener import runner
from market_screener.scan import Status, classify, rank, run_scan
from market_screener.settings import Settings, load_settings, save_settings
from market_screener.storage import save_scan
from market_screener.ui import watch_status
from market_screener.universe import Listing
from tests.test_pipeline import row, scan_result
from tests.test_scan import LISTING, at, quote

SCRIPT = Path(__file__).resolve().parent.parent / "market_screener" / "app.py"


def test_watchlist_symbols_are_normalized_and_checked():
    settings = Settings(watchlist=["brk.b", "$aapl", "AAPL", " spy "])
    assert settings.watchlist == ["BRK-B", "AAPL", "SPY"]
    for bad in (["apple inc"], ["A" * 12], [f"S{i}" for i in range(31)]):
        with pytest.raises(ValidationError):
            Settings(watchlist=bad)


def test_watched_etf_gets_a_price_but_other_etfs_do_not():
    etf = quote(symbol="SPY", quoteType="ETF", longName="SPDR S&P 500 ETF Trust")
    blank = Listing(symbol="SPY", name="", exchange="")
    watched = classify(blank, etf, at(8, 0), 5, watched=True)
    assert (watched.status, watched.name, watched.watchlist) == (
        Status.FRESH,
        "SPDR S&P 500 ETF Trust",
        True,
    )
    assert classify(LISTING, etf, at(8, 0), 5).status == Status.NOT_STOCK


def test_watched_stocks_skip_the_floors_and_the_cap_but_not_the_gap():
    big = [row(f"BIG{i}", 30.0 - i) for i in range(3)]
    cheap = row("CHEAP", 8.0).model_copy(update={"premarket_price": 0.5, "watchlist": True})
    quiet = row("QUIET", 1.0).model_copy(update={"watchlist": True})
    movers, filtered = rank([*big, cheap, quiet], Settings(maximum_candidates=2))
    assert [item.symbol for item in movers] == ["BIG0", "BIG1", "CHEAP"]
    assert filtered == {"Below minimum gap": 1, "Beyond maximum candidates": 1}


def test_scan_always_fetches_the_watchlist(tmp_path):
    fetched = []

    def fetch(symbols):
        fetched.extend(symbols)
        return [quote(), quote(symbol="SPY", quoteType="ETF", longName="SPDR S&P 500")]

    settings = Settings(watchlist=["SPY", "NOPE", "AAPL"])
    result = run_scan([LISTING], settings, fetch=fetch)
    assert sorted(fetched) == ["AAPL", "NOPE", "SPY"] and result.universe_size == 3
    assert [(r.symbol, r.name) for r in result.watchlist] == [
        ("SPY", "SPDR S&P 500"),
        ("NOPE", "NOPE"),
        ("AAPL", "Apple Inc."),
    ]
    assert result.watchlist[1].status == Status.NO_QUOTE
    assert all(r.watchlist for r in result.watchlist)


@pytest.mark.parametrize(
    "status, symbol, expected",
    [
        ("Fresh", "MOVE", "Mover #3"),
        ("Fresh", "CALM", "Under the 5% gap"),
        ("Stale", "CALM", "Stale price"),
        ("No premarket price today", "CALM", "No premarket trading yet"),
        ("No quote returned", "CALM", "Not found on Yahoo Finance"),
    ],
)
def test_watch_status(status, symbol, expected):
    assert watch_status({"symbol": symbol, "status": status}, {"MOVE": 3}, 5.0) == expected


def scan_page(tmp_path, monkeypatch) -> AppTest:
    monkeypatch.setenv("MARKET_SCREENER_DATA_DIR", str(tmp_path))
    monkeypatch.setattr("market_screener.ui.saved_key", lambda account: None)
    monkeypatch.setattr(runner, "_job", None)
    return AppTest.from_file(SCRIPT, default_timeout=30)


def test_scan_page_shows_the_watchlist_and_marks_watched_movers(tmp_path, monkeypatch):
    mover = row("NVDA", 7.0).model_copy(update={"watchlist": True})
    calm = row("AAPL", 0.4).model_copy(update={"watchlist": True})
    result = scan_result(row("BIG", 20.0), mover).model_copy(update={"watchlist": [mover, calm]})
    save_scan(result, tmp_path)
    save_settings(Settings(watchlist=["NVDA", "AAPL"]), tmp_path)
    app = scan_page(tmp_path, monkeypatch).run()
    assert not app.exception
    watch, movers = (frame.value for frame in app.dataframe)  # watchlist sits above movers
    assert list(movers["Symbol"]) == ["BIG", "★ NVDA"]
    assert list(watch["Symbol"]) == ["NVDA", "AAPL"]
    assert list(watch["Status"]) == ["Mover #2", "Under the 5% gap"]


def test_editing_the_watchlist_saves_it_for_the_next_scan(tmp_path, monkeypatch):
    save_scan(scan_result(row("BIG", 20.0)), tmp_path)
    app = scan_page(tmp_path, monkeypatch).run()
    assert any("Add stocks you always want checked" in c.value for c in app.caption)
    box = next(item for item in app.multiselect if item.label == "Stocks to always check")
    box.set_value(["nvda", "brk.b"])
    next(b for b in app.button if b.label == "Save watchlist").click().run()
    assert not app.exception
    assert load_settings(tmp_path).watchlist == ["NVDA", "BRK-B"]
    assert [s.value for s in app.success] == ["Added NVDA, BRK-B."]
    # The list shows straight away, before any new scan.
    table = app.dataframe[0].value
    assert list(table["Symbol"]) == ["NVDA", "BRK-B"]
    assert list(table["Status"]) == ["Added after this scan"] * 2
    assert json.loads((tmp_path / "settings.json").read_text())["watchlist"] == ["NVDA", "BRK-B"]


def test_editor_finds_stocks_and_etfs_by_company_name(tmp_path, monkeypatch):
    folder = tmp_path / "universe"
    folder.mkdir()
    stocks = [{"symbol": "AAPL", "name": "Apple Inc. - Common Stock", "exchange": "Nasdaq"}]
    (folder / "2026-12-02.json").write_text(json.dumps(stocks))
    (folder / "funds-2026-12-02.json").write_text(json.dumps({"SPY": "SPDR S&P 500 ETF Trust"}))
    app = scan_page(tmp_path, monkeypatch).run()
    assert not app.exception
    boxes = [item for item in app.multiselect if item.label == "Stocks to always check"]
    assert len(boxes) == 1  # one place to edit it: the Watchlist panel
    assert boxes[0].options == ["AAPL · Apple Inc.", "SPY · SPDR S&P 500 ETF Trust"]
    assert any("Search 2 US stocks and ETFs by name" in c.value for c in app.caption)


def test_a_typed_company_name_is_not_saved_as_a_ticker(tmp_path, monkeypatch):
    folder = tmp_path / "universe"
    folder.mkdir()
    stocks = [{"symbol": "MSFT", "name": "Microsoft Corporation", "exchange": "Nasdaq"}]
    (folder / "2026-12-02.json").write_text(json.dumps(stocks))
    app = scan_page(tmp_path, monkeypatch).run()
    box = next(item for item in app.multiselect if item.label == "Stocks to always check")
    box.set_value(["microsoft"])
    next(b for b in app.button if b.label == "Save watchlist").click().run()
    assert not app.exception
    assert "Not a ticker symbol: microsoft" in app.error[0].value
    assert load_settings(tmp_path).watchlist == []


def test_a_stock_added_after_a_scan_shows_that_scans_price(tmp_path, monkeypatch):
    from market_screener.storage import scan_json_path

    result = scan_result(row("BIG", 20.0))
    calm = row("AAPL", 0.8)
    jumpy = row("CHEAP", 9.0)  # gapped enough but was not watched, so not a mover then
    result = result.model_copy(update={"rows": [*result.rows, calm, jumpy]})
    save_scan(result, tmp_path)
    path = scan_json_path(result.started_at, tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text(result.model_dump_json())
    save_settings(Settings(watchlist=["AAPL", "CHEAP", "BIG", "ZZZZ"]), tmp_path)
    app = scan_page(tmp_path, monkeypatch).run()
    assert not app.exception
    table = app.dataframe[0].value
    assert list(table["Price"].round(2))[:3] == [10.08, 10.9, 12.0]
    assert table["Price"].isna().iloc[3]  # ZZZZ is in no scan
    assert list(table["Status"]) == [
        "Under the 5% gap",
        "Not a mover: added after this scan",
        "Mover #1",
        "Added after this scan",
    ]
    assert any("Added after this scan: AAPL, CHEAP, BIG, ZZZZ" in c.value for c in app.caption)


def test_phones_get_the_columns_that_fit(tmp_path, monkeypatch):
    mover = row("NVDA", 7.0).model_copy(update={"watchlist": True})
    save_scan(scan_result(mover).model_copy(update={"watchlist": [mover]}), tmp_path)
    save_settings(Settings(watchlist=["NVDA"]), tmp_path)
    monkeypatch.setattr("market_screener.ui.phone", lambda: True)
    app = scan_page(tmp_path, monkeypatch).run()
    assert not app.exception
    watch, movers = (list(frame.proto.column_order) for frame in app.dataframe)
    assert watch == ["Symbol", "Gap", "Price", "Status"]
    assert movers == ["#", "Symbol", "Gap", "Price"]
