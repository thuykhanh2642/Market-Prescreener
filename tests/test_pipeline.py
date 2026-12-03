import json
from datetime import UTC, datetime, timedelta

import pytest

from market_screener import pipeline
from market_screener.analysis import Analysis, Outcome
from market_screener.evidence import EvidenceSet
from market_screener.pipeline import move_for, provider_for, research_candidates, reusable
from market_screener.scan import QuoteRow, ScanResult, Status
from market_screener.settings import Provider, Settings
from market_screener.storage import save_research, save_scan, scan_candidates

NOW = datetime(2026, 12, 2, 13, 0, tzinfo=UTC)  # 08:00 New York


def row(symbol: str, gap: float) -> QuoteRow:
    return QuoteRow(
        symbol=symbol,
        name=f"{symbol} Inc.",
        exchange="Nasdaq",
        status=Status.FRESH,
        quote_type="EQUITY",
        previous_close=10.0,
        premarket_price=10.0 * (1 + gap / 100),
        premarket_time=NOW - timedelta(minutes=1),
        gap_pct=gap,
        average_volume=1_000_000,
    )


def scan_result(*rows: QuoteRow) -> ScanResult:
    return ScanResult(
        started_at=NOW,
        finished_at=NOW,
        seconds=1.2,
        universe_size=5000,
        batch_size=150,
        batches=34,
        failed_batches=0,
        batch_seconds_max=0.4,
        market_states={"PRE": 5000},
        status_counts={"Fresh": len(rows)},
        filtered_out={},
        candidates=list(rows),
        rows=list(rows),
    )


class FakeProvider:
    name, model = "Fake", "fake-1"

    def complete(self, system, user, schema):
        reply = {
            "citations": ["E1"],
            "event_type": "earnings",
            "explanation": "Reported results.",
            "outcome": "documented_event",
            "uncertainty": "Link to the move is inferred.",
        }
        return json.dumps(reply), {"output_tokens": 10}


def news(symbol, count):
    if symbol == "NONEWS":
        return []
    published = (NOW - timedelta(hours=1)).isoformat()
    return [
        {
            "content": {
                "contentType": "STORY",
                "title": f"{symbol} reports results",
                "pubDate": published,
                "canonicalUrl": {"url": f"https://news.example/{symbol}"},
            }
        }
    ]


def test_scan_and_research_are_saved_progressively(tmp_path):
    result = scan_result(row("BIG", -20.0), row("NONEWS", 12.0))
    scan_id = save_scan(result, tmp_path)
    saved = scan_candidates(scan_id, tmp_path)
    assert [(item["rank"], item["analysis"]) for item in saved] == [(1, None), (2, None)]

    seen = []
    analyses = research_candidates(
        scan_id,
        result,
        Settings(),
        FakeProvider(),
        directory=tmp_path,
        news=news,
        on_result=lambda quote, evidence, analysis: seen.append(quote.symbol),
    )
    assert seen == ["BIG", "NONEWS"]
    assert [a.outcome for a in analyses] == [Outcome.DOCUMENTED_EVENT, Outcome.NO_CATALYST]
    saved = scan_candidates(scan_id, tmp_path)
    assert saved[0]["quote"]["symbol"] == "BIG"
    assert saved[0]["analysis"]["citations"][0]["url"] == "https://news.example/BIG"
    assert saved[1]["analysis"]["problem"] == "No Yahoo news; web search not set up"
    assert saved[1]["evidence"]["complete"] is True


def test_research_for_unknown_candidate_is_rejected(tmp_path):
    scan_id = save_scan(scan_result(row("BIG", 9.0)), tmp_path)
    analysis = Analysis(symbol="OTHER", outcome=Outcome.INCOMPLETE, analyzed_at=NOW)
    evidence = EvidenceSet(symbol="OTHER", retrieved_at=NOW, complete=False)
    with pytest.raises(ValueError, match="No candidate OTHER"):
        save_research(scan_id, evidence, analysis, tmp_path)


def test_move_describes_premarket_time_in_new_york():
    move = move_for(row("BIG", 15.0))
    assert move.description == "premarket gap, price as of 07:59 ET"
    assert move.change_pct == 15.0 and move.previous_close == 10.0


