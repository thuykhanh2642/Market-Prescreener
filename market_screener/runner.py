"""Scans and write-ups that keep running while the user clicks around the app.

Streamlit stops a page's script whenever the user interacts with anything, so work
started inside the page would be cancelled silently. Jobs here run in one background
thread instead; pages only read their progress. One job runs at a time (one local
model). This is a single-user desktop app, so the job is shared across browser tabs.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

from market_screener import pipeline
from market_screener.evidence import EvidenceSet
from market_screener.scan import QuoteRow, ScanResult
from market_screener.settings import Settings
from market_screener.storage import scan_candidates, set_scan_research


@dataclass
class Job:
    id: int
    kind: str  # "scan" or "research"
    stage: str = "Starting…"
    scan_id: int | None = None
    done: int = 0
    total: int = 0
    finished: bool = False
    error: str | None = None
    note: str | None = None  # shown once the job ends, e.g. credits used
    recent: list[str] = field(default_factory=list)
    started: float = field(default_factory=time.monotonic)


_lock = threading.Lock()
_job: Job | None = None
_thread: threading.Thread | None = None
_counter = 0


def current() -> Job | None:
    return _job


def busy() -> bool:
    return _job is not None and not _job.finished


def wait(timeout: float = 30.0) -> None:
    """Block until the current job ends (used by tests)."""
    if _thread is not None:
        _thread.join(timeout)


def _start(kind: str, work) -> bool:
    global _job, _thread, _counter
    with _lock:
        if busy():
            return False
        _counter += 1
        job = Job(id=_counter, kind=kind)
        _job = job

        def target() -> None:
            try:
                work(job)
            except Exception:
                job.error = (
                    "The scan could not finish. Check your internet connection and try again."
                )
            finally:
                job.finished = True
                job.stage = "Failed" if job.error else "Done"

        _thread = threading.Thread(target=target, name=f"market-screener-{kind}", daemon=True)
        _thread.start()
        return True


def start_scan(settings: Settings, research: bool, firecrawl_key: str | None) -> bool:
    """Scan the market, then (optionally) write up the movers. False if a job is running."""

    def work(job: Job) -> None:
        job.stage = "Fetching quotes"

        def scanned(done: int, total: int) -> None:
            job.done, job.total = done, total

        result, scan_id, _ = pipeline.scan_and_save(settings, on_progress=scanned)
        job.scan_id = scan_id
        if not research:
            set_scan_research(scan_id, "off")
            return
        if not result.candidates:
            set_scan_research(scan_id, "complete")
            return
        _research(job, scan_id, result.candidates, settings, firecrawl_key)

    return _start("scan", work)


def needs_research(item: dict) -> bool:
    """A mover with no write-up yet, or whose research could not finish."""
    analysis = item["analysis"]
    return analysis is None or analysis.get("outcome") == "Research incomplete"


def start_research(scan_id: int, settings: Settings, firecrawl_key: str | None) -> bool:
    """Write up a saved scan's movers that have no write-up or an incomplete one."""

    def work(job: Job) -> None:
        job.scan_id = scan_id
        items = [item for item in scan_candidates(scan_id) if needs_research(item)]
        rows = [QuoteRow.model_validate(item["quote"]) for item in items]
        # News saved at scan time is written up as it was, not fetched again.
        saved = {
            item["quote"]["symbol"]: EvidenceSet.model_validate(item["evidence"])
            for item in items
            if item["evidence"]
        }
        if rows:
            _research(job, scan_id, rows, settings, firecrawl_key, saved)

    return _start("research", work)


def _research(
    job: Job,
    scan_id: int,
    rows: list[QuoteRow],
    settings: Settings,
    key: str | None,
    saved: dict[str, EvidenceSet] | None = None,
) -> None:
    job.stage, job.done, job.total = "Checking the model", 0, len(rows)
    provider, problem = pipeline.check_model(settings)
    search = pipeline.web_searcher(settings, key)
    candidates = ScanResult.model_construct(candidates=rows)
    if provider is None:
        # Save the morning's news anyway, so a later write-up uses what was known then.
        job.stage = "Saving news for later write-ups"
        pipeline.research_candidates(
            scan_id, candidates, settings, None, search=search, saved=saved
        )
        set_scan_research(scan_id, f"skipped: {problem}")
        job.note = f"Write-ups skipped: {problem}"
        return
    set_scan_research(scan_id, "running")
    job.stage = "Gathering news, then writing up movers"

    def researched(row, evidence, analysis) -> None:
        job.done += 1
        job.recent = ([f"{row.symbol}: {analysis.outcome.value}"] + job.recent)[:3]

    try:
        pipeline.research_candidates(
            scan_id,
            candidates,
            settings,
            provider,
            on_result=researched,
            search=search,
            saved=saved,
        )
    except Exception:
        set_scan_research(scan_id, "stopped")
        raise
    set_scan_research(scan_id, "complete")
    if search and search.credits_used:
        job.note = f"Web search used {search.credits_used} Firecrawl credits."
