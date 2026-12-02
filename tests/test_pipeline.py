import json
from datetime import UTC, datetime, timedelta

import pytest

from market_screener.analysis import Analysis, Outcome
from market_screener.evidence import EvidenceSet
from market_screener.pipeline import move_for, provider_for, research_candidates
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
    published = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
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
