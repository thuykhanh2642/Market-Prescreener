from datetime import datetime
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from market_screener import pipeline
from market_screener.diagnostics import NEW_YORK
from market_screener.storage import save_scan
from market_screener.ui import md, premarket_open
from tests.test_analysis import FakeProvider, answer
from tests.test_pipeline import news, row, scan_result

SCRIPT = Path(__file__).resolve().parent.parent / "market_screener" / "app.py"


def fake_scan(folder):
    def scan_and_save(settings, batch_size=150, workers=4, on_progress=None, output=None):
        if on_progress:
            on_progress(1, 1)
        result = scan_result(row("BIG", -20.0), row("NONEWS", 12.0))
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
    reply = answer(explanation="Revenue rose to $13.8 million.")
    monkeypatch.setattr(pipeline, "check_model", lambda settings: (FakeProvider(reply), ""))
    return AppTest.from_file(SCRIPT, default_timeout=30)


def test_scan_page_starts_empty(app):
    app.run()
    assert not app.exception
    assert "Premarket scan" in [item.value for item in app.header]
    assert any(item.value == "No scans yet" for item in app.subheader)


def test_run_scan_shows_candidates_and_write_ups(app):
    app.run()
    app.button(key="run_scan").click().run()
    assert not app.exception
    assert any(item.label == "Candidates" and item.value == "2" for item in app.metric)
    text = " ".join(item.value for item in app.markdown)
    assert "Revenue rose to \\$13.8 million." in text  # escaped, not rendered as math
    assert "news.example/BIG" in text  # citation link
    assert "No Yahoo news; web search not set up" in " ".join(c.value for c in app.caption)


def test_missing_model_skips_write_ups_with_a_reason(app, monkeypatch):
    monkeypatch.setattr(
        pipeline, "check_model", lambda settings: (None, "Model 'qwen3.5:9b' is not installed.")
    )
    app.run()
    app.button(key="run_scan").click().run()
    assert not app.exception
    assert any("Write-ups skipped" in item.value for item in app.info)
    assert any(item.label == "Candidates" and item.value == "2" for item in app.metric)


def test_premarket_hours():
    assert premarket_open(datetime(2026, 12, 2, 8, 0, tzinfo=NEW_YORK))
    assert not premarket_open(datetime(2026, 12, 2, 9, 30, tzinfo=NEW_YORK))
    assert not premarket_open(datetime(2026, 12, 2, 3, 59, tzinfo=NEW_YORK))
    assert not premarket_open(datetime(2026, 12, 5, 8, 0, tzinfo=NEW_YORK))  # Saturday


def test_md_escapes_markdown_from_sources():
    assert md("Up $5 [link](http://x) *bold*") == "Up \\$5 \\[link\\](http://x) \\*bold\\*"
