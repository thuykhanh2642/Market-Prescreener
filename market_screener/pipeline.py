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
from market_screener.credentials import CredentialError, saved_key
from market_screener.diagnostics import NEW_YORK, local_models
from market_screener.evidence import (
    EvidenceSet,
    NewsFetcher,
    add_web_results,
    fetch_yahoo_news,
    gather_evidence,
)
from market_screener.scan import QuoteRow, ScanResult, run_scan
from market_screener.settings import Provider as ProviderChoice
from market_screener.settings import Settings
from market_screener.storage import save_research, save_scan, scan_json_path
from market_screener.universe import load_universe
from market_screener.websearch import (
    FirecrawlSearch,
    SearchError,
    SearchStatus,
    parse_search_items,
)

ResultCallback = Callable[[QuoteRow, EvidenceSet, Analysis], None]


def provider_for(settings: Settings, model: str | None = None) -> Provider:
    if settings.provider != ProviderChoice.OLLAMA:
        raise ValueError("Write-ups currently support Ollama only.")
    return OllamaProvider(model or settings.model, settings.ollama_url)


def check_model(settings: Settings, model: str | None = None) -> tuple[Provider | None, str]:
    """The provider if its model is ready, otherwise None and a reason to show the user."""
    try:
        provider = provider_for(settings, model)
    except ValueError as exc:
        return None, str(exc)
    try:
        installed = local_models(settings)
    except Exception:
        return None, "Could not reach Ollama. Start Ollama and try again."
    if provider.model not in installed:
        names = ", ".join(installed) or "none"
        return None, f"Model {provider.model!r} is not installed in Ollama. Installed: {names}."
    return provider, ""


def web_searcher(settings: Settings, session_key: str | None = None) -> FirecrawlSearch | None:
    """Firecrawl search with a key for this session or the saved key, else None."""
    key = session_key
    if not key:
        try:
            key = saved_key("Firecrawl")
        except CredentialError:
            key = None
    return FirecrawlSearch(key, settings.web_search_max_credits) if key else None


def scan_and_save(
    settings: Settings,
    batch_size: int = 150,
    workers: int = 4,
    on_progress: Callable[[int, int], None] | None = None,
    output: Path | None = None,
) -> tuple[ScanResult, int, Path]:
    """Scan the universe, save the full JSON and the history row; return both locations."""
    listings = load_universe()
    result = run_scan(
        listings, settings, batch_size=batch_size, workers=workers, on_progress=on_progress
    )
    path = output or scan_json_path(result.started_at)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(result.model_dump_json(indent=2), "utf-8")
    return result, save_scan(result), path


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
    search: FirecrawlSearch | None = None,
) -> list[Analysis]:
    def evidence_for(row: QuoteRow) -> EvidenceSet:
        return gather_evidence(row.symbol, settings.news_lookback_hours, fetch=news)

    def with_web_search(row: QuoteRow, evidence: EvidenceSet) -> EvidenceSet:
        """Search the web only when Yahoo had nothing; runs in rank order for the cap."""
        if evidence.items:
            return evidence
        if search is None:
            return evidence.model_copy(update={"web_search": SearchStatus.NOT_SET_UP.value})
        before = search.credits_used
        try:
            raw = search.search(row.symbol, row.name, settings.news_lookback_hours)
            items, status = parse_search_items(raw), SearchStatus.SEARCHED
        except SearchError as exc:
            items, status = [], exc.status
        updated = add_web_results(evidence, items, status.value)
        return updated.model_copy(update={"web_credits": search.credits_used - before})

    analyses = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        # map yields in rank order as each news fetch completes.
        for row, evidence in zip(
            result.candidates, pool.map(evidence_for, result.candidates), strict=True
        ):
            evidence = with_web_search(row, evidence)
            analysis = analyze(move_for(row), evidence, provider)
            save_research(scan_id, evidence, analysis, directory)
            analyses.append(analysis)
            if on_result:
                on_result(row, evidence, analysis)
    return analyses
