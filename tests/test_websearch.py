import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from market_screener import pipeline
from market_screener.analysis import Outcome, analyze, build_prompt
from market_screener.evidence import EvidenceSet, add_web_results
from market_screener.pipeline import research_candidates
from market_screener.settings import Settings
from market_screener.storage import save_scan
from market_screener.websearch import (
    FirecrawlSearch,
    SearchError,
    SearchStatus,
    company_query,
    parse_search_items,
    time_filter,
)
from tests.test_analysis import MOVE, FakeProvider, answer
from tests.test_pipeline import news, row, scan_result

NOW = datetime(2026, 12, 2, 13, 0, tzinfo=UTC)
NEWS_ITEM = {
    "title": "Acme wins big contract",
    "url": "https://wire.example/acme-contract",
    "snippet": "Acme signed a five-year deal.",
    "date": "3 hours ago",
}


class FakePost:
    def __init__(self, *replies):
        self.replies, self.bodies = list(replies), []

    def __call__(self, url, body):
        self.bodies.append(body)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def searcher(tmp_path, *replies, cap=20):
    post = FakePost(*replies)
    return FirecrawlSearch("fc-test", cap, cache_dir=tmp_path, post=post), post


def ok(items=(NEWS_ITEM,), credits=2):
    return 200, {"success": True, "data": {"news": list(items)}, "creditsUsed": credits}


def test_company_query_drops_share_class_wording():
    name = "Glass House Brands Inc. Subordinate Voting Shares"
    assert company_query("GLAS", name) == '"Glass House Brands Inc." GLAS stock'
    assert company_query("AAPL", "Apple Inc. - Common Stock") == '"Apple Inc." AAPL stock'
    assert company_query("BF-B", "Brown Forman Inc Class B Common Stock").startswith(
        '"Brown Forman Inc"'
    )


def test_time_filter():
    assert [time_filter(h) for h in (1, 24, 48)] == ["qdr:h", "qdr:d", "qdr:w"]


def test_search_counts_credits_and_caches(tmp_path):
    search, post = searcher(tmp_path, ok(credits=2))
    assert search.search("ACME", "Acme Corp", 24) == [NEWS_ITEM]
    assert search.search("ACME", "Acme Corp", 24) == [NEWS_ITEM]  # served from cache
    assert len(post.bodies) == 1 and search.credits_used == 2
    body = post.bodies[0]
    assert body["sources"] == ["news"] and body["tbs"] == "qdr:d" and body["limit"] == 10


def test_search_stops_at_the_credit_cap(tmp_path):
    search, post = searcher(tmp_path, ok(), cap=3)
    search.search("ONE", "One Inc", 24)
    with pytest.raises(SearchError) as error:
        search.search("TWO", "Two Inc", 24)
    assert error.value.status == SearchStatus.CAPPED and len(post.bodies) == 1


@pytest.mark.parametrize(
    "reply, status",
    [
        ((401, {"error": "Invalid token fc-test"}), SearchStatus.KEY_REJECTED),
        ((402, {"error": "Insufficient credits"}), SearchStatus.OUT_OF_CREDITS),
        ((429, {}), SearchStatus.RATE_LIMITED),
        ((500, {"success": False}), SearchStatus.FAILED),
        ((200, {"success": False}), SearchStatus.FAILED),
        (httpx.ConnectTimeout("timed out"), SearchStatus.FAILED),
    ],
)
def test_search_failures_become_statuses(tmp_path, reply, status):
    search, _ = searcher(tmp_path, reply)
    with pytest.raises(SearchError) as error:
        search.search("ACME", "Acme Corp", 24)
    assert error.value.status == status
    assert "fc-test" not in str(error.value) and search.credits_used == 0


def test_parse_search_items():
    raw = [NEWS_ITEM, {"title": "No link"}, {"title": "Plain", "url": "http://x.example"}]
    items = parse_search_items(raw)
    assert len(items) == 1
    assert items[0]["publisher"] == "wire.example" and items[0]["date_text"] == "3 hours ago"
    assert items[0]["published_at"] is None and items[0]["source"] == "Web search"


