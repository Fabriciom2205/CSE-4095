# Worklog: Historical filings and price charts in Phil

* **Date:** 2026-11-25
* **Contributor / Agent:** Codex
* **Branch:** main
* **Status:** Completed

## Objective

Restore the filing summary text and let Phil build a price chart for a documented company event when the news provider is unavailable.

## Changes Implemented

* Preserve the text immediately after Markdown headings and label citations with the source, date, and accession.
* Apply inclusive filing date bounds in EDGAR. Report the coverage cap for requests with more than ten matching 8-Ks or four filings of another form.
* Return a recoverable error from the news tool when Finnhub is unreachable. Give the research agent the current date so it can verify recent events in EDGAR.
* Build stock price charts from Massive split-adjusted daily closes and render them with the existing price chart.

## Key Decisions & Context

The historical filing lookup uses calendar filing dates and includes fiscal report dates when available. Leadership event dates come from official filings. The chart uses available trading days and displays the actual date range.

## Known Gotchas, Blockers & Environment Issues

Price charts accept up to 92 calendar days and require two trading closes. Filings are summarized from bounded excerpts of their primary documents.

## Next Steps (Handoff Checklist)

* [x] Pass backend and frontend regression checks and verify the production build.
* [x] Exercise the 2025 summary and leadership price chart in one live conversation with Finnhub news forced to fail.
* [ ] Restart the local demo launcher to pick up the API changes.
