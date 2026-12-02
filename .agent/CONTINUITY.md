# Project continuity

## Installed project skills

Installed on 2026-12-01 under `.agents/skills/`, scoped to this repository:

- `grill-me`, `grilling`, and `domain-modeling`: `mattpocock/skills` at `fe3b143d813e0d9f0b22531e4e4c5f239745d643`. The latter two support the interview workflow.
- `impeccable`: Codex package from `pbakaus/impeccable` at `b5394650b94dbf5e6d03baa8765070bff6aa8d86` (skill 4.13.0, engine 0.1.34).
- `security-and-hardening`: `addyosmani/agent-skills` at `e997ac5b9a74eab332d5e9793bb38a38c8cfdd74`, including hardening patterns and the shared security checklist.

All packages retain upstream contents. Impeccable's Windows launcher is included; its engine downloads on first use and has not been executed. Automatic design hooks have not been configured.

## Project state

The repository has no application implementation yet. The supplied handover describes a premarket stock research pipeline, with Phase 1 focused on CLI/JSON output before a dashboard.

## Planning decisions (2026-12-01)

- First user: the owner, running locally for personal morning research.
- MVP priority: discover movers across a broad stock universe, with short source-backed explanations and explicit uncertainty. Discovery takes priority when coverage, speed, and research depth compete.
- Universe: configurable US exchange-listed company shares, including ADRs; exclude ETFs, preferred shares, warrants, units, and OTC securities for the MVP. Report how many symbols actually had usable premarket data alongside the universe size.
- Market data and news retrieval: free sources first. Firecrawl is explicitly included in Phase 1 for web search and article scraping alongside yfinance news, restoring its role in the original handover. Start with its hosted free allowance, cache and deduplicate retrievals, cap usage, and distinguish quota exhaustion from a completed search with no evidence. Measure coverage, freshness, retrieval failures, and credit use before proposing paid usage. No paid-source spending has been approved.
- Freshness: active ranking requires a premarket price timestamp within five minutes of the scan by default; the threshold is configurable. Older prices and missing timestamps are counted separately as stale or unavailable. This can exclude infrequently traded stocks.
- Research outcomes: keep candidates visible as documented event, no verified catalyst found, conflicting evidence, or research incomplete. Use no verified catalyst found only after retrieval completes without credible evidence; provider/retrieval failures must remain distinguishable. A documented event has source links; its connection to price movement remains an interpretation.
- Refresh strategy when scheduling is added: refresh prices and check for news every five minutes; rerun AI analysis when relevant evidence changes. Price-only changes update numerical fields while retaining the timestamped analysis.
- Phase 1 includes SQLite persistence alongside CLI/JSON output. Save each scan's prices, timestamps, retrieved evidence, and model analysis from the first working version.
- Results are progressive: publish numerical candidates first, then add analysis as each stock finishes. Show price timestamps, analysis timestamps, and processing status.
- MVP acceptance: correct gap calculations, sorting, and stale-data handling; at least 27 of 30 reviewed news cases have correct research outcomes and event categories; zero invented events or citations in those cases; invalid model output and provider failures marked incomplete; one live premarket session measuring coverage, freshness, failures, and processing time. Validate whether the five-minute refresh target is feasible before dashboard development.
- LLM decision: local inference through Ollama is the MVP default, with Qwen3.5 9B as the initial evaluation candidate. Cloud API adapters remain optional for later. No paid API budget has been accepted.
- Distribution is being explored: a recipient could select Ollama or supply their own Claude/OpenAI API credentials, allowing use without a local GPU. Bring-your-own-key support, distribution packaging, and hosted-versus-local delivery are under discussion; the frontend choice has not been changed from the original React/FastAPI proposal. Streamlit has been recommended as a simpler beta option but not selected by the user.
- Billing verified against official provider documentation on 2026-12-01: Claude Pro excludes Claude Console API usage; ordinary OpenAI API billing is separate from ChatGPT Plus. OpenAI also documents an eligible local-personal-app route through Sign in with ChatGPT that shares existing plan allowance, subject to authorization and preview limits. This is a possible route, not a selected integration or a promise of sufficient quota. Sources: https://support.claude.com/en/articles/8325606-what-is-the-pro-plan and https://developers.openai.com/siwc/token-sharing-open-source.
- The user confirmed the consolidated Q1-Q11 plan on 2026-12-01. The grill-me interview is complete. Application implementation has not started; the next milestone is free-data feasibility testing and a local model benchmark.
- The user is downloading the model themselves. Installation and runtime performance have not been verified. Keep retrieval, deterministic screening, persistence, and schema validation independent of the model provider.
- Hardware checked on 2026-12-01: NVIDIA GeForce RTX 5070 (12,227 MiB reported VRAM) and 64 GiB system RAM. Ollama was not found on PATH at that time. Model context and concurrency must be benchmarked on this machine before setting a scan-time target.

## Implementation sequence and open feasibility risks

- Retain handover defaults: configurable minimum gap of 5%, maximum 20 candidates, sorting by gap, and 24-hour news lookback. Never substitute regular-session prices for missing premarket quotes.
- First validate the free data provider's actual universe coverage, quote timestamps, rate limits, and scan duration, and benchmark local model extraction on supplied evidence.
- Build the manual CLI/JSON pipeline with SQLite and progressive results, then apply the agreed acceptance checks. Add the dashboard and scheduling afterward.
- Free sources may not sustain broad fresh coverage every five minutes. Qwen3.5 9B speed and evidence accuracy on this machine remain unmeasured. These are feasibility gates, not guaranteed capabilities or reasons to enable paid providers silently.
- Firecrawl hosted pricing checked on 2026-12-01: free tier has 1,000 credits refreshed monthly with no card required; basic scrape is 1 credit per page, search is 2 credits per 10 results, with scraping additional. Search and scraping share the balance. Source: https://www.firecrawl.dev/pricing. Integration is planned; no Firecrawl account, credentials, or runtime calls have been configured.
