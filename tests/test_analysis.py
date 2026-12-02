import json
from datetime import UTC, datetime, timedelta

import pytest

from market_screener.analysis import ModelAnswer, Move, Outcome, analyze, build_prompt
from market_screener.benchmark import pick_cases
from market_screener.evidence import EvidenceSet, gather_evidence
from market_screener.settings import Settings

NOW = datetime(2026, 12, 2, 13, 0, tzinfo=UTC)
MOVE = Move(
    symbol="ACME",
    name="Acme Corp",
    change_pct=12.5,
    price=11.25,
    previous_close=10.0,
    description="premarket gap",
)


def story(title, hours_ago, url=None, **extra):
    content = {
        "contentType": "STORY",
        "title": title,
        "summary": f"About {title}",
        "pubDate": (NOW - timedelta(hours=hours_ago)).isoformat().replace("+00:00", "Z"),
        "provider": {"displayName": "Wire"},
        "canonicalUrl": {"url": url or f"https://news.example/{title.replace(' ', '-')}"},
        "finance": {"stockTickers": [{"symbol": "ACME"}]},
        **extra,
    }
    return {"id": title, "content": content}


def evidence(*titles) -> EvidenceSet:
    raw = [story(title, i + 1) for i, title in enumerate(titles)]
    return gather_evidence("ACME", 24, fetch=lambda symbol, count: raw, now=NOW)


class FakeProvider:
    name, model = "Fake", "fake-1"

    def __init__(self, reply=None, error=None):
        self.reply, self.error, self.calls = reply, error, 0

    def complete(self, system, user, schema):
        self.calls += 1
        if self.error:
            raise self.error
        text = self.reply if isinstance(self.reply, str) else json.dumps(self.reply)
        return text, {"output_tokens": 42}


def answer(**overrides):
    base = {
        "outcome": "documented_event",
        "event_type": "earnings",
        "explanation": "Acme reported record quarterly revenue.",
        "citations": ["E1"],
        "uncertainty": "The report is documented; its effect on price is inferred.",
    }
    return {**base, **overrides}


def test_evidence_keeps_recent_unique_stories_newest_first():
    raw = [
        story("older", 5),
        story("newest", 1),
        story("duplicate", 2, url="https://news.example/newest"),
        story("too old", 30),
        story("future", -1),
        story("no link", 1, canonicalUrl={"url": "http://insecure.example"}),
        story("ad", 1, contentType="AD"),
        {"content": {"title": "broken date", "pubDate": "yesterday"}},
        "not a dict",
    ]
    result = gather_evidence("ACME", 24, fetch=lambda s, c: raw, now=NOW)
    assert result.complete
    assert [(item.id, item.title) for item in result.items] == [("E1", "newest"), ("E2", "older")]
    assert result.items[0].tickers == ["ACME"]


def test_failed_news_retrieval_is_not_empty_news():
    def fail(symbol, count):
        raise RuntimeError("token=secret")

    result = gather_evidence("ACME", 24, fetch=fail, now=NOW)
    assert not result.complete and result.items == []
    assert "secret" not in result.model_dump_json()


def test_documented_event_maps_citations_to_links():
    provider = FakeProvider(answer(citations=["E2", "E2"]))
    result = analyze(MOVE, evidence("guidance raised", "record revenue"), provider)
    assert result.outcome == Outcome.DOCUMENTED_EVENT
    assert [(c.id, c.url) for c in result.citations] == [
        ("E2", "https://news.example/record-revenue")
    ]
    assert result.output_tokens == 42 and result.model == "fake-1"


@pytest.mark.parametrize(
    "reply, problem",
    [
        (answer(citations=["E9"]), "Cited evidence that was not provided"),
        (answer(citations=["https://made.up/link"]), "Cited evidence that was not provided"),
        (answer(citations=[]), "Claimed an event without citations"),
        (
            answer(outcome="conflicting_evidence", citations=[]),
            "Claimed an event without citations",
        ),
        (answer(event_type="none"), "Claimed an event without a category"),
        (answer(outcome="caused_by_aliens"), "Invalid model output"),
        (answer(event_type="rumour"), "Invalid model output"),
        ("not json", "Invalid model output"),
        ({"outcome": "documented_event"}, "Invalid model output"),
    ],
)
def test_rule_breaking_answers_are_incomplete(reply, problem):
    result = analyze(MOVE, evidence("record revenue"), FakeProvider(reply))
    assert (result.outcome, result.problem) == (Outcome.INCOMPLETE, problem)
    assert result.citations == [] and result.summary == ""


def test_no_catalyst_answer_has_no_category():
    reply = answer(outcome="no_verified_catalyst", event_type="earnings", citations=[])
    result = analyze(MOVE, evidence("market wrap"), FakeProvider(reply))
    assert (result.outcome, result.category) == (Outcome.NO_CATALYST, "none")


def test_missing_or_failed_news_skips_the_model():
    provider = FakeProvider(answer())
    empty = analyze(MOVE, evidence(), provider)
    failed = analyze(MOVE, EvidenceSet(symbol="ACME", retrieved_at=NOW, complete=False), provider)
    assert (empty.outcome, empty.problem) == (Outcome.NO_CATALYST, "No news in the lookback window")
    assert (failed.outcome, failed.problem) == (Outcome.INCOMPLETE, "News retrieval failed")
    assert provider.calls == 0


def test_model_failure_is_incomplete():
    result = analyze(MOVE, evidence("record revenue"), FakeProvider(error=TimeoutError()))
    assert (result.outcome, result.problem) == (Outcome.INCOMPLETE, "Model unavailable")


def test_prompt_and_schema():
    prompt = build_prompt(MOVE, evidence("record revenue"))
    assert "[E1]" in prompt and "+12.50%" in prompt and "https://" not in prompt
    schema = ModelAnswer.model_json_schema()
    assert "none" in schema["properties"]["event_type"]["enum"]


def test_pick_cases_prefers_big_liquid_moves_and_calm_controls():
    def q(symbol, change, volume=1_000_000, price=20.0, kind="EQUITY"):
        return {
            "symbol": symbol,
            "quoteType": kind,
            "regularMarketChangePercent": change,
            "regularMarketPrice": price,
            "regularMarketPreviousClose": price / (1 + change / 100),
            "averageDailyVolume3Month": volume,
        }

    quotes = [
        q("UP", 30),
        q("DOWN", -40),
        q("THIN", 90, volume=10),
        q("PENNY", 80, price=0.5),
        q("FUND", 70, kind="ETF"),
        q("CALM", 0.1, volume=9_000_000),
        q("QUIET", -0.2),
        q("MILD", 2),
    ]
    movers, controls = pick_cases(quotes, Settings(), movers=2, controls=1)
    assert [m["symbol"] for m in movers] == ["DOWN", "UP"]
    assert [c["symbol"] for c in controls] == ["CALM"]


def test_schema_fields_sort_so_the_outcome_comes_after_the_evidence():
    # Ollama generates properties alphabetically; the outcome must follow the evidence.
    names = sorted(ModelAnswer.model_json_schema()["properties"])
    assert names.index("outcome") > names.index("citations")
    assert names.index("outcome") > names.index("explanation")
