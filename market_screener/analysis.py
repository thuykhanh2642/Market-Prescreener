"""Catalyst write-ups from supplied evidence, checked by code rather than trusted.

The model may only cite evidence by id (E1, E2, ...). Code maps ids to links, so the
model never writes a URL. Anything that breaks a rule becomes "Research incomplete".
"""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal, Protocol

import httpx
from pydantic import BaseModel, Field, ValidationError

from market_screener.evidence import EvidenceSet
from market_screener.websearch import SEARCH_FAILURES, SearchStatus


class Outcome(StrEnum):
    DOCUMENTED_EVENT = "Documented event"
    NO_CATALYST = "No verified catalyst found"
    CONFLICTING = "Conflicting evidence"
    INCOMPLETE = "Research incomplete"


CATEGORIES = (
    "earnings",
    "guidance",
    "regulatory",
    "merger_acquisition",
    "offering_financing",
    "analyst_action",
    "contract_partnership",
    "product",
    "legal",
    "management_change",
    "sector_macro",
    "other",
    "none",
)


class ModelAnswer(BaseModel):
    """The only shape the model may return.

    Field names matter: Ollama generates schema properties in alphabetical order, and
    the model decides better when it picks evidence and describes the event before it
    commits to an outcome. Keep the names sorting as citations, event_type,
    explanation, outcome, uncertainty.
    """

    citations: list[str] = Field(max_length=10)
    event_type: Literal[CATEGORIES]  # type: ignore[valid-type]
    explanation: str = Field(max_length=400)
    outcome: Literal["documented_event", "no_verified_catalyst", "conflicting_evidence"]
    uncertainty: str = Field(max_length=300)


MODEL_OUTCOMES = {
    "documented_event": Outcome.DOCUMENTED_EVENT,
    "no_verified_catalyst": Outcome.NO_CATALYST,
    "conflicting_evidence": Outcome.CONFLICTING,
}


class Citation(BaseModel):
    id: str
    title: str
    url: str


class Move(BaseModel):
    symbol: str
    name: str
    change_pct: float
    price: float
    previous_close: float
    description: str  # e.g. "premarket gap as of 08:02 ET"


class Analysis(BaseModel):
    symbol: str
    outcome: Outcome
    category: str = "none"
    summary: str = ""
    uncertainty: str = ""
    citations: list[Citation] = []
    problem: str | None = None  # why research is incomplete, or how it was decided
    provider: str | None = None
    model: str | None = None
    seconds: float | None = None
    output_tokens: int | None = None
    analyzed_at: datetime


class Provider(Protocol):
    name: str
    model: str

    def complete(self, system: str, user: str, schema: dict) -> tuple[str, dict]: ...


class OllamaProvider:
    name = "Ollama"

    def __init__(self, model: str, base_url: str, timeout: float = 300) -> None:
        self.model, self.base_url, self.timeout = model, base_url, timeout

    def complete(self, system: str, user: str, schema: dict) -> tuple[str, dict]:
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "format": schema,
            "think": False,
            "stream": False,
            "options": {"temperature": 0, "num_ctx": 8192},
        }
        # Settings only accept loopback Ollama addresses; ignore proxy variables.
        with httpx.Client(timeout=self.timeout, trust_env=False) as client:
            response = client.post(f"{self.base_url}/api/chat", json=body)
            response.raise_for_status()
            payload = response.json()
        return payload["message"]["content"], {"output_tokens": payload.get("eval_count")}


SYSTEM_PROMPT = """You research why a stock is moving, using ONLY the numbered evidence given.

Rules:
- Never use outside knowledge. If the evidence does not say it, you do not know it.
- outcome "documented_event": the evidence documents a specific, recent event at this \
company (for example earnings, guidance, a deal, financing, an approval or patent, a \
contract, a leadership change, a lawsuit, an analyst action) or in its sector. The \
evidence does NOT need to say the event caused the move: articles rarely do. If such \
an event is documented, choose this outcome and put any doubt about the link in \
"uncertainty". Cite every item you rely on.
- outcome "conflicting_evidence": the evidence items disagree with each other, such \
as contradictory accounts of the same event. It is never about the size or direction \
of the price move. Cite the conflicting items.
- outcome "no_verified_catalyst": the evidence documents no specific recent event at \
this company or its sector. Only general commentary, lists of active or moving stocks, \
price-only articles ("shares are up today"), and stories about other companies. Use \
event_type "none".
- citations: first, the evidence ids you rely on, exactly as given (for example \
"E2"). Never invent ids.
- event_type: the kind of event documented, or "none". Pick it by what the company \
did or what happened to it, not by the reasons given for it:
  earnings: results for a reported period. guidance: forecasts and outlook changes.
  regulatory: approvals, patents, licences and regulator actions.
  merger_acquisition: deals to buy, sell or merge businesses.
  offering_financing: share or debt offerings, loans, other fundraising.
  analyst_action: only analyst ratings and price targets, never fund buying or selling.
  contract_partnership: contracts, customers, partnerships.
  product: launches, trial results, product news.
  legal: lawsuits, settlements, investigations.
  management_change: only executive or board appointments and departures.
  sector_macro: events affecting the whole sector or market.
  other: any other company event, such as plant closures, layoffs, restructuring, \
write-offs, buybacks and dividends.
- explanation: at most two short sentences, stating the event as the evidence states it.
- uncertainty: one short sentence. The evidence shows that an event happened; that it \
caused the move is an interpretation, so say how direct the link is. If an item itself \
ties the move to the event (for example "stock doubles as co-founder takes over"), say \
the evidence links them directly.
Return JSON only."""


