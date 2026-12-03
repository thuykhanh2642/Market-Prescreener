import json
from datetime import timedelta

from market_screener import pipeline, runner
from market_screener.settings import Settings
from market_screener.storage import save_scan, scan_candidates, scan_summary
from tests.test_analysis import FakeProvider, answer
from tests.test_pipeline import NOW, news, row, scan_result


def use_fakes(monkeypatch, tmp_path, model_ready=True):
    monkeypatch.setenv("MARKET_SCREENER_DATA_DIR", str(tmp_path))

    def scan_and_save(settings, batch_size=150, workers=4, on_progress=None, output=None):
        on_progress and on_progress(1, 1)
        result = scan_result(row("BIG", -20.0), row("NONEWS", 12.0))
        return result, save_scan(result), tmp_path / "scan.json"

    original = pipeline.research_candidates

    def research(*args, **kwargs):
        kwargs["news"] = news
        return original(*args, **kwargs)

    monkeypatch.setattr(pipeline, "scan_and_save", scan_and_save)
    monkeypatch.setattr(pipeline, "research_candidates", research)
    monkeypatch.setattr(pipeline, "web_searcher", lambda settings, key=None: None)
    reply = (FakeProvider(answer()), "") if model_ready else (None, "Ollama is not running.")
    monkeypatch.setattr(pipeline, "check_model", lambda settings: reply)


def finish():
    runner.wait()
    job = runner.current()
    assert job.finished and job.error is None
    return job


def test_scan_writes_up_every_mover_in_the_background(monkeypatch, tmp_path):
    use_fakes(monkeypatch, tmp_path)
    assert runner.start_scan(Settings(), research=True, firecrawl_key=None)
    job = finish()
    assert (job.done, job.total) == (2, 2)
    assert scan_summary(job.scan_id)["research"] == "complete"
    assert all(item["analysis"] for item in scan_candidates(job.scan_id))


def test_scan_records_when_write_ups_are_off_or_skipped(monkeypatch, tmp_path):
    use_fakes(monkeypatch, tmp_path, model_ready=False)
    runner.start_scan(Settings(), research=False, firecrawl_key=None)
    assert scan_summary(finish().scan_id)["research"] == "off"
    runner.start_scan(Settings(), research=True, firecrawl_key=None)
    job = finish()
    assert scan_summary(job.scan_id)["research"] == "skipped: Ollama is not running."
    assert job.note == "Write-ups skipped: Ollama is not running."


def test_research_remaining_writes_up_only_the_missing_movers(monkeypatch, tmp_path):
    use_fakes(monkeypatch, tmp_path)
    result = scan_result(row("BIG", -20.0), row("NONEWS", 12.0))
    scan_id = save_scan(result)
    # Pretend an earlier run wrote up BIG only, then stopped.
    pipeline.research_candidates(
        scan_id,
        result.model_copy(update={"candidates": result.candidates[:1]}),
        Settings(),
        FakeProvider(json.dumps(answer())),
        news=news,
    )
    assert runner.start_research(scan_id, Settings(), None)
    job = finish()
    assert (job.done, job.total) == (1, 1)  # only NONEWS
    assert all(item["analysis"] for item in scan_candidates(scan_id))


def test_only_one_job_runs_at_a_time(monkeypatch, tmp_path):
    use_fakes(monkeypatch, tmp_path)
    import threading

    gate = threading.Event()
    original = pipeline.scan_and_save
    monkeypatch.setattr(
        pipeline, "scan_and_save", lambda *a, **k: (gate.wait(5), original(*a, **k))[1]
    )
    assert runner.start_scan(Settings(), research=False, firecrawl_key=None)
    assert runner.busy()
    assert not runner.start_scan(Settings(), research=False, firecrawl_key=None)
    gate.set()
    finish()


def test_research_remaining_also_retries_incomplete_write_ups(monkeypatch, tmp_path):
    use_fakes(monkeypatch, tmp_path)
    result = scan_result(row("BIG", -20.0), row("NONEWS", 12.0))
    scan_id = save_scan(result)
    # First pass: the model fails. BIG has news, so it ends "Research incomplete";
    # NONEWS has none, so the model is never asked and it is simply "no catalyst".
    pipeline.research_candidates(
        scan_id, result, Settings(), FakeProvider(error=TimeoutError()), news=news
    )
    needs = {
        item["quote"]["symbol"]: runner.needs_research(item) for item in scan_candidates(scan_id)
    }
    assert needs == {"BIG": True, "NONEWS": False}
    assert runner.start_research(scan_id, Settings(), None)
    job = finish()
    assert (job.done, job.total) == (1, 1)
    assert not any(runner.needs_research(item) for item in scan_candidates(scan_id))


def test_write_ups_setting_controls_new_scans(monkeypatch, tmp_path):
    use_fakes(monkeypatch, tmp_path)
    settings = Settings(write_ups=False)
    runner.start_scan(settings, settings.write_ups, None)
    assert scan_summary(finish().scan_id)["research"] == "off"


def test_skipped_write_ups_keep_the_news_for_research_remaining(monkeypatch, tmp_path):
    use_fakes(monkeypatch, tmp_path, model_ready=False)
    runner.start_scan(Settings(), research=True, firecrawl_key=None)
    scan_id = finish().scan_id
    saved = scan_candidates(scan_id)
    assert all(item["evidence"] and item["analysis"] is None for item in saved)

    # Hours later the model is back; the write-ups use the news saved at scan time.
    use_fakes(monkeypatch, tmp_path)
    monkeypatch.setattr(pipeline, "utcnow", lambda: NOW + timedelta(hours=6))
    assert runner.start_research(scan_id, Settings(), None)
    assert finish().done == 2
    outcomes = [item["analysis"]["outcome"] for item in scan_candidates(scan_id)]
    assert outcomes == ["Documented event", "No verified catalyst found"]
