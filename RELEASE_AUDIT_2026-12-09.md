# Market Radar — Release Audit

**Date:** 9 December 2026  
**Audited branches:** `main` and `feat/terminal-foundation`

## Completed cleanup

- Merged PR #51: major-event scoring, durable Telegram outbox, retry worker, atomic story/alert persistence, discovery queue acknowledgement and source-health corrections.
- Merged PR #54: Dossier intelligence foundation v1.1 contracts, migrations, immutable snapshot adapter and verified user-scoped record helpers.
- Closed PR #52 and PR #53 as superseded glassmorphism redesigns.
- Replaced the dark glass stylesheet with the warm-paper editorial system across the news page and data modules.
- Removed the dark-mode state and theme controls from both primary and module pages.
- Updated both READMEs and expanded ignore rules for Node/Next build output and local secrets.
- Merged the release tree into `main`; no open PRs remain.

## Verification

- Feature-branch CI for commit `3edb54d` passed: Python tests, Python dependency audit, npm audit, TypeScript check and Next.js build.
- Render web and API deployments for `3edb54d` both completed successfully.
- The web process log reported Next.js ready.
- Main-branch CI for the merge commit was still running at the time of this report.

## Findings still requiring work

### P0 — Production database is not configured

The Render API service's environment-variable key list does **not** contain `DATABASE_URL`. The running service therefore falls back to local SQLite. The Render services are on the Free plan, and local filesystems are ephemeral. Historical records can be lost on instance replacement or redeploy.

**Required:** provision/connect the managed PostgreSQL database, set the API-only `DATABASE_URL`, run and verify the planned migrations, then prove backup/restore. Do not claim production persistence is durable until this is done.

### P0 — Source coverage is degraded

Current API logs show BLS RSS and HTML fallbacks returning HTTP 403, the alternate BLS schedule endpoint returning 404, and FRED Blog timing out. These are upstream/source-availability problems, not a frontend styling issue. The terminal must continue to show source degradation honestly; do not mark those feeds healthy or synthesize missing release data.

**Required:** validate supported official endpoints, repair or replace blocked fallbacks, and add source-contract tests before treating BLS/FRED coverage as reliable.

### P1 — No committed npm lockfile

The repository has no `package-lock.json`. CI and the Render build currently use `npm install`, so frontend dependency resolution is not fully reproducible. The documentation intentionally uses `npm install` until a real lockfile is generated and committed. Do not switch to `npm ci` before that.

**Required:** generate and commit a valid npm lockfile, then switch CI and Render to `npm ci`.

### P1 — Dossier is foundation, not a finished feature

The migrations, contracts, snapshot adapters and private record helpers are foundations only. There are no complete user-facing Dossier endpoints, production auth-provider integration or configured durable snapshot provider yet.

**Required:** integrate verified server auth, user-scoped API routes, durable object storage, revision/event delivery and the Dossier UI. Do not run production migrations as part of a code-only merge.

### P1 — Worker/API process coupling and hosting limits

Collectors, WebSockets and API/SSE still share a process. Free Render services may sleep. Public RSS, GDELT and supported exchange streams do not provide licensed institutional coverage or guaranteed sub-second delivery.

**Required:** configure shared durable storage first, then separate ingestion workers, add monitoring/retention/restore drills and measure source-to-detection latency.

## Release statement

The project is an **institutional-style market-monitoring terminal**, not an institutional-grade data service. The UI redesign and repository consolidation are deployed; production persistence, BLS/FRED coverage, lockfile reproducibility and the full Dossier workflow remain open engineering work.
