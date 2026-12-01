# Worklog — Codebase refactor

* **Date:** 2026-11-30
* **Contributor / Agent:** Codex
* **Branch:** main
* **Status:** Completed

## Objective

Scan the workspace for duplicated code and split the largest feature responsibilities into maintainable modules.

## Changes Implemented

* [App](../../frontend/src/App.tsx) delegates replay to [StrategyReplay](../../frontend/src/StrategyReplay.tsx) and chat to [PhilChat](../../frontend/src/PhilChat.tsx) and [usePhil](../../frontend/src/usePhil.ts). Replay options and saved drafts retain their browser storage format and stay available across tab changes.
* [Price and equity charts](../../frontend/src/PriceChart.tsx) share the same chart component. [Research visuals](../../frontend/src/ResearchVisualCard.tsx) separate charts, statement tables, and source links.
* [API client](../../frontend/src/apiClient.ts) centralizes authentication, content type, and error handling. [Research stream](../../frontend/src/researchStream.ts) parses incremental responses independently of React state. The chat pending indicator clears when a request finishes.
* [SEC client](../../python-brain/sec_client.py) centralizes archive URLs for API, MCP, and research links. [ADK](../../python-brain/adk_runtime.py) shares statement data and visual preparation. [FastAPI](../../python-brain/api.py) shares research event handling across JSON and SSE delivery.

## Key Decisions & Context

The scan covered application code, tests, database migrations, and local setup scripts. Changes focused on frontend feature boundaries and shared backend construction with existing regression coverage. The application routes, saved drafts, evidence selection, and simulation rules were preserved.

## Known Gotchas, Blockers & Environment Issues

The SEC archive URL builder expects a full accession number. The composite research test fixture now uses a valid SEC-format accession.

## Next Steps (Handoff Checklist)

* [x] Pass the backend suite, frontend stream tests, production build, Astryx checks, and shell syntax checks.
* [x] Confirm a live Phil reply includes filing citations and lists SEC EDGAR as the data API called.
* [x] Run a Chromium smoke test against a mock API. Confirm draft persistence across tabs, replay results, Phil streaming, and conversation follow-up.
