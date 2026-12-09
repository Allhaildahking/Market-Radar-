# Market Radar — Release Audit

**Date:** 9 December 2026  
**Audited branch:** `feat/terminal-foundation`

## Completed cleanup

- Merged PR #51: major central-bank and crypto-event scoring, durable Telegram outbox, retry worker, atomic story/alert persistence, discovery queue acknowledgement and source-health corrections.
- Closed PR #52 and PR #53. Both were duplicate glassmorphism redesigns and conflicted with the approved paper editorial direction.
- Removed the dark-mode state and theme switch from the primary terminal.
- Restored a clean pre-glass stylesheet baseline and applied a single warm-paper editorial system.
- Replaced stale README claims with the current architecture and deployment limitations.

## Verified repository state before this cleanup

- The deployed branch was `feat/terminal-foundation`.
- Its latest pre-cleanup CI run for the dossier foundation completed successfully.
- PR #51 had successful Python and frontend checks and was clean/mergeable after retargeting to the deployed branch.
- The two glassmorphism PRs were open and had not been merged.

## Current known engineering constraints

1. **Production persistence is not proven durable.** Render services have been described as using SQLite without a verified production `DATABASE_URL`; free Render filesystems may be ephemeral.
2. **The dossier foundation is not a complete user-facing feature.** Its migrations, contracts, snapshot adapters and user-scoped record helpers are foundations only. Do not claim a live dossier workflow until endpoints, verified auth integration, persistence configuration and UI are implemented.
3. **Snapshot object storage needs a real durable provider.** The local adapter is development/test only.
4. **Market coverage is limited.** Public RSS, GDELT, optional X bridges and supported exchange streams do not provide complete institutional coverage or guaranteed sub-second delivery.
5. **Collector and API process coupling remains.** Separate workers only after shared durable storage is configured and validated.
6. **Production database migration is not authorized by code merge alone.** No production migration or data migration was run as part of this cleanup.

## Release verification still required after the commit

- GitHub Actions Python tests, dependency audit, TypeScript check, npm audit and Next.js production build.
- Render web and API deployment completion and health checks.
- Browser inspection at desktop and mobile widths to verify the paper theme and absence of blur/glass effects.
- Confirm the actual runtime database and persistence configuration before describing production storage as durable.