def test_provider_choice():
    assert provider_for(Settings(), "custom:latest").model == "custom:latest"
    assert provider_for(Settings(model="qwen3.5:9b")).model == "qwen3.5:9b"
    with pytest.raises(ValueError, match="Ollama only"):
        provider_for(Settings(provider=Provider.ANTHROPIC, model="claude-sonnet-5-5"))


def test_without_a_model_the_news_is_still_saved(tmp_path):
    result = scan_result(row("BIG", -20.0), row("NONEWS", 12.0))
    scan_id = save_scan(result, tmp_path)
    assert research_candidates(scan_id, result, Settings(), None, tmp_path, news=news) == []
    saved = scan_candidates(scan_id, tmp_path)
    assert [item["analysis"] for item in saved] == [None, None]
    assert saved[0]["evidence"]["items"][0]["url"] == "https://news.example/BIG"
    assert saved[0]["evidence"]["as_of"] == row("BIG", 1).premarket_time.isoformat().replace(
        "+00:00", "Z"
    )
    assert saved[1]["evidence"]["web_search"] == "not set up"


def test_a_later_write_up_uses_the_news_saved_at_scan_time(tmp_path, monkeypatch):
    result = scan_result(row("BIG", -20.0))
    scan_id = save_scan(result, tmp_path)
    research_candidates(scan_id, result, Settings(), None, tmp_path, news=news)
    saved = {"BIG": EvidenceSet.model_validate(scan_candidates(scan_id, tmp_path)[0]["evidence"])}

    def no_fetching(symbol, count):
        raise AssertionError("saved news must not be fetched again")

    monkeypatch.setattr(pipeline, "utcnow", lambda: NOW + timedelta(days=2))
    analyses = research_candidates(
        scan_id, result, Settings(), FakeProvider(), tmp_path, news=no_fetching, saved=saved
    )
    assert analyses[0].outcome == Outcome.DOCUMENTED_EVENT
    assert analyses[0].citations[0].url == "https://news.example/BIG"


def test_news_fetched_late_keeps_only_what_was_published_by_the_scan(tmp_path, monkeypatch):
    def morning_and_after(symbol, count):
        stories = [("before the scan", -1), ("after the move", 2)]
        return [
            {
                "content": {
                    "contentType": "STORY",
                    "title": f"{symbol} {title}",
                    "pubDate": (NOW + timedelta(hours=hours)).isoformat(),
                    "canonicalUrl": {"url": f"https://news.example/{hours}"},
                }
            }
            for title, hours in stories
        ]

    result = scan_result(row("BIG", -20.0))
    scan_id = save_scan(result, tmp_path)
    monkeypatch.setattr(pipeline, "utcnow", lambda: NOW + timedelta(hours=5))
    research_candidates(scan_id, result, Settings(), None, tmp_path, news=morning_and_after)
    evidence = EvidenceSet.model_validate(scan_candidates(scan_id, tmp_path)[0]["evidence"])
    assert [item.title for item in evidence.items] == ["BIG before the scan"]
    assert evidence.late


def test_late_news_with_no_items_is_incomplete_not_no_catalyst(tmp_path, monkeypatch):
    result = scan_result(row("NONEWS", 12.0))
    scan_id = save_scan(result, tmp_path)
    monkeypatch.setattr(pipeline, "utcnow", lambda: NOW + timedelta(hours=3))
    analyses = research_candidates(scan_id, result, Settings(), FakeProvider(), tmp_path, news=news)
    assert analyses[0].outcome == Outcome.INCOMPLETE
    assert "over an hour after the scan" in analyses[0].problem


def test_reusable_saved_news():
    def evidence(**fields):
        return EvidenceSet(symbol="BIG", retrieved_at=NOW, **fields)

    item = {"id": "E1", "title": "t", "url": "https://news.example/x"}
    assert not reusable(None)
    assert not reusable(evidence(complete=False))
    assert reusable(evidence(complete=True, items=[item]))
    assert reusable(evidence(complete=True, web_search="not set up"))
    assert not reusable(evidence(complete=True, web_search="rate limited"))
