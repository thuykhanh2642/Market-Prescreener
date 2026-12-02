from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from market_screener.diagnostics import DataCheck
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


def recent_data_checks(directory: Path | None = None) -> list[dict]:
    path = (directory or data_directory()) / "history.sqlite3"
    if not path.exists():
        return []
    with closing(sqlite3.connect(path)) as connection:
        rows = connection.execute(
            "SELECT payload FROM data_checks ORDER BY id DESC LIMIT 100"
        ).fetchall()
    return [json.loads(row[0]) for row in rows]
