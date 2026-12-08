# Worklog — Remove buying power from Investing

* **Date** — 2026-12-02
* **Contributor / Agent** — Codex
* **Branch** — `possible-final-version`
* **Status** — Completed

## Objective

Remove the Buying Power metric from the frontend.

## Changes Implemented

* [App.tsx](../../frontend/src/App.tsx) removes the card and its frontend type field. The summary grid fits the three remaining cards.
* [Frontend README](../../frontend/README.md) reflects the metrics shown on the Investing page.

## Key Decisions & Context

The change is scoped to the frontend.

## Known Gotchas, Blockers & Environment Issues

The production build, Astryx doctor, and all seven frontend tests passed. Verification used the local build and test suite.

## Next Steps (Handoff Checklist)

* [x] Verify the frontend build and test suite.
