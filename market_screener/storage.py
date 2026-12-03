"""Local history in history.sqlite3, plus the full scan JSON files under scans/."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from market_screener.analysis import Analysis
from market_screener.diagnostics import DataCheck
from market_screener.evidence import EvidenceSet
from market_screener.scan import ScanResult
from market_screener.settings import data_directory

SCHEMA = (
    "CREATE TABLE IF NOT EXISTS data_checks "
    "(id INTEGER PRIMARY KEY, checked_at TEXT NOT NULL, payload TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS scans (id INTEGER PRIMARY KEY, started_at TEXT NOT NULL, "
    "finished_at TEXT NOT NULL, summary TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS candidates (id INTEGER PRIMARY KEY, "
    "scan_id INTEGER NOT NULL REFERENCES scans(id), rank INTEGER NOT NULL, "
    "symbol TEXT NOT NULL, quote TEXT NOT NULL, evidence TEXT, analysis TEXT, "
    "analyzed_at TEXT, UNIQUE (scan_id, symbol))",
)


def _db(directory: Path | None) -> closing[sqlite3.Connection]:
    # sqlite3's own context manager commits but does not close; closing() releases the file.
    folder = directory or data_directory()
    folder.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(folder / "history.sqlite3")
    for statement in SCHEMA:
        connection.execute(statement)
    return closing(connection)


def scan_json_path(started_at: datetime, directory: Path | None = None) -> Path:
    """Where `launch.py --scan` saves a scan's full JSON by default."""
    return (directory or data_directory()) / "scans" / f"scan-{started_at:%Y%m%d-%H%M%S}.json"


def save_data_checks(checks: list[DataCheck], directory: Path | None = None) -> None:
    with _db(directory) as connection, connection:
        connection.executemany(
            "INSERT INTO data_checks (checked_at, payload) VALUES (?, ?)",
            [(check.checked_at.isoformat(), check.model_dump_json()) for check in checks],
        )


def recent_data_checks(directory: Path | None = None, limit: int = 500) -> list[dict]:
    with _db(directory) as connection:
        rows = connection.execute(
            "SELECT id, payload FROM data_checks ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [{"id": row_id, **json.loads(payload)} for row_id, payload in rows]


def save_scan(result: ScanResult, directory: Path | None = None) -> int:
    """Save a scan's summary and ranked candidates; the full rows stay in the JSON file."""
    summary = result.model_dump(mode="json", exclude={"rows", "candidates"})
    with _db(directory) as connection, connection:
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
    with _db(directory) as connection, connection:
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


def save_evidence(
    scan_id: int, symbol: str, evidence: EvidenceSet, directory: Path | None = None
) -> None:
    """Attach one candidate's news as soon as it is gathered, before any write-up."""
    with _db(directory) as connection, connection:
        updated = connection.execute(
            "UPDATE candidates SET evidence = ? WHERE scan_id = ? AND symbol = ?",
            (evidence.model_dump_json(), scan_id, symbol),
        ).rowcount
    if updated != 1:
        raise ValueError(f"No candidate {symbol} in scan {scan_id}")


def scan_candidates(scan_id: int, directory: Path | None = None) -> list[dict]:
    with _db(directory) as connection:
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


def set_scan_research(scan_id: int, status: str, directory: Path | None = None) -> None:
    """Record how a scan's write-ups went: off, running, complete, stopped, skipped: why."""
    with _db(directory) as connection, connection:
        row = connection.execute("SELECT summary FROM scans WHERE id = ?", (scan_id,)).fetchone()
        if row is None:
            return
        summary = {**json.loads(row[0]), "research": status}
        connection.execute(
            "UPDATE scans SET summary = ? WHERE id = ?", (json.dumps(summary), scan_id)
        )


def scan_summary(scan_id: int, directory: Path | None = None) -> dict | None:
    """A saved scan's summary (counts, timing, filters), or None if it was deleted."""
    with _db(directory) as connection:
        row = connection.execute(
            "SELECT started_at, summary FROM scans WHERE id = ?", (scan_id,)
        ).fetchone()
    return {"id": scan_id, "started_at": row[0], **json.loads(row[1])} if row else None


def recent_scans(directory: Path | None = None, limit: int = 500) -> list[dict]:
    """One row per scan with its headline numbers, newest first."""
    with _db(directory) as connection:
        rows = connection.execute(
            "SELECT s.id, s.started_at, s.summary, COUNT(c.id), "
            "SUM(CASE WHEN c.analysis IS NOT NULL AND "
            "json_extract(c.analysis, '$.outcome') != 'Research incomplete' THEN 1 ELSE 0 END) "
            "FROM scans s LEFT JOIN candidates c ON c.scan_id = s.id "
            "GROUP BY s.id ORDER BY s.id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    scans = []
    for scan_id, started_at, summary, candidates, researched in rows:
        details = json.loads(summary)
        scans.append(
            {
                "id": scan_id,
                "started_at": started_at,
                "universe_size": details.get("universe_size"),
                "fresh": (details.get("status_counts") or {}).get("Fresh", 0),
                "candidates": candidates,
                "researched": researched or 0,
            }
        )
    return scans


def delete_data_checks(ids: list[int], directory: Path | None = None) -> int:
    with _db(directory) as connection, connection:
        return connection.executemany(
            "DELETE FROM data_checks WHERE id = ?", [(int(item),) for item in ids]
        ).rowcount


def delete_scans(ids: list[int], directory: Path | None = None) -> int:
    """Delete scans with their candidates and write-ups, and their default JSON files."""
    ids = [int(item) for item in ids]
    with _db(directory) as connection, connection:
        started = [
            connection.execute("SELECT started_at FROM scans WHERE id = ?", (item,)).fetchone()
            for item in ids
        ]
        connection.executemany(
            "DELETE FROM candidates WHERE scan_id = ?", [(item,) for item in ids]
        )
        deleted = connection.executemany(
            "DELETE FROM scans WHERE id = ?", [(item,) for item in ids]
        ).rowcount
    for row in started:
        if row:
            scan_json_path(datetime.fromisoformat(row[0]), directory).unlink(missing_ok=True)
    return deleted


def delete_all_history(directory: Path | None = None) -> None:
    """Remove every saved scan, write-up and data check, and the scan JSON files."""
    with _db(directory) as connection:
        with connection:
            for table in ("candidates", "scans", "data_checks"):
                connection.execute(f"DELETE FROM {table}")  # noqa: S608 - fixed names
        connection.execute("VACUUM")  # actually remove the deleted data from the file
    folder = (directory or data_directory()) / "scans"
    for path in folder.glob("scan-*.json"):
        path.unlink(missing_ok=True)
