"""Research the candidates from a scan: news first, then one write-up per stock.

News for all candidates is gathered and saved right after the scan, even when no model
is available, so the record of what was known that morning never depends on when the
write-ups run. Write-ups then run one at a time in rank order (one local GPU), each
saved and reported as soon as it is ready.
"""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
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
from market_screener.storage import save_evidence, save_research, save_scan, scan_json_path
from market_screener.universe import load_universe
from market_screener.websearch import (
    SEARCH_FAILURES,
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


def utcnow() -> datetime:
    return datetime.now(UTC)


def reusable(evidence: EvidenceSet | None) -> bool:
    """Saved news that a later write-up can use as it is, without fetching again."""
    if evidence is None or not evidence.complete:
        return False
    failed = {status.value for status in SEARCH_FAILURES}
    return bool(evidence.items) or evidence.web_search not in failed


def collect_evidence(
    scan_id: int,
    rows: list[QuoteRow],
    settings: Settings,
    directory: Path | None = None,
    news: NewsFetcher = fetch_yahoo_news,
    search: FirecrawlSearch | None = None,
    saved: dict[str, EvidenceSet] | None = None,
) -> list[EvidenceSet]:
    """Each candidate's news as of its scan, in rank order, saved as soon as gathered.

    Saved news is reused. News fetched again is held to the window ending at the
    scan's price time, and a web search long after the scan is skipped.
    """
    saved = saved or {}
    now = utcnow()

    def yahoo(row: QuoteRow) -> EvidenceSet:
        if reusable(saved.get(row.symbol)):
            return saved[row.symbol]
        return gather_evidence(
            row.symbol, settings.news_lookback_hours, fetch=news, now=now, as_of=row.premarket_time
        )

    def with_web_search(row: QuoteRow, evidence: EvidenceSet) -> EvidenceSet:
        """Search the web only when Yahoo had nothing; runs in rank order for the cap."""
        if evidence.items:
            return evidence
        if search is None:
            return evidence.model_copy(update={"web_search": SearchStatus.NOT_SET_UP.value})
        if evidence.late:
            return evidence.model_copy(update={"web_search": SearchStatus.LATE.value})
        before = search.credits_used
        try:
            raw = search.search(row.symbol, row.name, settings.news_lookback_hours)
            items, status = parse_search_items(raw), SearchStatus.SEARCHED
        except SearchError as exc:
            items, status = [], exc.status
        updated = add_web_results(evidence, items, status.value)
        return updated.model_copy(update={"web_credits": search.credits_used - before})

    with ThreadPoolExecutor(max_workers=4) as pool:
        fetched = list(pool.map(yahoo, rows))
    collected = []
    for row, evidence in zip(rows, fetched, strict=True):
        if evidence is not saved.get(row.symbol):
            evidence = with_web_search(row, evidence)
            save_evidence(scan_id, row.symbol, evidence, directory)
        collected.append(evidence)
    return collected


def research_candidates(
    scan_id: int,
    result: ScanResult,
    settings: Settings,
    provider: Provider | None,
    directory: Path | None = None,
    news: NewsFetcher = fetch_yahoo_news,
    on_result: ResultCallback | None = None,
    search: FirecrawlSearch | None = None,
    saved: dict[str, EvidenceSet] | None = None,
) -> list[Analysis]:
    """Gather and save every candidate's news, then write each up if there is a model.

    With no provider, only the news is saved, for a write-up later.
    """
    evidence_sets = collect_evidence(
        scan_id, result.candidates, settings, directory, news, search, saved
    )
    if provider is None:
        return []
    analyses = []
    for row, evidence in zip(result.candidates, evidence_sets, strict=True):
        analysis = analyze(move_for(row), evidence, provider)
        save_research(scan_id, evidence, analysis, directory)
        analyses.append(analysis)
        if on_result:
            on_result(row, evidence, analysis)
    return analyses
