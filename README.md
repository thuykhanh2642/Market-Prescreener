# Market Screener

A local premarket research workspace with a portable Streamlit dashboard.

It scans about 5,900 US-listed stocks for premarket movers, then has a local Ollama model write up why each top mover may be moving, citing Yahoo Finance news or, when there is none, Firecrawl web search. Scans and write-ups are saved locally. Screening criteria are adjustable on the Scan page. Scheduling and Claude/OpenAI write-ups are not implemented yet. No simulated prices are displayed.

## Development

Use Python 3.11–3.14 and [uv](https://docs.astral.sh/uv/):

```sh
uv sync --locked --no-build
uv run --frozen python launch.py
```

The launcher opens a browser dashboard, bound to `127.0.0.1`, plus a small control window. Close that window or choose **Quit app** to stop the service. Closing a browser tab alone leaves the service running.

For automated checks without a desktop window:

```sh
uv run --frozen python launch.py --headless --port 8501
uv run --frozen python launch.py --self-test
uv run --frozen pytest
uv run --frozen ruff check .
```

### Universe scan (feasibility tool)

```sh
uv run --frozen python launch.py --scan
```

Scans about 5,900 US-listed company shares using batched Yahoo Finance quotes, prints coverage, timing, the gap cross-check, and candidates, and saves the full result as JSON under `scans/` in the data folder. The stock list comes from Nasdaq Trader's symbol directory, downloaded once per day. Run it during premarket (04:00–09:30 New York) to get candidates; outside premarket every stock reports no premarket price. Yahoo's quote endpoint is unofficial and may change or rate-limit.

Add `--analyze` to research each candidate: recent Yahoo news is fetched, then a local Ollama model writes up each stock in rank order. Results print as each stock finishes and are saved to `history.sqlite3` (every scan's summary and candidates are saved there too). Use `--model NAME` when the model in Settings is not the installed name:

```sh
uv run --frozen python launch.py --scan --analyze --model qwen3.5-9b-lms:latest
```

When a candidate has no Yahoo news, the research step searches recent news with Firecrawl if a Firecrawl key is saved in Connections (**Remember securely**). Each user needs their own free Firecrawl account. Searches cost about 2 credits each, are cached for 30 minutes, and stop at `web_search_max_credits` per scan (default 20). Without a key, such stocks are labelled "web search not set up"; a failed, capped or out-of-credits search is labelled research incomplete, never "no news".

### Model benchmark

```sh
uv run --frozen python -m market_screener.benchmark collect
uv run --frozen python -m market_screener.benchmark run --model qwen3.5-9b-lms:latest
```

`collect` saves real cases (the last session's biggest liquid movers plus calm controls, with their Yahoo news) under `benchmark/` in the data folder. `run` sends each case to a local Ollama model and prints the outcome, category, explanation, citations and time per stock. Code checks every answer: invalid output, citations of evidence that was not supplied, and uncited events become "Research incomplete". Correctness still needs a human review of the saved results.

## Portable builds

```sh
uv run --frozen python packaging/build.py
```

Builds go into a new timestamped directory under `dist/`. Build on Windows for Windows and on macOS for macOS; PyInstaller does not cross-compile. The Windows folder contains `MarketScreener.exe` and its `_internal` runtime folder: distribute the **whole folder**, not just the EXE. macOS builds include `MarketScreener.app`. The release workflow creates ZIP artifacts without publishing a release.

Recipients extract the ZIP and double-click the app. Python is included. An internet connection is required for market data and cloud APIs. Ollama and models are separate, optional installations. A public macOS release still needs target-platform testing and signing/notarization; an unsigned build is a development artifact.

## Run it on a NAS

The app can also run in Docker on an always-on server such as a Synology NAS, scanning on a
weekday schedule while write-ups run on Ollama on your PC. See
[docs/synology.md](docs/synology.md).

```sh
docker compose up -d --build   # web app on port 8501, plus scheduled scans
```

## Data and credentials

No installer is required. Settings and history are stored per user, outside the app bundle, so replacing a bundle preserves them:

- Windows: `%LOCALAPPDATA%\MarketScreener`
- macOS: `~/Library/Application Support/MarketScreener`

For isolated testing, set `MARKET_SCREENER_DATA_DIR` to a dedicated directory. API keys are session-only by default. **Remember securely** uses Windows Credential Locker or macOS Keychain; keys never enter settings JSON or diagnostic history. No plaintext-storage fallback is used. In a container there is no credential store, so keys come from environment variables such as `MARKET_SCREENER_FIRECRAWL_KEY` (see docs/synology.md). Saving keys does not send requests or validate paid-provider access.

## Market-data diagnostic limitations

The check retrieves one-minute extended-hours bars and previous regular-session daily closes. It selects only today's 04:00–09:30 America/New_York premarket bars and labels freshness from the bar timestamp. This is a bar-data feasibility diagnostic, not a guaranteed real-time trade feed. Outside premarket, results are normally stale or unavailable. Missing premarket data never falls back to regular-session prices. Only entered symbols count toward diagnostic coverage.

The full MVP's acceptance gates remain in `.agent/CONTINUITY.md`, including 30 manually reviewed cases and a measured live premarket session. This packaging proof does not satisfy those gates.

API and packaging documentation were checked on 2026-12-01. Dependencies are pinned by `uv.lock`.
