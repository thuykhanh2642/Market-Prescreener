"""Research the candidates from a scan: news first, then one write-up per stock.

News for all candidates is fetched in parallel; write-ups run one at a time in rank
order (one local GPU). Each result is saved and reported as soon as it is ready, so
numbers are available first and explanations fill in progressively.
"""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from market_screener.analysis import Analysis, Move, OllamaProvider, Provider, analyze
from market_screener.diagnostics import NEW_YORK
from market_screener.evidence import EvidenceSet, NewsFetcher, fetch_yahoo_news, gather_evidence
from market_screener.scan import QuoteRow, ScanResult
from market_screener.settings import Provider as ProviderChoice
from market_screener.settings import Settings
from market_screener.storage import save_research

ResultCallback = Callable[[QuoteRow, EvidenceSet, Analysis], None]


def provider_for(settings: Settings, model: str | None = None) -> Provider:
    if settings.provider != ProviderChoice.OLLAMA:
        raise ValueError("Write-ups currently support Ollama only.")
    return OllamaProvider(model or settings.model, settings.ollama_url)


def move_for(row: QuoteRow) -> Move:
    as_of = row.premarket_time.astimezone(NEW_YORK)
    return Move(
        symbol=row.symbol,
        name=row.name,
        change_pct=row.gap_pct,
        price=row.premarket_price,
        previous_close=row.previous_close,
        description=f"premarket gap, price as of {as_of:%H:%M} ET",
    )


def research_candidates(
    scan_id: int,
    result: ScanResult,
    settings: Settings,
    provider: Provider,
    directory: Path | None = None,
    news: NewsFetcher = fetch_yahoo_news,
    on_result: ResultCallback | None = None,
) -> list[Analysis]:
    def evidence_for(row: QuoteRow) -> EvidenceSet:
        return gather_evidence(row.symbol, settings.news_lookback_hours, fetch=news)

    analyses = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        # map yields in rank order as each news fetch completes.
        for row, evidence in zip(
            result.candidates, pool.map(evidence_for, result.candidates), strict=True
        ):
            analysis = analyze(move_for(row), evidence, provider)
            save_research(scan_id, evidence, analysis, directory)
            analyses.append(analysis)
            if on_result:
                on_result(row, evidence, analysis)
    return analyses
