from __future__ import annotations

import argparse
import json
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

from market_screener.settings import data_directory


def available_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def app_script() -> Path:
    return Path(__file__).with_name("app.py")


def serve(port: int) -> None:
    from streamlit.web import cli

    # Keep Streamlit's CORS and XSRF protections enabled. No public interfaces.
    sys.argv = [
        "streamlit",
        "run",
        str(app_script()),
        # Streamlit enables development mode when it is not under site-packages, as in a
        # PyInstaller bundle, and development mode rejects --server.port. Force it off.
        "--global.developmentMode=false",
        "--server.address=127.0.0.1",
        f"--server.port={port}",
        "--server.headless=true",
        "--server.fileWatcherType=none",
        "--browser.gatherUsageStats=false",
        "--client.showErrorDetails=none",
        # Hide developer options such as "Deploy", which do not apply to a local app.
        "--client.toolbarMode=minimal",
    ]
    cli.main()


def self_test() -> int:
    import importlib.metadata

    import httpx
    import streamlit
    import yfinance

    from market_screener.credentials import ACCOUNTS

    static = Path(streamlit.__file__).parent / "static" / "index.html"
    checks = {
        "app_script": app_script().is_file(),
        "streamlit_assets": static.is_file(),
        "streamlit_version": importlib.metadata.version("streamlit"),
        "yfinance_version": yfinance.__version__,
        "httpx_version": httpx.__version__,
        "credential_providers": len(ACCOUNTS),
        "frozen": bool(getattr(sys, "frozen", False)),
    }
    print(json.dumps(checks))
    return 0 if checks["app_script"] and checks["streamlit_assets"] else 1


def research_command(result, scan_id: int, model: str | None) -> int:
    """Fetch news and write up each candidate, printing results as they finish."""
    from collections import Counter

    from market_screener.diagnostics import local_models
    from market_screener.pipeline import provider_for, research_candidates
    from market_screener.settings import load_settings

    settings = load_settings()
    try:
        provider = provider_for(settings, model)
        installed = local_models(settings)
    except ValueError as exc:
        print(f"Write-ups skipped: {exc}")
        return 1
    except Exception:
        print("Write-ups skipped: could not reach Ollama. Start Ollama and try again.")
        return 1
    if provider.model not in installed:
        print(f"Write-ups skipped: model {provider.model!r} is not installed in Ollama.")
        print(f"Installed: {', '.join(installed) or 'none'}. Use --model NAME.")
        return 1

    search = web_searcher(settings)
    total = len(result.candidates)
    print(f"\nResearching {total} candidates with {provider.model}")
    if search:
        print(
            f"Web search: Firecrawl, for stocks without Yahoo news "
            f"(up to {settings.web_search_max_credits} credits per scan)"
        )
    else:
        print("Web search: not set up (save a Firecrawl key in Connections)")

    def report(row, evidence, analysis) -> None:
        index = [item.symbol for item in result.candidates].index(row.symbol) + 1
        seconds = f"{analysis.seconds:.1f}s" if analysis.seconds is not None else "no model"
        web = ""
        if evidence.web_search:
            web = f", web search {evidence.web_search}"
            if evidence.web_credits:
                web += f" ({evidence.web_credits} credits)"
        print(
            f"\n[{index}/{total}] {row.symbol} {row.gap_pct:+.2f}%  {analysis.outcome.value}"
            f" [{analysis.category}]  {len(evidence.items)} news{web}, {seconds}"
        )
        if analysis.summary:
            print(f"    {analysis.summary}")
        if analysis.uncertainty:
            print(f"    Uncertainty: {analysis.uncertainty}")
        for citation in analysis.citations:
            print(f"    {citation.id}: {citation.url}")
        if analysis.problem:
            print(f"    ({analysis.problem})")

    analyses = research_candidates(
        scan_id, result, settings, provider, on_result=report, search=search
    )
    print(f"\nWrite-ups: {dict(Counter(item.outcome.value for item in analyses))}")
    if search:
        remaining = search.remaining_credits()
        left = f", {remaining} left this billing period" if remaining is not None else ""
        print(f"Firecrawl credits used: {search.credits_used}{left}")
    return 0


def web_searcher(settings):
    """Firecrawl search with the saved key, or None when no key is saved."""
    from market_screener.credentials import CredentialError, saved_key
    from market_screener.websearch import FirecrawlSearch

    try:
        key = saved_key("Firecrawl")
    except CredentialError:
        return None
    return FirecrawlSearch(key, settings.web_search_max_credits) if key else None