def test_web_results_continue_numbering_and_complete_research():
    failed_yahoo = EvidenceSet(symbol="ACME", retrieved_at=NOW, complete=False)
    merged = add_web_results(failed_yahoo, parse_search_items([NEWS_ITEM] * 2), "searched")
    assert [item.id for item in merged.items] == ["E1"]  # duplicate URL dropped
    assert merged.complete and merged.web_search == "searched"
    prompt = build_prompt(MOVE, merged)
    assert "[E1] 3 hours ago | wire.example | Acme wins big contract" in prompt


@pytest.mark.parametrize(
    "status, complete, outcome, problem",
    [
        ("searched", True, Outcome.NO_CATALYST, "No news on Yahoo Finance or web search"),
        ("not set up", True, Outcome.NO_CATALYST, "No Yahoo news; web search not set up"),
        (
            "out of credits",
            True,
            Outcome.INCOMPLETE,
            "No Yahoo news, and web search out of credits",
        ),
        (
            "skipped: credit cap reached",
            True,
            Outcome.INCOMPLETE,
            "No Yahoo news, and web search skipped: credit cap reached",
        ),
        ("not set up", False, Outcome.INCOMPLETE, "News retrieval failed"),
    ],
)
def test_empty_evidence_labels(status, complete, outcome, problem):
    evidence = EvidenceSet(symbol="ACME", retrieved_at=NOW, complete=complete, web_search=status)
    provider = FakeProvider(answer())
    result = analyze(MOVE, evidence, provider)
    assert (result.outcome, result.problem) == (outcome, problem)
    assert provider.calls == 0


def test_pipeline_searches_only_stocks_without_yahoo_news(tmp_path):
    result = scan_result(row("BIG", 20.0), row("NONEWS", 12.0))
    scan_id = save_scan(result, tmp_path)
    search, post = searcher(tmp_path / "cache", ok())
    reply = json.dumps(answer(citations=["E1"], event_type="contract_partnership"))

    class Provider(FakeProvider):
        def complete(self, system, user, schema):
            return reply, {"output_tokens": 5}

    analyses = research_candidates(
        scan_id, result, Settings(), Provider(), directory=tmp_path, news=news, search=search
    )
    assert len(post.bodies) == 1 and "NONEWS" in post.bodies[0]["query"]
    assert [a.outcome for a in analyses] == [Outcome.DOCUMENTED_EVENT] * 2
    assert analyses[1].citations[0].url == "https://wire.example/acme-contract"


def test_pipeline_without_key_labels_not_set_up(tmp_path):
    result = scan_result(row("NONEWS", 12.0))
    scan_id = save_scan(result, tmp_path)
    analyses = research_candidates(
        scan_id, result, Settings(), FakeProvider(answer()), directory=tmp_path, news=news
    )
    assert analyses[0].problem == "No Yahoo news; web search not set up"


def test_zero_credit_cap_turns_web_search_off(tmp_path):
    search, post = searcher(tmp_path, ok(), cap=0)
    with pytest.raises(SearchError) as error:
        search.search("ACME", "Acme Corp", 24)
    assert error.value.status == SearchStatus.OFF and post.bodies == []
    evidence = EvidenceSet(symbol="ACME", retrieved_at=NOW, complete=True, web_search="off")
    result = analyze(MOVE, evidence, FakeProvider(answer()))
    assert result.outcome == Outcome.NO_CATALYST  # a setting, not a failure
    assert "web search is off" in result.problem


def test_web_search_is_skipped_long_after_the_scan(tmp_path, monkeypatch):
    # Firecrawl searches back from now, so hours later it would mix in news about the move.
    result = scan_result(row("NONEWS", 12.0))
    scan_id = save_scan(result, tmp_path)
    search, post = searcher(tmp_path / "cache", ok())
    monkeypatch.setattr(pipeline, "utcnow", lambda: NOW + timedelta(hours=2))
    analyses = research_candidates(
        scan_id, result, Settings(), FakeProvider(answer()), tmp_path, news=news, search=search
    )
    assert post.bodies == []
    assert analyses[0].outcome == Outcome.INCOMPLETE
