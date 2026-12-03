"""Firecrawl news search, used only when Yahoo Finance has no news for a candidate.

Each user supplies their own Firecrawl key. Searches are cached for a short time and
capped per scan so a scan cannot drain the monthly allowance. Failures are reported
as a status, never as "no news", and error bodies are never shown (they can echo
request details).
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from enum import StrEnum
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from market_screener.settings import data_directory

SEARCH_URL = "https://api.firecrawl.dev/v2/search"
CREDITS_URL = "https://api.firecrawl.dev/v2/team/credit-usage"
CREDITS_PER_SEARCH = 2  # 2 credits per 10 results, rounded up; we ask for at most 10
CACHE_SECONDS = 30 * 60
NAME_NOISE = re.compile(
    r"\s+(-\s+.*|common stock.*|class [a-z]\b.*|ordinary shares?.*|subordinate voting.*"
    r"|american depositary.*|units?\b.*|shares of beneficial.*)$",
    re.IGNORECASE,
)


class SearchStatus(StrEnum):
    SEARCHED = "searched"
    NOT_SET_UP = "not set up"
    OFF = "off"  # the credit cap is 0, so web search is turned off
    CAPPED = "skipped: credit cap reached"
    OUT_OF_CREDITS = "out of credits"
    KEY_REJECTED = "key rejected"
    RATE_LIMITED = "rate limited"
    FAILED = "failed"
    # Firecrawl only searches back from now, so long after a scan it would mix in news
    # published after the move; research is left incomplete instead.
    LATE = "skipped: too long after the scan"


SEARCH_FAILURES = {
    SearchStatus.CAPPED,
    SearchStatus.OUT_OF_CREDITS,
    SearchStatus.KEY_REJECTED,
    SearchStatus.RATE_LIMITED,
    SearchStatus.FAILED,
    SearchStatus.LATE,
}


class SearchError(Exception):
    def __init__(self, status: SearchStatus) -> None:
        super().__init__(status.value)
        self.status = status


def company_name(symbol: str, name: str) -> str:
    """'Glass House Brands Inc. Subordinate Voting Shares' -> 'Glass House Brands Inc.'"""
    return NAME_NOISE.sub("", name).strip(" ,-") or symbol


def company_query(symbol: str, name: str) -> str:
    return f'"{company_name(symbol, name)}" {symbol} stock'


def time_filter(lookback_hours: int) -> str:
    if lookback_hours <= 1:
        return "qdr:h"
    return "qdr:d" if lookback_hours <= 24 else "qdr:w"


class FirecrawlSearch:
    def __init__(
        self,
        api_key: str,
        max_credits: int,
        cache_dir: Path | None = None,
        post=None,
    ) -> None:
        self._key = api_key
        self.max_credits = max_credits
        self.credits_used = 0
        self.cache_dir = cache_dir or data_directory() / "websearch-cache"
        self._post = post or self._http_post

    def _http_post(self, url: str, body: dict) -> tuple[int, dict]:
        headers = {"Authorization": f"Bearer {self._key}"}
        with httpx.Client(timeout=30) as client:
            response = client.post(url, json=body, headers=headers)
        try:
            payload = response.json()
        except ValueError:
            payload = {}
        return response.status_code, payload if isinstance(payload, dict) else {}

    def _cache_path(self, body: dict) -> Path:
        digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:24]
        return self.cache_dir / f"{digest}.json"

    def search(self, symbol: str, name: str, lookback_hours: int) -> list[dict]:
        """Raw news items, newest relevant first. Raises SearchError on any failure."""
        body = {
            "query": company_query(symbol, name),
            "sources": ["news"],
            "tbs": time_filter(lookback_hours),
            "limit": 10,
            "country": "US",
            "timeout": 25000,
        }
        cached = self._cache_path(body)
        if cached.exists() and time.time() - cached.stat().st_mtime < CACHE_SECONDS:
            try:
                return json.loads(cached.read_text("utf-8"))
            except ValueError:
                cached.unlink(missing_ok=True)
        if self.max_credits == 0:
            raise SearchError(SearchStatus.OFF)
        if self.credits_used + CREDITS_PER_SEARCH > self.max_credits:
            raise SearchError(SearchStatus.CAPPED)
        try:
            status, payload = self._post(SEARCH_URL, body)
        except httpx.HTTPError as exc:
            raise SearchError(SearchStatus.FAILED) from exc
        if status in (401, 403):
            raise SearchError(SearchStatus.KEY_REJECTED)
        if status == 402:
            raise SearchError(SearchStatus.OUT_OF_CREDITS)
        if status == 429:
            raise SearchError(SearchStatus.RATE_LIMITED)
        if status != 200 or payload.get("success") is not True:
            raise SearchError(SearchStatus.FAILED)
        used = payload.get("creditsUsed")
        self.credits_used += used if isinstance(used, int) and used >= 0 else CREDITS_PER_SEARCH
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        items = [item for item in data.get("news") or [] if isinstance(item, dict)]
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        cached.write_text(json.dumps(items), "utf-8")
        return items

    def remaining_credits(self) -> int | None:
        """Credits left this billing period, or None if Firecrawl does not say."""
        try:
            headers = {"Authorization": f"Bearer {self._key}"}
            with httpx.Client(timeout=15) as client:
                response = client.get(CREDITS_URL, headers=headers)
            value = response.json().get("data", {}).get("remainingCredits")
        except (httpx.HTTPError, ValueError, AttributeError):
            return None
        return int(value) if isinstance(value, int | float) else None


def parse_search_items(raw: list[dict]) -> list[dict]:
    """Normalise Firecrawl news items for Evidence; dates are often relative or missing."""
    items = []
    for item in raw:
        url = str(item.get("url") or "").strip()
        title = " ".join(str(item.get("title") or "").split())[:300]
        if not title or not url.startswith("https://"):
            continue
        items.append(
            {
                "title": title,
                "summary": " ".join(str(item.get("snippet") or "").split())[:600],
                "publisher": urlsplit(url).hostname or "",
                "url": url,
                "published_at": None,
                "date_text": " ".join(str(item.get("date") or "").split())[:40],
                "source": "Web search",
            }
        )
    return items
