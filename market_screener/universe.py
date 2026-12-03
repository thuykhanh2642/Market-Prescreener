"""US exchange-listed company shares from Nasdaq Trader's free symbol directory.

Keeps common shares and ADRs. Drops ETFs, test issues, preferred shares, warrants,
units, rights, and exchange-traded notes or debentures. OTC securities are not in
these files at all.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import httpx
from pydantic import BaseModel

from market_screener.diagnostics import NEW_YORK
from market_screener.settings import data_directory

SOURCES = {
    "nasdaqlisted": "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt",
    "otherlisted": "https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt",
}
OTHER_EXCHANGES = {
    "A": "NYSE American",
    "N": "NYSE",
    "P": "NYSE Arca",
    "Z": "Cboe BZX",
    "V": "IEX",
}
# Share classes such as BF.B are kept; Yahoo writes them as BF-B. Other suffixes
# (.U units, .W warrants, .R rights) and $ (preferred series) are dropped.
CLASS_SUFFIXES = {"A", "B", "C"}
EXCLUDED_NAME = re.compile(
    r"\bwarrants?\b"
    r"|\brights?\b"
    r"|\bunits?,? each\b|[-–]\s*units?\s*$"
    r"|\bpreferred (stock|shares?|securities|units)\b|\bperpetual preferred\b"
    r"|\bnotes? due\b|\bdebentures?\b|\bsenior notes\b|\bsubordinated notes\b"
    r"|\d(\.\d+)?\s*%",
    re.IGNORECASE,
)


class Listing(BaseModel):
    symbol: str  # Yahoo Finance spelling
    name: str
    exchange: str


def _rows(text: str, symbol_column: str) -> list[dict[str, str]]:
    lines = [line for line in text.splitlines() if line.strip()]
    header = lines[0].split("|") if lines else []
    if not {symbol_column, "Security Name", "ETF", "Test Issue"} <= set(header):
        raise ValueError("Unexpected symbol directory format")
    rows = []
    for line in lines[1:]:
        if line.startswith("File Creation Time"):
            continue
        values = line.split("|")
        if len(values) == len(header):
            rows.append(dict(zip(header, values, strict=True)))
    return rows


def yahoo_symbol(symbol: str) -> str | None:
    if not re.fullmatch(r"[A-Z]+(\.[A-Z])?", symbol):
        return None
    base, _, suffix = symbol.partition(".")
    if suffix and suffix not in CLASS_SUFFIXES:
        return None
    return f"{base}-{suffix}" if suffix else base


def _keep(name: str, etf: str, test_issue: str) -> bool:
    return etf == "N" and test_issue == "N" and not EXCLUDED_NAME.search(name)


def parse_listings(nasdaq_text: str, other_text: str) -> list[Listing]:
    listings: dict[str, Listing] = {}
    for row in _rows(nasdaq_text, "Symbol"):
        name = row["Security Name"].strip()
        symbol = yahoo_symbol(row["Symbol"].strip())
        if symbol and _keep(name, row["ETF"], row["Test Issue"]):
            listings[symbol] = Listing(symbol=symbol, name=name, exchange="Nasdaq")
    for row in _rows(other_text, "ACT Symbol"):
        name = row["Security Name"].strip()
        symbol = yahoo_symbol(row["ACT Symbol"].strip())
        if symbol and _keep(name, row["ETF"], row["Test Issue"]):
            code = row["Exchange"]
            exchange = OTHER_EXCHANGES.get(code, f"Exchange {code}")
            listings.setdefault(symbol, Listing(symbol=symbol, name=name, exchange=exchange))
    return sorted(listings.values(), key=lambda item: item.symbol)


def parse_funds(nasdaq_text: str, other_text: str) -> dict[str, str]:
    """ETFs from the same directory, symbol -> name, so a watchlist can find them by name."""
    funds = {}
    for text, column in ((nasdaq_text, "Symbol"), (other_text, "ACT Symbol")):
        for row in _rows(text, column):
            symbol = yahoo_symbol(row[column].strip())
            if symbol and row["ETF"] == "Y" and row["Test Issue"] == "N":
                funds.setdefault(symbol, row["Security Name"].strip())
    return dict(sorted(funds.items()))


def cached_listings(directory: Path | None = None) -> list[Listing]:
    """The stocks saved by the latest scan's download, without downloading; [] if none yet."""
    folder = (directory or data_directory()) / "universe"
    paths = sorted(path for path in folder.glob("*.json") if not path.name.startswith("funds-"))
    if not paths:
        return []
    return [Listing.model_validate(item) for item in json.loads(paths[-1].read_text("utf-8"))]


def load_funds(directory: Path | None = None) -> dict[str, str]:
    """The ETFs saved with the latest symbol download, or none yet."""
    folder = (directory or data_directory()) / "universe"
    paths = sorted(folder.glob("funds-*.json"))
    return json.loads(paths[-1].read_text("utf-8")) if paths else {}


def _download(url: str) -> str:
    with httpx.Client(timeout=30, follow_redirects=False) as client:
        response = client.get(url)
        response.raise_for_status()
        return response.text


def load_universe(
    directory: Path | None = None,
    download: Callable[[str], str] = _download,
    today: str | None = None,
) -> list[Listing]:
    """Return today's listings, downloading them at most once per New York date."""
    folder = (directory or data_directory()) / "universe"
    today = today or datetime.now(NEW_YORK).date().isoformat()
    cached = folder / f"{today}.json"
    if cached.exists():
        return [Listing.model_validate(item) for item in json.loads(cached.read_text("utf-8"))]
    nasdaq, other = download(SOURCES["nasdaqlisted"]), download(SOURCES["otherlisted"])
    listings = parse_listings(nasdaq, other)
    if len(listings) < 1000:
        raise ValueError("The symbol directory looks incomplete; try again later.")
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("*.json"):
        old.unlink(missing_ok=True)
    cached.write_text(json.dumps([item.model_dump() for item in listings]), "utf-8")
    (folder / f"funds-{today}.json").write_text(json.dumps(parse_funds(nasdaq, other)), "utf-8")
    return listings
