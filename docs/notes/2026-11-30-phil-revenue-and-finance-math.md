# Worklog — Phil quarterly revenue and finance math

* **Date:** 2026-11-30
* **Contributor / Agent:** Codex
* **Branch:** main
* **Status:** Completed

## Objective

Speed up Phil's latest-quarter revenue lookup and give Phil a deterministic calculator for common finance statistics.

## Changes Implemented

* [Research runtime](../../python-brain/adk_runtime.py) answers self-contained recent-quarter revenue requests directly and saves the exchange and citations to the same conversation. The research agent can also request typed statement data for other numerical filing questions.
* [Quarterly revenue](2026-11-30-phil-general-research.md) combines current SEC submissions and Company Facts, checks recent Item 2.02 earnings releases when a newer quarter may be available, and cites the exhibit when it supplies the amount.
* [Finance calculator](../../python-brain/finance_math.py) calculates sample and population dispersion, mean, annualized volatility, compounded return, percent change, and CAGR using decimal inputs.
* [Regression tests](../../python-brain/tests/test_research_calculations.py) cover the direct route, conversation history, the earnings exhibit, and calculator values and units.

## Key Decisions & Context

The direct route handles a single identified issuer, one to eight recent fiscal quarters, and a plain revenue request. Other questions continue through the research agent. Recent revenue reads SEC directly and keeps missing amounts explicit. The earnings release parser requires consolidated statement context, a recognized quarter and scale, and an unambiguous revenue amount.

## Known Gotchas, Blockers & Environment Issues

The structured SEC data for NVIDIA ended at July 26, 2026, during live verification. The October 25 quarter was present in the November 17 Form 8-K exhibit. Exhibit layouts vary, and when Phil finds an earnings release whose amount it cannot verify, the response flags the coverage gap.

## Next Steps (Handoff Checklist)

* [x] Benchmark the exact reported prompt. The original stream took 86.29 seconds and ended in an error after 12 model calls. The updated stream returned the three latest amounts in 1.27 seconds with zero model calls.
* [x] Verify sample standard deviation from user-supplied returns and from a follow-up that reuses the three revenue figures. The live calculator returned 1 percentage point and about USD 17.18 billion respectively.
* [x] Run backend tests. 124 passed and 16 opt-in tests were skipped.
