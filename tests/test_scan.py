from datetime import datetime

import pytest

from market_screener.diagnostics import NEW_YORK
from market_screener.scan import Status, classify, previous_close, rank, run_scan
from market_screener.settings import Settings
from market_screener.universe import (
    Listing,
    cached_listings,
    load_funds,
    load_universe,
    parse_listings,
    yahoo_symbol,
)

NASDAQ = """\
Symbol|Security Name|Market Category|Test Issue|Financial Status|Round Lot Size|ETF|NextShares
AAPL|Apple Inc. - Common Stock|Q|N|N|100|N|N
QQQ|Invesco QQQ Trust, Series 1|G|N|N|100|Y|N
ZZZT|Test Company - Common Stock|G|Y|N|100|N|N
PFBC|Preferred Bank - Common Stock|Q|N|N|100|N|N
AACIU|Armada Acquisition Corp. III - Units|G|N|N|100|N|N
AACIW|Armada Acquisition Corp. III - Warrant|G|N|N|100|N|N
AACPR|Apogee Acquisition Corp - Rights|G|N|N|100|N|N
BABA|Alibaba Group - American Depositary Shares, each representing eight shares|Q|N|N|100|N|N
File Creation Time: 1201202621:33|||||||
"""
OTHER = """ACT Symbol|Security Name|Exchange|CQS Symbol|ETF|Round Lot Size|Test Issue|NASDAQ Symbol
AB|AllianceBernstein Holding L.P.  Units|N|AB|N|100|N|AB
ABR$D|Arbor Realty Trust 6.375% Series D Cumulative Redeemable Preferred Stock|N|ABRpD|N|100|N|ABR-D
AAC.U|Ares Acquisition Units, each consisting of one share and one warrant|N|AAC.U|N|100|N|AAC=
BF.B|Brown Forman Inc Class B Common Stock|N|BF.B|N|100|N|BF.B
AFGB|American Financial Group, Inc. 5.875% Subordinated Debentures due 2059|N|AFGB|N|100|N|AFGB
DDS|Dillard's, Inc. Common Stock|F|DDS|N|100|N|DDS
AAPL|Duplicate should not replace the Nasdaq row|N|AAPL|N|100|N|AAPL
File Creation Time: 1201202621:33||||||
"""


def at(hour: int, minute: int = 0, day: int = 2) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=NEW_YORK)


def quote(**overrides) -> dict:
    base = {
        "symbol": "AAPL",
        "quoteType": "EQUITY",
        "marketState": "PRE",
        "regularMarketPrice": 100.0,
        "regularMarketPreviousClose": 90.0,
        "regularMarketTime": at(16, 0, day=1).timestamp(),
        "preMarketPrice": 110.0,
        "preMarketTime": at(7, 58).timestamp(),
        "preMarketChangePercent": 10.0,
        "averageDailyVolume3Month": 5_000_000,
    }
    return {**base, **overrides}


LISTING = Listing(symbol="AAPL", name="Apple Inc.", exchange="Nasdaq")


def test_universe_keeps_company_shares_only():
    listings = {item.symbol: item for item in parse_listings(NASDAQ, OTHER)}
    assert set(listings) == {"AAPL", "PFBC", "BABA", "AB", "BF-B", "DDS"}
    assert listings["AAPL"].name == "Apple Inc. - Common Stock"
    assert listings["DDS"].exchange == "Exchange F"


@pytest.mark.parametrize(
    "raw, expected",
    [("AAPL", "AAPL"), ("BF.B", "BF-B"), ("AAC.W", None), ("ABR$D", None), ("ab", None)],
)
def test_yahoo_symbol(raw, expected):
    assert yahoo_symbol(raw) == expected


def test_universe_downloads_once_per_day(tmp_path):
    letters = [a + b + c for a in "ABCDEFGHIJ" for b in "ABCDEFGHIJ" for c in "ABCDEFGHIJKL"]
    extra = "\n".join(f"X{s}|Stock {s} Common Stock|Q|N|N|100|N|N" for s in letters)
    many = NASDAQ.replace("AAPL|Apple", extra + "\nAAPL|Apple")
    calls = []

    def download(url):
        calls.append(url)
        return many if "nasdaqlisted" in url else OTHER

    first = load_universe(tmp_path, download, today="2026-12-02")
    second = load_universe(tmp_path, download, today="2026-12-02")
    assert len(calls) == 2 and first == second and len(first) > 1000
    load_universe(tmp_path, download, today="2026-12-03")
    assert len(calls) == 4
    names = sorted(path.name for path in (tmp_path / "universe").iterdir())
    assert names == ["2026-12-03.json", "funds-2026-12-03.json"]
    # ETFs are kept apart so a watchlist can find them by name; reading never downloads.
    assert load_funds(tmp_path) == {"QQQ": "Invesco QQQ Trust, Series 1"}
    assert cached_listings(tmp_path) == load_universe(tmp_path, download, today="2026-12-03")
    assert len(calls) == 4 and cached_listings(tmp_path / "empty") == []


