# Worklog — Paper execution database permissions

* **Date** — 2026-12-02
* **Contributor / Agent** — Codex
* **Branch** — `possible-final-version`
* **Status** — Review complete

## Objective

Identify the PostgreSQL grants required for the paper execution login.

## Changes Implemented

Reviewed the [ledger queries](../../python-brain/portfolio_store.py) against the [documented grants](../POSTGRESQL.md#audited-paper-execution).

## Key Decisions & Context

Use a dedicated PostgreSQL login. The ledger reads risk limits and updates only the account fields it synchronizes and the decision fields it reconciles. The proxy uses separate Google Cloud credentials.

## Known Gotchas, Blockers & Environment Issues

The grants were reviewed against source. Database provisioning and live verification remain open.

## Next Steps (Handoff Checklist)

* [ ] Verify migrations 003 and 004 and provision the dedicated login while connected to [the intended execution database](2026-12-02-paper-execution-schema.md).
