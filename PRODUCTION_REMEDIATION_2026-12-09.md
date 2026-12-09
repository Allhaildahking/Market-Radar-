# Market Radar — Production Remediation

**Date:** 9 December 2026  
**Target branch:** `main`

## Changes in this remediation

- PostgreSQL startup now applies the checked-in intelligence foundation migration before ingestion; the Docker image includes the `migrations/` directory required by the migration runner.
- BLS employment actuals are requested in one documented Public Data API v1 multi-series POST rather than three separate single-series GET requests. API failure messages are surfaced.
- Added official BLS latest-number feeds for CPI, employment and PPI. The Federal Reserve monetary-policy RSS feed is a fallback for the all-press-release feed.
- Publisher RSS fallback handling now covers upstream 403, 404, 429 and common 5xx responses, labels fallback transport generically, and no longer mislabels non-BLS publisher material as BLS.
- The secondary FRED mirror now uses bounded exponential retry backoff and resets its retry window after the primary BLS feed recovers.
- Telegram outbox insertion is skipped unless both delivery credentials are configured. When delivery is enabled, pending alerts older than six hours are expired before delivery to prevent stale-alert bursts.
- Added tests for Telegram backlog expiry, disabled-delivery enqueue prevention and BLS batch extraction.
- Rebased the application palette around warm paper, ink, muted neutrals, catalyst red and measured green; normalized source-health, market-ticker, liquidation and shortcut surfaces to the editorial system.

## Still requires account-level configuration

- A paid Render PostgreSQL instance must be provisioned and attached to the API service. Render currently has no Postgres instance in this workspace. A free Postgres instance is temporary and does not meet the durability requirement.
- Telegram requires a real `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`; neither is currently configured on the API service.
- Render web and API services currently deploy from `feat/terminal-foundation`. The Git tree was identical to `main` at the last audit, but the service branch must be switched to `main` in Render.
- Upstream availability remains subject to publisher controls. BLS documents its RSS feeds and the Public Data API v1 multi-series POST interface; live source-health verification remains necessary after deployment.

## Safety

No production database is created or paid plan selected by this code change. No Telegram secret is committed. Do not announce durable production storage or Telegram delivery until account-level configuration and live checks succeed.
