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
    args = parser.parse_args()
    if args.self_test:
        return self_test()
    if not 1 <= args.port <= 65535:
        parser.error("Port must be between 1 and 65535")
    if args.headless or args.serve:
        serve(args.port)
        return 0
    return desktop()