def build_prompt(move: Move, evidence: EvidenceSet) -> str:
    lines = [
        f"Stock: {move.symbol} ({move.name})",
        f"Move: {move.change_pct:+.2f}% ({move.description}), "
        f"price {move.price:.2f} vs previous close {move.previous_close:.2f}",
        "",
        "Evidence:",
    ]
    for item in evidence.items:
        if item.published_at:
            when = f"{item.published_at:%Y-%m-%d %H:%M} UTC"
        else:
            when = item.date_text or "date not given"
        lines.append(f"[{item.id}] {when} | {item.publisher} | {item.title}")
        if item.summary:
            lines.append(f"     {item.summary}")
        if item.tickers:
            lines.append(f"     Tickers mentioned: {', '.join(item.tickers[:8])}")
    return "\n".join(lines)


def analyze(move: Move, evidence: EvidenceSet, provider: Provider) -> Analysis:
    def result(outcome: Outcome, problem: str, **extra) -> Analysis:
        return Analysis(
            symbol=move.symbol,
            outcome=outcome,
            problem=problem,
            analyzed_at=datetime.now(UTC),
            **extra,
        )

    if not evidence.items:
        search = evidence.web_search
        if evidence.late:
            return result(
                Outcome.INCOMPLETE,
                "No news found, but it was fetched over an hour after the scan; "
                "that morning's news may no longer be listed",
            )
        if search in {status.value for status in SEARCH_FAILURES}:
            return result(Outcome.INCOMPLETE, f"No Yahoo news, and web search {search}")
        if not evidence.complete:
            return result(Outcome.INCOMPLETE, "News retrieval failed")
        if search == SearchStatus.SEARCHED:
            return result(Outcome.NO_CATALYST, "No news on Yahoo Finance or web search")
        if search == SearchStatus.NOT_SET_UP:
            return result(Outcome.NO_CATALYST, "No Yahoo news; web search not set up")
        if search == SearchStatus.OFF:
            return result(
                Outcome.NO_CATALYST,
                "No Yahoo news; web search is off (Firecrawl credits per scan is 0)",
            )
        return result(Outcome.NO_CATALYST, "No news in the lookback window")

    meta = {"provider": provider.name, "model": provider.model}
    began = time.monotonic()
    try:
        text, stats = provider.complete(
            SYSTEM_PROMPT, build_prompt(move, evidence), ModelAnswer.model_json_schema()
        )
    except Exception:
        return result(Outcome.INCOMPLETE, "Model unavailable", **meta)
    meta.update(
        seconds=round(time.monotonic() - began, 2), output_tokens=stats.get("output_tokens")
    )
    try:
        answer = ModelAnswer.model_validate(json.loads(text))
    except (ValueError, ValidationError):
        return result(Outcome.INCOMPLETE, "Invalid model output", **meta)

    by_id = {item.id: item for item in evidence.items}
    cited = list(dict.fromkeys(answer.citations))
    if any(item not in by_id for item in cited):
        return result(Outcome.INCOMPLETE, "Cited evidence that was not provided", **meta)
    outcome = MODEL_OUTCOMES[answer.outcome]
    if outcome != Outcome.NO_CATALYST and not cited:
        return result(Outcome.INCOMPLETE, "Claimed an event without citations", **meta)
    if outcome == Outcome.DOCUMENTED_EVENT and answer.event_type == "none":
        return result(Outcome.INCOMPLETE, "Claimed an event without a category", **meta)
    return Analysis(
        symbol=move.symbol,
        outcome=outcome,
        category="none" if outcome == Outcome.NO_CATALYST else answer.event_type,
        summary=answer.explanation.strip(),
        uncertainty=answer.uncertainty.strip(),
        citations=[
            Citation(id=item, title=by_id[item].title, url=by_id[item].url) for item in cited
        ],
        analyzed_at=datetime.now(UTC),
        **meta,
    )
