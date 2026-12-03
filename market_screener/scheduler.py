"""Scan at set New York times on weekdays, for a server that is always on.

Run with `launch.py --schedule 07:30,08:30,09:15`. Each run is the same as `--scan`, with
write-ups when they are turned on in Scan settings. Market holidays are not skipped; a
scan on a holiday simply finds no fresh prices.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import datetime, timedelta
from datetime import time as clock

from market_screener.diagnostics import NEW_YORK

PREMARKET_OPENS, MARKET_OPENS = clock(4, 0), clock(9, 30)


def parse_times(text: str) -> list[clock]:
    """'07:30, 8:30,09:15' -> sorted times; premarket hours only, so scans find prices."""
    times = set()
    for part in text.split(","):
        part = part.strip()
        try:
            hour, minute = (int(value) for value in part.split(":"))
            value = clock(hour, minute)
        except ValueError:
            raise ValueError(f"Use times like 07:30, not {part!r}") from None
        if not PREMARKET_OPENS <= value < MARKET_OPENS:
            raise ValueError(f"{part} is outside premarket hours (04:00-09:30 ET)")
        times.add(value)
    if not times:
        raise ValueError("Give at least one time, such as 07:30")
    return sorted(times)


def next_run(now: datetime, times: list[clock]) -> datetime:
    """The first scheduled weekday time after now, in New York time."""
    local = now.astimezone(NEW_YORK)
    for days in range(8):
        day = local.date() + timedelta(days=days)
        if day.weekday() >= 5:
            continue
        for value in times:
            when = datetime.combine(day, value, tzinfo=NEW_YORK)
            if when > local:
                return when
    raise AssertionError("A weekday always comes within a week")


def run_schedule(
    times: list[clock],
    scan: Callable[[], int],
    now: Callable[[], datetime] = lambda: datetime.now(NEW_YORK),
    sleep: Callable[[float], None] = time.sleep,
    runs: int | None = None,
) -> None:
    """Wait for each scheduled time and scan; one failed scan never stops the schedule."""
    done = 0
    while runs is None or done < runs:
        when = next_run(now(), times)
        print(f"Next scan: {when:%a %b %d %H:%M} ET", flush=True)
        # Sleep in short steps, so a changed clock (or daylight saving) cannot oversleep.
        while (left := (when - now()).total_seconds()) > 0:
            sleep(min(left, 60))
        print(f"Scheduled scan starting at {now():%H:%M:%S} ET", flush=True)
        try:
            code = scan()
            print(f"Scheduled scan finished (exit {code})", flush=True)
        except Exception as exc:  # keep the schedule running
            print(f"Scheduled scan failed: {type(exc).__name__}", flush=True)
        done += 1
