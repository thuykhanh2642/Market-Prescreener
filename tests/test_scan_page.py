import json
from datetime import datetime
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from market_screener import pipeline, runner
from market_screener.diagnostics import NEW_YORK
from market_screener.storage import save_scan
from market_screener.ui import (
    SCREEN_FILTERS,
    ago,
    coverage_verdict,
    md,
    not_researched_reason,
    premarket_open,
    previous_with_movers,
    rank_changes,
    source_line,
)
from tests.test_analysis import FakeProvider, answer
from tests.test_pipeline import news, row, scan_result

SCRIPT = Path(__file__).resolve().parent.parent / "market_screener" / "app.py"


def fake_scan(folder):
    def scan_and_save(settings, batch_size=150, workers=4, on_progress=None, output=None):
        if on_progress:
            on_progress(1, 1)
        result = scan_result(row("BIG", -20.0), row("NONEWS", 12.0)).model_copy(
            update={"filters": settings.model_dump(include=set(SCREEN_FILTERS))}
        )
        return result, save_scan(result, folder), folder / "scan.json"

    return scan_and_save


def fake_research(original):
    def research(*args, **kwargs):
        kwargs["news"] = news  # no network
        return original(*args, **kwargs)

    return research


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("MARKET_SCREENER_DATA_DIR", str(tmp_path))
    monkeypatch.setattr("market_screener.ui.saved_key", lambda account: None)
    monkeypatch.setattr(pipeline, "scan_and_save", fake_scan(tmp_path))
    monkeypatch.setattr(pipeline, "web_searcher", lambda settings, key=None: None)
    monkeypatch.setattr(
        pipeline, "research_candidates", fake_research(pipeline.research_candidates)
    )
    reply = answer(explanation="Revenue rose to $13.8 million <b>fast</b>.")
    monkeypatch.setattr(pipeline, "check_model", lambda settings: (FakeProvider(reply), ""))
    return AppTest.from_file(SCRIPT, default_timeout=30)


def test_scan_page_starts_empty(app):
    app.run()
    assert not app.exception
    assert "Premarket scan" in [item.value for item in app.header]
    assert any(item.value == "No scans yet" for item in app.subheader)


def test_run_scan_shows_candidates_and_write_ups(app):
    app.run()
    run_and_wait(app)
    page = html_text(app)
    assert "Movers <span>2</span>" in page
    assert "Fresh <b>2</b>" in page  # Conditions panel counts
    # The first mover's write-up shows by default; model text is escaped, not markup.
    assert "Revenue rose to $13.8 million &lt;b&gt;fast&lt;/b&gt;." in page
    assert "href='https://news.example/BIG' target='_blank'" in page
    assert "<span class='ms-src ms-src-other'>Other source</span>" in page


def test_missing_model_skips_write_ups_with_a_reason(app, monkeypatch):
    monkeypatch.setattr(
        pipeline, "check_model", lambda settings: (None, "Model 'qwen3.5:9b' is not installed.")
    )
    app.run()
    run_and_wait(app)
    # The one-time notice can appear and be used up while the fast fake scan runs; the
    # lasting signals are the amber notice, its button, and the per-mover reason.
    page = html_text(app)
    assert "Movers <span>2</span>" in page
    assert "Write-ups were skipped: Model &#x27;qwen3.5:9b&#x27; is not installed." in page
    assert any(b.key and b.key.startswith("research_remaining_") for b in app.button)


def test_source_line_shows_publisher_kind_and_flags():
    line = source_line(
        {"title": "Acme <b>reportedly</b> in talks", "publisher": "Reuters & Co", "url": ""}
    )
    assert "<span class='ms-pub'>Reuters &amp; Co</span>" in line
    assert "ms-src-news'>News report<" in line
    assert "Unconfirmed wording" in line and "Price-move headline" not in line


def run_and_wait(app) -> None:
    """Click Run scan, let the background job finish, then redraw the page."""
    app.button(key="run_scan").click().run()
    runner.wait()
    app.run()
    assert not app.exception


def html_text(app) -> str:
    return " ".join(element.proto.body for element in app.get("html"))


def test_premarket_hours():
    assert premarket_open(datetime(2026, 12, 2, 8, 0, tzinfo=NEW_YORK))
    assert not premarket_open(datetime(2026, 12, 2, 9, 30, tzinfo=NEW_YORK))
    assert not premarket_open(datetime(2026, 12, 2, 3, 59, tzinfo=NEW_YORK))
    assert not premarket_open(datetime(2026, 12, 5, 8, 0, tzinfo=NEW_YORK))  # Saturday


def test_md_escapes_markdown_from_sources():
    assert md("Up $5 [link](http://x) *bold*") == "Up \\$5 \\[link\\](http://x) \\*bold\\*"


