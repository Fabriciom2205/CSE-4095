# Worklog: Start the local demo with one command

* **Date:** 2026-11-25
* **Contributor / Agent:** Codex
* **Branch:** main
* **Status:** Completed

## Objective

Start the Cloud SQL proxy, FastAPI, and Vite together on the demo laptop.

## Changes Implemented

* [Launcher](../../ops/start-local.sh) starts the three services, checks that each is ready, and stops the processes it started when the script exits.
* [Local setup guide](../LOCAL_SETUP.md) documents the command and its instance and port arguments.

## Key Decisions & Context

The proxy defaults to the current demo configuration on port 5434. The API and Vite listen on loopback. The launcher uses the existing virtual environment, Google credentials, and repository environment file.

## Known Gotchas, Blockers & Environment Issues

The API health check confirms startup and runtime configuration. Database credentials and provider access are exercised by the corresponding app features.

## Next Steps (Handoff Checklist)

* [x] Start all three demo services with the launcher.
* [ ] Use the launcher from the repository root for the next demo.
