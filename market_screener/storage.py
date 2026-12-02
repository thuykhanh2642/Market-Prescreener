from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from market_screener.analysis import Analysis
from market_screener.diagnostics import DataCheck
from market_screener.evidence import EvidenceSet
from market_screener.scan import ScanResult
from market_screener.settings import data_directory


def save_data_checks(checks: list[DataCheck], directory: Path | None = None) -> None:
    folder = directory or data_directory()
    folder.mkdir(parents=True, exist_ok=True)
    # sqlite3's context manager commits but does not close; closing() releases the file.
    with closing(sqlite3.connect(folder / "history.sqlite3")) as connection, connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS data_checks "
            "(id INTEGER PRIMARY KEY, checked_at TEXT NOT NULL, payload TEXT NOT NULL)"
        )
        connection.executemany(
            "INSERT INTO data_checks (checked_at, payload) VALUES (?, ?)",
            [(check.checked_at.isoformat(), check.model_dump_json()) for check in checks],
        )


SCAN_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS scans (id INTEGER PRIMARY KEY, started_at TEXT NOT NULL, "
    "finished_at TEXT NOT NULL, summary TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS candidates (id INTEGER PRIMARY KEY, "
    "scan_id INTEGER NOT NULL REFERENCES scans(id), rank INTEGER NOT NULL, "
    "symbol TEXT NOT NULL, quote TEXT NOT NULL, evidence TEXT, analysis TEXT, "
    "analyzed_at TEXT, UNIQUE (scan_id, symbol))",
)


def _scan_db(directory: Path | None) -> closing[sqlite3.Connection]:
    folder = directory or data_directory()
    folder.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(folder / "history.sqlite3")
    for statement in SCAN_SCHEMA:
        connection.execute(statement)
    return closing(connection)


def save_scan(result: ScanResult, directory: Path | None = None) -> int:
    """Save a scan's summary and ranked candidates; the full rows stay in the JSON file."""
    summary = result.model_dump(mode="json", exclude={"rows", "candidates"})
    with _scan_db(directory) as connection, connection:
        scan_id = connection.execute(
            "INSERT INTO scans (started_at, finished_at, summary) VALUES (?, ?, ?)",
            (result.started_at.isoformat(), result.finished_at.isoformat(), json.dumps(summary)),
        ).lastrowid
        connection.executemany(
            "INSERT INTO candidates (scan_id, rank, symbol, quote) VALUES (?, ?, ?, ?)",
            [
                (scan_id, rank, row.symbol, row.model_dump_json())
                for rank, row in enumerate(result.candidates, 1)
            ],
        )
    return scan_id


def save_research(
    scan_id: int, evidence: EvidenceSet, analysis: Analysis, directory: Path | None = None
) -> None:
    """Attach one candidate's evidence and write-up as soon as it is ready."""
    with _scan_db(directory) as connection, connection:
        updated = connection.execute(
            "UPDATE candidates SET evidence = ?, analysis = ?, analyzed_at = ? "
            "WHERE scan_id = ? AND symbol = ?",
            (
                evidence.model_dump_json(),
                analysis.model_dump_json(),
                analysis.analyzed_at.isoformat(),
                scan_id,
                analysis.symbol,
            ),
        ).rowcount
    if updated != 1:
        raise ValueError(f"No candidate {analysis.symbol} in scan {scan_id}")


def scan_candidates(scan_id: int, directory: Path | None = None) -> list[dict]:
    with _scan_db(directory) as connection:
        rows = connection.execute(
            "SELECT rank, quote, evidence, analysis FROM candidates "
            "WHERE scan_id = ? ORDER BY rank",
            (scan_id,),
        ).fetchall()
    return [
        {
            "rank": rank,
            "quote": json.loads(quote),
            "evidence": json.loads(evidence) if evidence else None,
            "analysis": json.loads(analysis) if analysis else None,
        }
        for rank, quote, evidence, analysis in rows
    ]


def recent_data_checks(directory: Path | None = None) -> list[dict]:
    path = (directory or data_directory()) / "history.sqlite3"
    if not path.exists():
        return []
    with closing(sqlite3.connect(path)) as connection:
        rows = connection.execute(
            "SELECT payload FROM data_checks ORDER BY id DESC LIMIT 100"
        ).fetchall()
    return [json.loads(row[0]) for row in rows]
