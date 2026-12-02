from datetime import UTC, datetime, timedelta
from pathlib import Path

from streamlit.testing.v1 import AppTest

from market_screener.diagnostics import DataCheck
from market_screener.storage import (
    delete_all_history,
    delete_data_checks,
    delete_scans,
    recent_data_checks,
    recent_scans,
    save_data_checks,
    save_scan,
    scan_candidates,
    scan_json_path,
)
from tests.test_pipeline import row, scan_result

NOW = datetime(2026, 12, 2, 13, 0, tzinfo=UTC)


def seed(folder: Path) -> tuple[int, int]:
    first = scan_result(row("AAA", 9.0), row("BBB", -7.0))
    second = scan_result(row("CCC", 12.0)).model_copy(
        update={"started_at": NOW + timedelta(minutes=5)}
    )
    ids = save_scan(first, folder), save_scan(second, folder)
    for result in (first, second):
        path = scan_json_path(result.started_at, folder)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}")
    save_data_checks(
        [
            DataCheck(symbol=symbol, checked_at=NOW, status="Stale bar")
            for symbol in ("AAPL", "MSFT", "NVDA")
        ],
        folder,
    )
    return ids


def test_recent_scans_summarise_each_scan(tmp_path):
    first, second = seed(tmp_path)
    scans = recent_scans(tmp_path)
    assert [scan["id"] for scan in scans] == [second, first]
    assert scans[1] | {"started_at": None} == {
        "id": first,
        "started_at": None,
        "universe_size": 5000,
        "fresh": 2,
        "candidates": 2,
        "researched": 0,
    }


def test_delete_selected_scans_removes_candidates_and_file(tmp_path):
    first, second = seed(tmp_path)
    assert delete_scans([first], tmp_path) == 1
    assert [scan["id"] for scan in recent_scans(tmp_path)] == [second]
    assert scan_candidates(first, tmp_path) == []
    assert [path.name for path in (tmp_path / "scans").iterdir()] == ["scan-20261202-130500.json"]
    assert len(recent_data_checks(tmp_path)) == 3


def test_delete_selected_data_checks(tmp_path):
    seed(tmp_path)
    checks = recent_data_checks(tmp_path)
    assert delete_data_checks([checks[0]["id"], checks[2]["id"]], tmp_path) == 2
    assert [check["symbol"] for check in recent_data_checks(tmp_path)] == ["MSFT"]
    assert len(recent_scans(tmp_path)) == 2


def test_delete_all_history_keeps_settings(tmp_path):
    seed(tmp_path)
    (tmp_path / "settings.json").write_text("{}")
    delete_all_history(tmp_path)
    assert recent_scans(tmp_path) == [] and recent_data_checks(tmp_path) == []
    assert list((tmp_path / "scans").iterdir()) == []
    assert (tmp_path / "settings.json").exists()


def test_history_page_lists_scans_and_checks(tmp_path, monkeypatch):
    monkeypatch.setenv("MARKET_SCREENER_DATA_DIR", str(tmp_path))
    seed(tmp_path)
    script = Path(__file__).resolve().parent.parent / "market_screener" / "app.py"
    app = AppTest.from_file(script).run()
    app.switch_page("pages/history.py").run()
    assert not app.exception
    headings = [item.value for item in app.subheader]
    assert "Market scans (2)" in headings and "Data checks (3)" in headings
    buttons = {button.key: button for button in app.button}
    assert buttons["delete_scans"].disabled and buttons["delete_checks"].disabled
    assert not buttons["delete_all"].disabled


def test_history_page_empty(tmp_path, monkeypatch):
    monkeypatch.setenv("MARKET_SCREENER_DATA_DIR", str(tmp_path))
    script = Path(__file__).resolve().parent.parent / "market_screener" / "app.py"
    app = AppTest.from_file(script).run()
    app.switch_page("pages/history.py").run()
    assert not app.exception
    headings = {item.value for item in app.subheader}
    assert "Market scans (0)" in headings
    assert not any(h.startswith("Data checks") for h in headings)  # shown only while some exist
    assert next(b for b in app.button if b.key == "delete_all").disabled