def test_universe_rejects_incomplete_directory(tmp_path):
    with pytest.raises(ValueError, match="incomplete"):
        load_universe(
            tmp_path, lambda url: NASDAQ if "nasdaqlisted" in url else OTHER, "2026-12-02"
        )


def test_universe_rejects_wrong_columns():
    with pytest.raises(ValueError, match="format"):
        parse_listings(NASDAQ, NASDAQ)


def test_previous_close_before_the_open_is_last_session_close():
    assert previous_close(quote(), at(8).date()) == 100.0
    during = quote(regularMarketTime=at(10).timestamp())
    assert previous_close(during, at(10).date()) == 90.0


def test_fresh_premarket_quote():
    row = classify(LISTING, quote(), at(8), freshness_minutes=5)
    assert row.status == Status.FRESH
    assert row.gap_pct == pytest.approx(10.0)
    assert row.yahoo_change_pct == 10.0


@pytest.mark.parametrize(
    "overrides, now, status",
    [
        ({}, at(8, 10), Status.STALE),
        ({"preMarketTime": at(8, 0, day=1).timestamp()}, at(8), Status.NO_PREMARKET),
        ({"preMarketTime": at(9, 45).timestamp()}, at(9, 46), Status.NO_PREMARKET),
        ({"preMarketPrice": None}, at(8), Status.NO_PREMARKET),
        ({"preMarketPrice": float("nan")}, at(8), Status.NO_PREMARKET),
        ({"quoteType": "ETF"}, at(8), Status.NOT_STOCK),
        ({"regularMarketPrice": None}, at(8), Status.NO_PREVIOUS_CLOSE),
    ],
)
def test_unusable_quotes_are_labelled(overrides, now, status):
    row = classify(LISTING, quote(**overrides), now, freshness_minutes=5)
    assert row.status == status
    assert row.gap_pct is None or status == Status.STALE


def test_rank_filters_and_sorts_by_size_of_move():
    settings = Settings(maximum_candidates=2)

    def row(symbol, price, **extra):
        listing = Listing(symbol=symbol, name=symbol, exchange="Nasdaq")
        return classify(listing, quote(symbol=symbol, preMarketPrice=price, **extra), at(8), 5)

    rows = [
        row("UP", 112.0),  # +12%
        row("DOWN", 80.0),  # -20%
        row("SMALL", 103.0),  # +3%
        row("BIG", 106.0),  # +6%, but beyond the maximum of two
        row("PENNY", 0.5, regularMarketPrice=0.4),
        row("THIN", 120.0, averageDailyVolume3Month=1_000),
        row("OLD", 150.0, preMarketTime=at(7, 0).timestamp()),
    ]
    candidates, filtered = rank(rows, settings)
    assert [item.symbol for item in candidates] == ["DOWN", "UP"]
    assert filtered == {
        "Below minimum gap": 1,
        "Below minimum price": 1,
        "Below minimum average volume": 1,
        "Beyond maximum candidates": 1,
    }


def test_run_scan_reports_failed_batches_and_missing_quotes():
    listings = [Listing(symbol=f"S{i}", name=f"Stock {i}", exchange="NYSE") for i in range(5)]

    def fetch(symbols):
        if "S2" in symbols:
            raise RuntimeError("secret request details")
        return [{"symbol": s, "quoteType": "EQUITY"} for s in symbols if s != "S1"]

    progress = []
    result = run_scan(
        listings,
        Settings(),
        fetch=fetch,
        batch_size=2,
        workers=2,
        on_progress=lambda done, total: progress.append((done, total)),
    )
    statuses = {row.symbol: row.status for row in result.rows}
    assert statuses == {
        "S0": Status.NO_PREMARKET,
        "S1": Status.NO_QUOTE,
        "S2": Status.FAILED,
        "S3": Status.FAILED,
        "S4": Status.NO_PREMARKET,
    }
    assert (result.batches, result.failed_batches) == (3, 1)
    assert result.filters["minimum_gap"] == 5.0 and result.filters["maximum_candidates"] == 20
    assert progress[-1] == (3, 3)
    assert result.candidates == []
    assert "secret" not in result.model_dump_json()
