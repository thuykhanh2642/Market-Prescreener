"""News evidence for one stock, normalised so the model only ever sees numbered items."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from pydantic import BaseModel

NewsFetcher = Callable[[str, int], list[dict]]


class Evidence(BaseModel):
    id: str  # E1, E2, ... — the only thing the model may cite
    title: str
    summary: str = ""
    publisher: str = ""
    url: str
    published_at: datetime
    tickers: list[str] = []


class EvidenceSet(BaseModel):
    symbol: str
    retrieved_at: datetime
    complete: bool  # False when retrieval failed; never treat that as "no news"
    items: list[Evidence] = []


def fetch_yahoo_news(symbol: str, count: int) -> list[dict]:
    import yfinance as yf

    return yf.Ticker(symbol).get_news(count=count) or []


def _text(value, limit: int) -> str:
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


def _parse(raw: dict) -> dict | None:
    content = raw.get("content") if isinstance(raw.get("content"), dict) else raw
    if content.get("contentType") not in (None, "STORY", "VIDEO"):
        return None
    title = _text(content.get("title"), 300)
    url = ((content.get("canonicalUrl") or {}).get("url") or "").strip()
    try:
        published = datetime.fromisoformat(str(content.get("pubDate")).replace("Z", "+00:00"))
    except ValueError:
        return None
    if not title or not url.startswith("https://") or published.tzinfo is None:
        return None
    tickers = [
        item["symbol"]
        for item in ((content.get("finance") or {}).get("stockTickers") or [])
        if isinstance(item, dict) and isinstance(item.get("symbol"), str)
    ]
    return {
        "title": title,
        "summary": _text(content.get("summary") or content.get("description"), 600),
        "publisher": _text((content.get("provider") or {}).get("displayName"), 100),
        "url": url,
        "published_at": published.astimezone(UTC),
        "tickers": tickers,
    }


def gather_evidence(
    symbol: str,
    lookback_hours: int,
    fetch: NewsFetcher = fetch_yahoo_news,
    now: datetime | None = None,
    limit: int = 10,
) -> EvidenceSet:
    """News published within the lookback window, newest first, de-duplicated by URL."""
    now = now or datetime.now(UTC)
    try:
        raw_items = fetch(symbol, 20)
    except Exception:
        # Provider errors can include request details; record only the failure.
        return EvidenceSet(symbol=symbol, retrieved_at=now, complete=False)
    cutoff = now - timedelta(hours=lookback_hours)
    seen: set[str] = set()
    parsed = []
    for raw in raw_items if isinstance(raw_items, list) else []:
        item = _parse(raw) if isinstance(raw, dict) else None
        if item and cutoff <= item["published_at"] <= now + timedelta(minutes=5):
            if item["url"] not in seen:
                seen.add(item["url"])
                parsed.append(item)
    parsed.sort(key=lambda item: item["published_at"], reverse=True)
    items = [Evidence(id=f"E{i}", **item) for i, item in enumerate(parsed[:limit], 1)]
    return EvidenceSet(symbol=symbol, retrieved_at=now, complete=True, items=items)
