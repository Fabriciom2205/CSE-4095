# Worklog — Phil news and strategy feedback

* **Date** — 2026-12-01
* **Contributor / Agent** — Codex
* **Branch** — main
* **Status** — Completed

## Objective

Use requested current news in Phil’s research follow-ups and make Strategies approachable through plain-language plan review.

## Changes Implemented

* [Research runtime](../../python-brain/adk_runtime.py) requests fresh news evidence for current-reporting and reported-conduct questions. Risk questions asking for both filings and news fetch annual filing evidence and company news together and then write the answer. News citations include headlines.
* [Market data](../../python-brain/market_data.py) ranks matches across the Finnhub response before applying the article cap and skips duplicate headlines in topic searches.
* [Strategies](../../frontend/src/StrategyReplay.tsx) opens with plan feedback and follow-ups, with manual replay settings available below. Plan feedback uses the [existing research endpoint](../../python-brain/api.py) and a separate conversation. Both interfaces share [stream and retry handling](../../frontend/src/usePhil.ts) and the [response renderer](../../frontend/src/PhilChat.tsx).

## Key Decisions & Context

The plan review explains how an idea maps to supported replay rules, calls out assumptions, and suggests a historical comparison. Users can open the replay settings to enter and run the simulation themselves. For mixed-source risk research, the first live attempt spent additional model rounds repeating lookups after both sources were available. The combined read keeps the filing and news evidence in a single tool response.

## Known Gotchas, Blockers & Environment Issues

Finnhub coverage is limited to its issuer feed and the requested date window. The model is instructed to identify coverage gaps and attribute reported allegations. Strategy examples are for historical simulation.

## Next Steps (Handoff Checklist)

* [x] Run backend tests (132 passed, 16 opt-in tests skipped) and frontend Phil tests (6 passed). The production build and Astryx doctor passed.
* [x] Exercise both flows through the authenticated streaming endpoint with temporary conversation storage. The mixed NVIDIA risk turn returned Finnhub and SEC citations. The named-executive follow-up returned current headline citations. The strategy follow-up retained its earlier simulation plan and explained the buy-and-hold baseline.
