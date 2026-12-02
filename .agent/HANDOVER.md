# Handover — portable Market Screener foundation

## User intent

Build a portable, double-click Streamlit beta for Windows and macOS. Users can configure their own Claude/OpenAI API credentials or Ollama. The owner initially uses Qwen3.5 9B locally. Full project decisions and acceptance gates are in CONTINUITY.md.

The user asked for a handover when their **account allowance has 10% remaining**, not context-window usage. **The threshold has been reached:** the latest check showed 9% remaining in the five-hour Codex window (91% consumed) and 86% remaining in the weekly window. The user has been notified. Do not use reset credits or change billing.

## Current implementation

- Added a Python project with uv.lock and a project-local .venv. Dependencies installed using `uv sync --locked --no-build`; uv selected Python 3.12.11.
- Streamlit setup/data-check/history pages; native keyring storage is opt-in, otherwise keys are session-only. No paid-provider calls happen automatically.
- Read-only yfinance one-minute premarket diagnostic, with timestamps, stale/missing/failure states, JSON export, and SQLite diagnostic history.
- Launcher binds to 127.0.0.1, starts a hidden server worker, opens the browser after health readiness, and provides a small native Open/Quit control window.
- PyInstaller spec includes Streamlit static assets, credential backends, and the UI entrypoint. Build script creates timestamped output directories, avoiding replacement of previous releases.
- Windows/macOS GitHub Actions build workflow drafted. No workflow has been pushed or run remotely.
- PRODUCT.md records the approved Streamlit direction. Impeccable engine failed its first download because sandbox DNS could not resolve GitHub; do not retry its launcher. Bundled playbooks were read and the code-led fallback disclosed. Follow bundled craft guidance and inspect the actual UI.

## Verification status

Latest checks: **18 tests passed; source Ruff lint passed; runtime dependency audit found no known vulnerabilities.** AppTest covers the empty state and switching to Claude provider settings. The Windows PyInstaller build completed at `dist/win32-AMD64-20261202-060004/MarketScreener`. Source self-test passed. The first real-browser smoke attempt failed because Edge could not launch inside the sandbox; the test server was terminated in its finally block. An unsandboxed frozen smoke test is the next verification step. No live market-data check has occurred. Do not claim this is a full working screener.

## Next steps

1. Run `.venv/Scripts/ruff.exe check . --fix`, format, and `.venv/Scripts/python.exe -m pytest`; resolve actual failures.
2. Inspect Streamlit startup and UI using AppTest and a real browser. Browser executables Chrome and Edge are installed. Playwright is in .venv; use an installed browser rather than downloading one unnecessarily.
3. Build using `.venv/Scripts/python.exe packaging/build.py`, run the frozen self-test, and start the frozen headless server. Verify its UI from an unrelated working directory without relying on the repo or .venv. Test GUI startup and shutdown as feasible.
4. Audit the resolved dependency lock and address findings; export a pinned runtime requirements list for pip-audit if necessary.
5. Finish README, DESIGN.md, current continuity, artifact ZIP, and handover with exact verification evidence and limits.

## Known concerns to inspect

- Windowed PyInstaller executables may have sys.stdout/stderr=None; self-test output and Streamlit bootstrap logging need validation.
- Streamlit UI persistence error handling currently catches OSError but should also account for sqlite3 errors.
- Launcher lifecycle and no orphan processes need actual tests.
- The market-data diagnostic uses one-minute bar timestamps, not trade timestamps, and is explicitly labeled as a feasibility check. It is not a broad-universe screener.
- macOS cannot be tested on this Windows host. A workflow is only a recipe, not verification; signed/notarized public Mac distribution is outstanding.
- Broad universe, Firecrawl runtime retrieval, catalyst-generation adapters, scheduler, and the 30-case/live-session MVP gates remain unimplemented. Keep these separate from completion of the packaging foundation.

## Workspace

`C:/Users/thuyk/OneDrive/Documents/GitHub/Market-Prescreener`

No commits, pushes, resets, deletions of user files, purchases, or paid API calls have been made. Keep user changes and installed project skills intact.
