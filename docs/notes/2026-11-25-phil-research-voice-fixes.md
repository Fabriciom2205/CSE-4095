# Worklog: Phil filing coverage and voice recovery

* **Date:** 2026-11-25
* **Contributor / Agent:** Codex
* **Branch:** main
* **Status:** Completed

## Objective

Keep asset navigation out of Phil conversations, cover each requested SEC form, and let voice input recover from a stalled transcription.

## Changes Implemented

* The frontend sends the question, session ID, and any requested visual. The selected asset stays on the investing screen.
* The research coordinator can fetch the latest primary EDGAR documents for several requested forms in one tool call. Each form returns dated excerpts and a source or an explicit retrieval error.
* Voice recording uses fresh audio buffers for each recording. Gemini and the API have a 30 second transcription deadline, with a 35 second browser deadline for the full request.

## Key Decisions & Context

The existing filing narrative tool only reads the annual report. The new tool queries EDGAR by form and leaves the model budget unchanged. A live streamed answer to the NVIDIA prompt cited the 10-K, 10-Q, and 8-K in two model calls. Two consecutive WAV uploads through the transcription endpoint both succeeded with Gemini.

## Known Gotchas, Blockers & Environment Issues

The filing tool summarizes excerpts from the primary document. Some 8-K details appear only in exhibits. Voice verification used generated speech and did not exercise the laptop microphone.

## Next Steps (Handoff Checklist)

* [x] Reproduce the failures before implementing the fixes.
* [x] Pass 124 backend tests with disposable PostgreSQL and pgvector, both frontend regression tests, the frontend production build, and Astryx Doctor.
* [ ] Restart the demo API and frontend to pick up the changes.
