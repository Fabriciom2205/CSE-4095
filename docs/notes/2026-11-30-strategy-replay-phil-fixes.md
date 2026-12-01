# Worklog — Strategy replay and Phil fixes

* **Date:** 2026-11-30
* **Contributor / Agent:** Codex, with a parallel edge-case review
* **Branch:** main
* **Status:** Completed

## Objective

Fix unreadable strategy errors, investigate missing history, clarify replay setup, and render and attribute Phil answers.

## Changes Implemented

* [Strategy and chart UI](../../frontend/src/App.tsx) gives replay errors their own location, starts with a 90-day window ending yesterday in New York, and explains the rules, settings, and benchmark. History requests show loading, empty, single-observation, and provider-error states. Late responses cannot overwrite the current selection.
* [Replay API](../../python-brain/api.py), [simulation](../../python-brain/backtest.py), and [ranking inputs](../../python-brain/strategy_data.py) give actionable window, coverage, and snapshot errors. A ticker without SEC company facts remains in the benchmark and is ineligible for quality and value ranking.
* [Massive client](../../python-brain/market_data.py) uses the supported aggregate limit for price charts and retries an HTTP 403 on a current-day request with the prior day as its last date. The chart shows the dates actually returned.
* [Phil answer rendering](../../frontend/src/RichAnswer.tsx) supports Markdown and KaTeX. [Research provider tracing](../../python-brain/research_apis.py) supplies the external data API names for the current turn in JSON and the final stream event.

## Key Decisions & Context

Replays still require complete daily bars, a matching calendar across the universe, and lookback plus one session for the next-open fill. Windows with a split or stock dividend are rejected because the simulation cannot adjust share counts yet. The API footer includes outbound SEC EDGAR, Finnhub, and Massive calls, including attempts that failed when the turn still produced an answer. Prior-turn citations can remain visible on follow-ups.

## Known Gotchas, Blockers & Environment Issues

Massive returned history in isolated checks but throttled a burst of replays and chart requests. The updated API surfaced its rate-limit error, and the quality/value and sentiment replays both succeeded when retried with a smaller request set. Alpaca returned history for 1D, 1W, YTD, and ALL.

## Next Steps (Handoff Checklist)

* [x] Run backend unit tests, frontend rendering tests, production build, and Astryx doctor.
* [x] Verify all four strategy types live and confirm Phil reports a SEC lookup followed by a turn without a data API call.
