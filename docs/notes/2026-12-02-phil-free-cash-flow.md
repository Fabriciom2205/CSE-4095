# Worklog — Phil quarterly free cash flow

* **Date** — 2026-12-02
* **Contributor / Agent** — Codex
* **Branch** — `possible-final-version`
* **Status** — Completed locally

## Objective

Answer the latest quarterly free cash flow request from issuer disclosures, use readable dollar amounts, and prevent further tool dispatch after the research cutoff.

## Changes Implemented

* The [research runtime](../../python-brain/adk_runtime.py) offers one lookup for the requested number of fiscal quarters, reads Item 2.02 exhibits in parallel, and includes a citation and formatted USD amount per quarter.
* The [earnings parser](../../python-brain/sec_earnings.py) reads the reported free cash flow line in the GAAP reconciliation, including EDGAR exhibits split across a page break.
* The runtime uses verified evidence if the model emits another function call during final synthesis. New citation state events use the research agent as their author.

## Key Decisions & Context

The lookup uses the issuer's reported definition and reads the current quarter from each release. It gives partial coverage when some releases cannot be verified. The live NVIDIA run returned $43.777 billion, $21.341 billion, and $48.554 billion for fiscal Q3, Q2, and Q1 of 2027 in 8.6 seconds across two model calls.

## Known Gotchas, Blockers & Environment Issues

The live check used current workspace code, Vertex AI, EDGAR, and an in-memory session. Earlier conversations may still contain citation state events recorded under the `system` author.

## Next Steps (Handoff Checklist)

* [x] Verify the exact NVIDIA question with live providers and run the backend suite.
