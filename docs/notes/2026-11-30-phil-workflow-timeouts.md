# Worklog — Phil workflow timeouts

* **Date:** 2026-11-30
* **Contributor / Agent:** Codex
* **Branch:** main
* **Status:** Completed

## Objective

Diagnose the reported research timeout and model-list request, then improve recovery in Phil's shared research workflow.

## Changes Implemented

* [Research runtime](../../python-brain/adk_runtime.py) bounds tool reads, skips exact repeats per turn, and reserves time for an answer. The synthesis step removes tool declarations and dispatch entries. A stalled provider stream can retry without streaming before any useful output reaches the runtime. If synthesis still stalls, the runtime can render verified calculator, quote, and statement results directly.
* [SEC filing lookup](../../python-brain/sec_client.py) supports filing-item filtering. The existing research filing tool can retrieve bounded Item 2.02 earnings exhibits for issuer-reported figures outside the typed statement lines. It also includes exhibits for matching earnings filings during ordinary 8-K lookups. [Statement validation](../../python-brain/research_visuals.py) rejects unsupported lines before a provider call.
* [API and filing tests](../../python-brain/tests/test_api.py) cover the shared controls and exhibit links. [ADR 0005](../decisions/0005-phase-5-api-and-agent-runtime.md#research-execution-amendment-2026-11-30) records the current limits.

## Key Decisions & Context

The running local API returned 200 at `/health` and 404 at `/v1/models`. Its research stream reached the Gemini generation endpoint separately. The exact reported question timed out on the running instance. An instrumented reproduction also hit the eight-call ceiling after an unsupported XBRL line led to recurring filing and narrative calls. The 404 is consistent with a client probing a model-list route outside Monroe's API contract. The caller that produced the user's original probe was not established.

## Known Gotchas, Blockers & Environment Issues

Provider times vary and complex turns still have a 35-second deadline. The user-started local backend was running without reload when inspected. The fresh-code verification used an isolated FastAPI instance with temporary in-memory sessions.

## Next Steps (Handoff Checklist)

* [x] Compare local access status with the upstream trace. The original running process timed out at about 36 seconds. An intermediate run returned incomplete figures. The final build returned all three issuer-reported values in 19.52 seconds.
* [x] Verify the reported request and representative SEC, quote, and calculator prompts through the shared workflow.
* [x] Run the backend unit suite. 129 passed and 16 opt-in tests were skipped.
