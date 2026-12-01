# Worklog: Local Google Cloud CLI and SQL Proxy

* **Date:** 2026-11-25
* **Contributor / Agent:** Codex
* **Branch:** main
* **Status:** Completed locally

## Objective

Install the local Google Cloud command-line tools needed for the project setup.

## Changes Implemented

* Installed Google Cloud CLI 594.0.1 with Homebrew.
* Installed Cloud SQL Auth Proxy 2.28.1 with Homebrew.
* Confirmed both commands are available in the shell.

## Key Decisions & Context

The user completed ADC sign-in and set `fintech-showcase-mfund-2026` as its quota project. ADC credentials are separate from the active `gcloud` CLI account.

## Known Gotchas, Blockers & Environment Issues

`gcloud sql instances list` cannot run until a CLI account is selected with `gcloud auth login`. Repository notes identify the database instance as `mfund-instance`; its region and full connection name still need to be read from the project.

## Next Steps (Handoff Checklist)

* [ ] Run `gcloud auth login` with an account that has project access.
* [ ] Look up the instance connection name, then start `cloud-sql-proxy` with it.
