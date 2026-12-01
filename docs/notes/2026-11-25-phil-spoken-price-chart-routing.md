# Worklog: Route spoken stock chart requests to market data

* **Date:** 2026-11-25
* **Contributor / Agent:** Codex
* **Branch:** main
* **Status:** Completed

## Objective

Handle the spoken NVIDIA price chart follow-up after the Apple filing summary.

## Changes Implemented

* Detect an explicit chart request after any comma in a spoken lead-in. Stock price requests enable the historical price chart tool.
* Search company news by date and topic first, with SEC event filings available to verify missing dates. Return daily closing prices to the model for comparisons and show the chart above its explanation.
* Support the latest filing per form inside a specified filing date range.

## Key Decisions & Context

The prior detector checked only the text after the first comma. The market chart belongs to the current question, so the Apple filing turn does not determine which visual is available for the NVIDIA follow-up.

## Known Gotchas, Blockers & Environment Issues

When news misses an essential date, Phil can still cite SEC disclosures for event verification. The chart data comes from Massive daily closes.

## Next Steps (Handoff Checklist)

* [x] Verify the Apple and NVIDIA prompts in one live API session. The NVIDIA turn returned a line chart with 29 trading closes and included news, EDGAR, and Massive evidence.
* [ ] Restart the local API and refresh the frontend for the demo.
