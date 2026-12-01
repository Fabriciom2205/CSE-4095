# Worklog — Shared Phil research workflow

* **Date:** 2026-11-30
* **Contributor / Agent:** Codex
* **Branch:** main
* **Status:** Completed

## Objective

Remove prompt-specific routing and improve latency across Phil's research questions.

## Changes Implemented

* [Research runtime](../../python-brain/adk_runtime.py) sends every question through the same agent. The agent chooses direct evidence tools and can group independent calls in one round. The runtime bounds research turns and retries a provider stream once without streaming if it stalls before returning its first response.
* [SEC statements](../../python-brain/sec_statements.py) can derive quarterly cash flow from matching year-to-date figures. [SEC earnings exhibits](../../python-brain/sec_earnings.py) can supply revenue, operating income, and net income for the latest quarterly USD income statement. The statement reader uses this coverage for prose answers and visual requests.
* [HTTP research](../../python-brain/api.py) reports timeouts through JSON and the final stream error event. [ADR 0005](../decisions/0005-phase-5-api-and-agent-runtime.md#research-execution-amendment-2026-11-30) records the execution decision.

## Key Decisions & Context

A typical lookup uses one model call to select a typed tool and one to synthesize its results. Conceptual questions can complete in one call. Independent lookups use direct calls without nested research agents. Math calculations and source attribution continue through the same research session.

## Known Gotchas, Blockers & Environment Issues

Model provider response times vary. Research runs have a 35-second deadline, including time to acquire the session lock. Earnings exhibits supply figures only when the consolidated statement, quarter, scale, and line values can be verified. The statement tool reports gaps when a newer exhibit cannot supply the requested values.

## Next Steps (Handoff Checklist)

* [x] Run the offline backend suite. 125 passed and 16 opt-in tests were skipped.
* [x] Verify six live streaming questions. The original NVIDIA request took 6.31 seconds and two model calls. An income-statement rephrasing recovered from a stalled model stream in 19.63 seconds. Apple cash flow took 7.33 seconds, a two-company quote comparison took 8.03 seconds, a fiscal-quarter definition took 1.72 seconds, and sample standard deviation took 4.80 seconds.