def scan_command(
    batch_size: int,
    workers: int,
    output: Path | None,
    research: bool = False,
    model: str | None = None,
) -> int:
    """Run one universe scan, save it as JSON and to history, and print a summary."""
    from market_screener.scan import run_scan
    from market_screener.settings import load_settings
    from market_screener.storage import save_scan
    from market_screener.universe import load_universe

    try:
        settings = load_settings()
        listings = load_universe()
    except Exception as exc:
        print(f"Could not prepare the scan: {type(exc).__name__}", file=sys.stderr)
        return 1

    def progress(done: int, total: int) -> None:
        print(f"\rFetched batch {done} of {total}", end="", file=sys.stderr, flush=True)

    result = run_scan(
        listings, settings, batch_size=batch_size, workers=workers, on_progress=progress
    )
    print(file=sys.stderr)
    path = output or (data_directory() / "scans" / f"scan-{result.started_at:%Y%m%d-%H%M%S}.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(result.model_dump_json(indent=2), "utf-8")

    print(
        f"Universe: {result.universe_size} stocks in {result.batches} batches "
        f"of {result.batch_size}, {workers} at a time"
    )
    print(
        f"Time: {result.seconds}s total, slowest batch {result.batch_seconds_max}s, "
        f"{result.failed_batches} failed batches"
    )
    print(f"Market state: {result.market_states}")
    print(f"Coverage: {result.status_counts}")
    if result.filtered_out:
        print(f"Filtered out: {result.filtered_out}")
    # Feasibility check: our gap should match Yahoo's own premarket change percent.
    compared = [r for r in result.rows if r.gap_pct is not None and r.yahoo_change_pct is not None]
    if compared:
        mismatched = sum(abs(r.gap_pct - r.yahoo_change_pct) > 0.1 for r in compared)
        print(f"Gap cross-check: {mismatched} of {len(compared)} differ from Yahoo by over 0.1 pt")
    print(f"Candidates: {len(result.candidates)}")
    for row in result.candidates:
        age = (result.finished_at - row.premarket_time).total_seconds() / 60
        print(
            f"  {row.symbol:<7} {row.gap_pct:+7.2f}%  ${row.premarket_price:<9.2f} "
            f"{age:4.1f} min old  {row.name[:50]}"
        )
    scan_id = save_scan(result)
    print(f"Saved: {path} (history scan #{scan_id})")
    if result.failed_batches == result.batches:
        return 1
    if research and result.candidates:
        return research_command(result, scan_id, model)
    if research:
        print("No candidates to research.")
    return 0


def desktop() -> int:
    import tkinter as tk
    from tkinter import messagebox, ttk

    root = tk.Tk()
    root.title("Market Screener")
    root.geometry("430x210")
    root.resizable(False, False)
    frame = ttk.Frame(root, padding=24)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="Market Screener", font=("TkDefaultFont", 16, "bold")).pack(anchor="w")
    status = tk.StringVar(value="Starting your local workspace…")
    ttk.Label(frame, textvariable=status, wraplength=375).pack(anchor="w", pady=(14, 18))
    port = available_port()
    url = f"http://127.0.0.1:{port}"
    folder = data_directory()
    folder.mkdir(parents=True, exist_ok=True)
    log = (folder / "launcher.log").open("a", encoding="utf-8")
    command = [sys.executable]
    if not getattr(sys, "frozen", False):
        command.append(str(Path(__file__).resolve().parent.parent / "launch.py"))
    command.extend(["--serve", "--port", str(port)])
    child = subprocess.Popen(
        command,
        stdout=log,
        stderr=log,
        stdin=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
    )
    opener = build_opener(ProxyHandler({}))
    deadline = time.monotonic() + 90

    def quit_app():
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=5)
        log.close()
        root.destroy()

    open_button = ttk.Button(
        frame, text="Open dashboard", command=lambda: webbrowser.open(url), state="disabled"
    )
    open_button.pack(side="left")
    ttk.Button(frame, text="Quit app", command=quit_app).pack(side="right")
    root.protocol("WM_DELETE_WINDOW", quit_app)

    def check_ready():
        if child.poll() is not None or time.monotonic() > deadline:
            status.set(
                "The workspace could not start. "
                "Close the app and check launcher.log in your app data folder."
            )
            return
        try:
            with opener.open(f"{url}/_stcore/health", timeout=0.2) as response:
                ready = response.status == 200
        except (URLError, TimeoutError, OSError):
            ready = False
        if ready:
            status.set(
                "Your dashboard is running locally. "
                "Keep this window open; choose Quit app to stop it."
            )
            open_button.configure(state="normal")
            webbrowser.open(url)
        else:
            root.after(300, check_ready)

    root.after(100, check_ready)
    try:
        root.mainloop()
    except Exception:
        messagebox.showerror(
            "Market Screener", "The launcher encountered a problem. Restart the app."
        )
        return 1
    finally:
        if child.poll() is None:
            child.terminate()
        if not log.closed:
            log.close()
    return 0


def main() -> int:
    # Windowed bundles do not have console streams; Streamlit expects writable ones.
    if sys.stdout is None or sys.stderr is None:
        folder = data_directory()
        folder.mkdir(parents=True, exist_ok=True)
        stream = (folder / "launcher.log").open("a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = stream
        if sys.stderr is None:
            sys.stderr = stream
    parser = argparse.ArgumentParser(description="Market Screener desktop launcher")
    parser.add_argument(
        "--self-test", action="store_true", help="Check bundled resources without network calls"
    )
    parser.add_argument(
        "--headless", action="store_true", help="Run without the launcher window or browser"
    )
    parser.add_argument("--serve", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--port", type=int, default=8501)
    parser.add_argument(
        "--scan", action="store_true", help="Scan the whole universe once and save JSON"
    )
    parser.add_argument("--batch-size", type=int, default=150, help="Symbols per quote request")
    parser.add_argument("--workers", type=int, default=4, help="Quote requests run at once")
    parser.add_argument("--output", type=Path, help="Where to save the scan JSON")
    parser.add_argument(
        "--analyze", action="store_true", help="With --scan: fetch news and write up candidates"
    )
    parser.add_argument("--model", help="With --analyze: Ollama model (default: from settings)")
    args = parser.parse_args()
    if args.self_test:
        return self_test()
    if args.scan:
        if not 1 <= args.batch_size <= 500 or not 1 <= args.workers <= 16:
            parser.error("Use a batch size of 1-500 and 1-16 workers")
        return scan_command(args.batch_size, args.workers, args.output, args.analyze, args.model)
    if args.analyze or args.model:
        parser.error("--analyze and --model need --scan")
    if not 1 <= args.port <= 65535:
        parser.error("Port must be between 1 and 65535")
    if args.headless or args.serve:
        serve(args.port)
        return 0
    return desktop()