def test_rank_changes_against_previous_scan():
    def item(symbol, rank):
        return {"rank": rank, "quote": {"symbol": symbol}}

    now = [item("AAA", 1), item("BBB", 2), item("CCC", 3), item("DDD", 4)]
    before = [item("BBB", 1), item("AAA", 4), item("DDD", 4)]
    assert rank_changes(now, before) == ["▲ 3", "▼ 1", "New", ""]
    assert rank_changes(now, None) == ["", "", "", ""]


def test_coverage_verdict_counts_only_stocks_with_premarket_prices():
    premarket = datetime(2026, 12, 2, 5, 23, tzinfo=NEW_YORK).isoformat()
    overnight = datetime(2026, 12, 2, 2, 17, tzinfo=NEW_YORK).isoformat()
    # The first live scan: 266 fresh and 1,257 stale among 5,944 stocks.
    assert coverage_verdict(266, 1257, premarket) == (
        "Partial coverage: 266 of 1,523 premarket prices are fresh (17%)"
    )
    assert coverage_verdict(700, 800, premarket).startswith("Good coverage")
    assert coverage_verdict(50, 900, premarket).startswith("Low coverage")
    assert coverage_verdict(0, 0, premarket) == "No coverage: no stock had a premarket price yet"
    assert coverage_verdict(8, 0, overnight) == (
        "Low coverage: scanned outside premarket hours, 8 fresh prices"
    )


def test_change_compares_with_the_latest_same_day_scan_that_had_movers():
    def scan(scan_id, day, hour, candidates):
        when = datetime(2026, 12, day, hour, 0, tzinfo=NEW_YORK).isoformat()
        return {"id": scan_id, "started_at": when, "candidates": candidates}

    scans = [  # newest first, as recent_scans returns them
        scan(5, 2, 8, 20),
        scan(4, 2, 7, 0),  # a scan with no movers is skipped
        scan(3, 2, 6, 18),
        scan(2, 2, 2, 0),
        scan(1, 1, 8, 20),  # yesterday never counts
    ]
    assert previous_with_movers(scans, 5) == 3
    assert previous_with_movers(scans, 3) is None
    assert previous_with_movers(scans, 1) is None


def test_screening_settings_save_and_apply_to_next_scan(app, tmp_path):
    app.run()
    gap = next(n for n in app.number_input if n.label.startswith("Minimum gap"))
    gap.set_value(7.5)
    app.button(key="FormSubmitter:screening-Save").click().run()
    assert not app.exception
    assert any("Scan settings saved" in item.value for item in app.info)
    saved = json.loads((tmp_path / "settings.json").read_text())
    assert saved["minimum_gap"] == 7.5
    run_and_wait(app)
    assert "gap at least 7.5%" in html_text(app)  # the scan records the filters it used


def test_ago_reads_like_a_person_would_say_it():
    now = datetime(2026, 12, 2, 7, 30, tzinfo=NEW_YORK)
    at = lambda h, m: datetime(2026, 12, 2, h, m, tzinfo=NEW_YORK).isoformat()  # noqa: E731
    assert ago(at(7, 30), now) == "just now"
    assert ago(at(7, 18), now) == "12 min ago"
    assert ago(at(5, 23), now) == "2 h 7 min ago"
    assert ago(at(5, 30), now) == "2 h ago"
    assert ago(datetime(2026, 11, 29, 7, 0, tzinfo=NEW_YORK).isoformat(), now) == "3 days ago"


def test_not_researched_reason_explains_the_cause():
    assert not_researched_reason("off", False) == "Write-ups were off for this scan."
    assert "skipped: no model" in not_researched_reason("skipped: no model", False)
    assert "Research remaining" in not_researched_reason("stopped", False)
    assert "Research remaining" in not_researched_reason(None, False)  # older scans
    assert "Being written up now" in not_researched_reason("running", True)


def test_picked_scan_stays_when_the_minutes_ago_labels_change(app, tmp_path, monkeypatch):
    from datetime import timedelta

    older = scan_result(row("OLD", 9.0))
    newer = scan_result(row("NEW", 7.0)).model_copy(
        update={"started_at": older.started_at + timedelta(hours=3)}
    )
    older_id, newer_id = save_scan(older, tmp_path), save_scan(newer, tmp_path)
    monkeypatch.setattr(runner, "_job", None)  # no finished scan from an earlier test to show
    app.run()
    picker = next(box for box in app.selectbox if box.label == "Showing scan")
    assert picker.value == newer_id
    picker.set_value(older_id).run()
    # A minute later every label reads differently, and Streamlit rebuilds the box. Any
    # rerun, such as clicking a cell in the movers table, must keep the picked scan.
    monkeypatch.setattr("market_screener.ui.ago", lambda value, now=None: "1 min later")
    app.run()
    assert not app.exception
    assert next(box for box in app.selectbox if box.label == "Showing scan").value == older_id
    assert any(item.value.startswith("Showing OLD.") for item in app.caption)
