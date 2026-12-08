# Worklog — Local audited paper execution configuration

* **Date** — 2026-12-02
* **Contributor / Agent** — Codex
* **Branch** — `possible-final-version`
* **Status** — Diagnosis complete

## Objective

Identify the cause of the local missing DSN message.

## Changes Implemented

Verified that the local environment file does not set `MONROE_PORTFOLIO_DSN` and that the [ledger connection](../../python-brain/portfolio_store.py) rejects the operation before connecting to PostgreSQL.

## Key Decisions & Context

The [database setup](../POSTGRESQL.md#audited-paper-execution) requires a dedicated executor login and the portfolio audit schema. The Cloud SQL proxy startup check only confirms the listener is up.

The [Cloud SQL migration worklog](2026-11-17-cloud-sql-migration-access.md) confirms the existing project database is `monroe_fund` on `mfund-instance`. The [environment template](../../.env.example) names `portfolio_executor` as the example login for that database. The demo launcher defaults to `127.0.0.1:5434`, while the environment template shows port `5433`.

## Known Gotchas, Blockers & Environment Issues

The executor login, migration 004, grants, and risk limits have not been verified on the instance. Diagnosis required no database changes or paper orders.

## Next Steps (Handoff Checklist)

* [ ] Configure the intended audit database as tracked in the backlog using the [executor permission review](2026-12-02-paper-executor-permissions.md).
