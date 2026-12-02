"""Exercise a source or frozen app from an unrelated working directory."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

from playwright.sync_api import sync_playwright


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parent.parent
    folder = root / ".cache" / "smoke"
    folder.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "MARKET_SCREENER_DATA_DIR": str(folder / "data")}
    env.pop("PYTHONPATH", None)
    port = 18573
    command = [str(args.exe.resolve())] if args.exe else [sys.executable, str(root / "launch.py")]
    command.extend(["--headless", "--port", str(port)])
    opener = build_opener(ProxyHandler({}))
    log_path = folder / "server.log"
    with log_path.open("w", encoding="utf-8") as log:
        process = subprocess.Popen(command, cwd=folder, env=env, stdout=log, stderr=log)
        try:
            url = f"http://127.0.0.1:{port}"
            ready = False
            for _ in range(100):
                if process.poll() is not None:
                    raise RuntimeError(f"Server exited. See {log_path}")
                try:
                    with opener.open(f"{url}/_stcore/health", timeout=0.3) as response:
                        ready = response.status == 200
                except (URLError, OSError):
                    pass
                if ready:
                    break
                time.sleep(0.2)
            assert ready, f"Server readiness timed out. See {log_path}"
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(channel="msedge", headless=True)
                page = browser.new_page(viewport={"width": 1440, "height": 960})
                page.goto(url)
                # The app opens on the Scan page, themed dark.
                page.get_by_role("heading", name="Premarket scan", exact=True).wait_for()
                page.get_by_text("No scans yet", exact=True).wait_for()
                ground = page.evaluate(
                    "getComputedStyle(document.querySelector('.stApp')).backgroundColor"
                )
                assert ground == "rgb(20, 23, 28)", f"Theme not applied: {ground}"
                page.screenshot(path=str(folder / "scan.png"), full_page=True)
                # Streamlit hides the native radio input; click its visible label instead.
                sidebar = page.get_by_test_id("stSidebar")
                sidebar.get_by_text("Data check", exact=True).click()
                page.get_by_role("heading", name="Market data check", exact=True).wait_for()
                page.get_by_text("No data checks yet", exact=True).wait_for()
                page.screenshot(path=str(folder / "data-check.png"), full_page=True)
                sidebar.get_by_text("Connections", exact=True).click()
                page.get_by_role("heading", name="Connections", exact=True).wait_for()
                page.get_by_role("combobox", name="AI provider").click()
                page.get_by_role("option", name="Claude API", exact=True).click()
                page.get_by_label("Claude API key", exact=True).wait_for()
                page.screenshot(path=str(folder / "connections.png"), full_page=True)
                page.set_viewport_size({"width": 760, "height": 1000})
                page.screenshot(path=str(folder / "narrow.png"), full_page=True)
                assert not page.locator('[data-testid="stException"]').count()
                browser.close()
            print(
                "PASS: isolated startup, health, dark theme, scan page, data check, "
                "provider selection, narrow view"
            )
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


if __name__ == "__main__":
    main()
