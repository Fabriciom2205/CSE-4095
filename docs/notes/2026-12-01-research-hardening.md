# Worklog — Proposal and research hardening

* **Date** — 2026-12-01
* **Contributor / Agent** — Codex
* **Branch** — `possible-final-version`
* **Status** — Completed locally

## Objective

Bound proposal and Google Gen AI requests, clear stale research citations, and validate SEC documents and frontend links at the point of use.

## Changes Implemented

* The [proposal route](../../python-brain/api.py) uses a 90-second deadline and returns HTTP 504 if it expires. The [ADK event runner](../../python-brain/adk_runtime.py) also bounds proposal model runs. Figure disclosures, quotes, statement visuals, and price charts mark their turn as a fresh citation lookup.
* The [shared Google Gen AI factory](../../python-brain/google_client.py) sets a 30-second HTTP timeout. The [MCP tools](../../python-brain/mcp_server.py) close per-call clients and remove hidden inline XBRL headers and inline `display:none` elements from filing excerpts.
* [Linked filing sections](../../python-brain/filing_sections.py), [earnings exhibit discovery, and earnings table extraction](../../python-brain/sec_earnings.py) reject documents above 10 million characters before parsing.
* [Phil citations](../../frontend/src/PhilChat.tsx), [research visual sources](../../frontend/src/ResearchVisualCard.tsx), and [filing results](../../frontend/src/App.tsx) use a shared [HTTP and HTTPS URL check](../../frontend/src/safeHttpUrl.ts).

## Key Decisions & Context

The proposal deadline covers session lookup, evidence retrieval, model generation, and portfolio checks. Citation resets preserve evidence collected elsewhere in the same turn. The HTML limit measures decoded characters already held in memory.

## Known Gotchas, Blockers & Environment Issues

The proposal deadline can end the request while a synchronous provider read already running in a worker thread finishes under its own timeout. Local checks use mocked providers and SQLite sessions.

## Next Steps (Handoff Checklist)

* [x] Run backend regression tests, frontend tests, the production build, and the Astryx build check.
