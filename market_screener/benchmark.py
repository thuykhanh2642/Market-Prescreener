"""Benchmark local catalyst write-ups on saved real cases.

    python -m market_screener.benchmark collect            # save today's cases
    python -m market_screener.benchmark run --model NAME   # time a model on them

Cases are the last session's biggest movers plus calm, heavily traded controls.
Controls check that the model does not invent stories for stocks that barely moved;
a documented event is still a fair answer for them. Cases and results are saved
under benchmark/ in the data folder, so every model sees identical evidence.
Correctness needs a human review of the saved results.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel

from market_screener.analysis import Analysis, Move, OllamaProvider, Outcome, analyze
from market_screener.evidence import EvidenceSet, gather_evidence
from market_screener.scan import fetch_yahoo_quotes
from market_screener.settings import Settings, data_directory, load_settings
from market_screener.universe import load_universe


class Case(BaseModel):
    kind: str  # "mover" or "control"
    move: Move
    evidence: EvidenceSet


def _folder() -> Path:
    folder = data_directory() / "benchmark"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def pick_cases(quotes: list[dict], settings: Settings, movers: int, controls: int):
    usable = []
    for quote in quotes:
        change = quote.get("regularMarketChangePercent")
        price = quote.get("regularMarketPrice")
        close = quote.get("regularMarketPreviousClose")
        volume = quote.get("averageDailyVolume3Month") or 0
        if (
            quote.get("quoteType") == "EQUITY"
            and all(isinstance(v, int | float) and v > 0 for v in (price, close))
            and isinstance(change, int | float)
            and price >= settings.minimum_price
            and volume >= settings.minimum_average_volume
        ):
            usable.append(quote)
    top = sorted(usable, key=lambda q: abs(q["regularMarketChangePercent"]), reverse=True)
    calm = [q for q in usable if abs(q["regularMarketChangePercent"]) < 0.5]
    calm.sort(key=lambda q: q["averageDailyVolume3Month"], reverse=True)
    return top[:movers], calm[:controls]


def collect(movers: int, controls: int) -> Path:
    settings = load_settings()
    listings = load_universe()
    names = {item.symbol: item.name for item in listings}
    symbols = [item.symbol for item in listings]
    quotes = []
    for start in range(0, len(symbols), 150):
        quotes += fetch_yahoo_quotes(symbols[start : start + 150])
    top, calm = pick_cases(quotes, settings, movers, controls)
    cases = []
    for kind, group in (("mover", top), ("control", calm)):
        for quote in group:
            symbol = quote["symbol"]
            move = Move(
                symbol=symbol,
                name=names.get(symbol, symbol),
                change_pct=quote["regularMarketChangePercent"],
                price=quote["regularMarketPrice"],
                previous_close=quote["regularMarketPreviousClose"],
                description="last regular session",
            )
            evidence = gather_evidence(symbol, settings.news_lookback_hours)
            cases.append(Case(kind=kind, move=move, evidence=evidence))
            print(
                f"  {kind:<7} {symbol:<6} {move.change_pct:+7.2f}%  "
                f"{len(evidence.items)} news items"
            )
    path = _folder() / f"cases-{datetime.now(UTC):%Y%m%d-%H%M%S}.json"
    path.write_text(json.dumps([case.model_dump(mode="json") for case in cases], indent=2))
    return path


def latest_cases() -> Path:
    found = sorted(_folder().glob("cases-*.json"))
    if not found:
        raise SystemExit("No saved cases. Run: python -m market_screener.benchmark collect")
    return found[-1]


def run(model: str, cases_path: Path) -> Path:
    settings = load_settings()
    cases = [Case.model_validate(item) for item in json.loads(cases_path.read_text())]
    provider = OllamaProvider(model, settings.ollama_url)
    print(f"Model {model}, {len(cases)} cases from {cases_path.name}")
    warm = analyze(cases[0].move, cases[0].evidence, provider)  # loads the model; not timed
    if warm.problem == "Model unavailable":
        raise SystemExit("Could not reach the model. Is Ollama running and the name right?")
    results: list[tuple[Case, Analysis]] = []
    for case in cases:
        analysis = analyze(case.move, case.evidence, provider)
        results.append((case, analysis))
        cited = ",".join(c.id for c in analysis.citations) or "-"
        seconds = f"{analysis.seconds:5.1f}s" if analysis.seconds is not None else "  n/a "
        print(
            f"\n{case.kind:<7} {case.move.symbol:<6} {case.move.change_pct:+7.2f}%  "
            f"{len(case.evidence.items):>2} news  {seconds}  {analysis.outcome.value}"
            f" [{analysis.category}] cites {cited}"
        )
        if analysis.summary:
            print(f"        {analysis.summary}")
        if analysis.problem:
            print(f"        ({analysis.problem})")

    timed = [a.seconds for _, a in results if a.seconds is not None]
    incomplete = Counter(a.problem for _, a in results if a.outcome == Outcome.INCOMPLETE)
    controls = [a for c, a in results if c.kind == "control"]
    print("\nSummary")
    print(f"  Outcomes: {dict(Counter(a.outcome.value for _, a in results))}")
    print(f"  Incomplete reasons: {dict(incomplete) or 'none'}")
    print(f"  Control outcomes: {dict(Counter(a.outcome.value for a in controls))}")
    if timed:
        print(
            f"  Model time per stock: median {statistics.median(timed):.1f}s, "
            f"max {max(timed):.1f}s; 20 stocks one at a time = "
            f"~{statistics.median(timed) * 20 / 60:.1f} min"
        )
    out = (
        _folder() / f"results-{model.replace(':', '_').replace('/', '_')}-"
        f"{datetime.now(UTC):%Y%m%d-%H%M%S}.json"
    )
    out.write_text(
        json.dumps(
            [
                {
                    "kind": c.kind,
                    "move": c.move.model_dump(mode="json"),
                    "analysis": a.model_dump(mode="json"),
                }
                for c, a in results
            ],
            indent=2,
        )
    )
    print(f"  Saved: {out}")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    collect_cmd = sub.add_parser("collect", help="Save real cases from the last session")
    collect_cmd.add_argument("--movers", type=int, default=8)
    collect_cmd.add_argument("--controls", type=int, default=3)
    run_cmd = sub.add_parser("run", help="Run a model on saved cases")
    run_cmd.add_argument("--model", required=True)
    run_cmd.add_argument("--cases", type=Path, help="Cases file (default: newest)")
    args = parser.parse_args(argv)
    if args.command == "collect":
        print(f"Saved: {collect(args.movers, args.controls)}")
    else:
        run(args.model, args.cases or latest_cases())
    return 0


if __name__ == "__main__":
    sys.exit(main())
