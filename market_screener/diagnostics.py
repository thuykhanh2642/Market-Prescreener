"""Read-only, user-triggered checks. No generation or paid API requests."""

from __future__ import annotations

import math
import re
from datetime import UTC, datetime, time
from zoneinfo import ZoneInfo

import httpx
import yfinance as yf
from pydantic import BaseModel

from market_screener.settings import Settings

NEW_YORK = ZoneInfo("America/New_York")


class DataCheck(BaseModel):
    symbol: str
    checked_at: datetime
    previous_close: float | None = None
    premarket_price: float | None = None
    price_at: datetime | None = None
    gap_pct: float | None = None
    status: str


def parse_symbols(value: str) -> list[str]:
    symbols = list(
        dict.fromkeys(word.upper() for word in re.split(r"[\s,]+", value.strip()) if word)
    )
    if not 1 <= len(symbols) <= 10:
        raise ValueError("Enter between 1 and 10 ticker symbols for this data check.")
    if any(not re.fullmatch(r"[A-Z][A-Z0-9.-]{0,14}", symbol) for symbol in symbols):
        raise ValueError("Ticker symbols may contain letters, numbers, periods, and hyphens.")
    return symbols


def gap_percentage(price: float, previous_close: float) -> float:
    if not all(math.isfinite(value) and value > 0 for value in (price, previous_close)):
        raise ValueError("Prices must be finite positive numbers")
    return (price / previous_close - 1) * 100


def check_market_data(symbol: str, freshness_minutes: int = 5) -> DataCheck:
    symbol = parse_symbols(symbol)[0]
    checked = datetime.now(UTC)
    today = checked.astimezone(NEW_YORK).date()
    result = DataCheck(symbol=symbol, checked_at=checked, status="Unavailable")
    try:
        ticker = yf.Ticker(symbol)
        daily = ticker.history(period="1mo", interval="1d", auto_adjust=False, timeout=15)
        minutes = ticker.history(
            period="5d", interval="1m", prepost=True, auto_adjust=False, timeout=15
        )
        if daily.empty or minutes.empty:
            return result
        prior = daily[daily.index.tz_convert(NEW_YORK).date < today]
        local_times = minutes.index.tz_convert(NEW_YORK)
        mask = [
            stamp.date() == today and time(4) <= stamp.time() < time(9, 30) for stamp in local_times
        ]
        premarket = minutes[mask].dropna(subset=["Close"])
        if prior.empty or premarket.empty:
            result.status = "No premarket data today"
            return result
        result.previous_close = float(prior.iloc[-1]["Close"])
        result.premarket_price = float(premarket.iloc[-1]["Close"])
        result.price_at = premarket.index[-1].to_pydatetime().astimezone(UTC)
        result.gap_pct = gap_percentage(result.premarket_price, result.previous_close)
        age = (checked - result.price_at).total_seconds()
        result.status = "Fresh bar" if 0 <= age <= freshness_minutes * 60 else "Stale bar"
        return result
    except Exception:
        # Provider exceptions can contain request details; never display their raw text.
        result.status = "Retrieval failed"
        return result


def local_models(settings: Settings) -> list[str]:
    # Settings only accepts literal loopback hosts. Ignore system proxy variables.
    with httpx.Client(timeout=5, trust_env=False, follow_redirects=False) as client:
        response = client.get(f"{settings.ollama_url}/api/tags")
        response.raise_for_status()
        payload = response.json()
    return [item["name"] for item in payload.get("models", []) if isinstance(item.get("name"), str)]
