# Market Radar API security

## Trust boundaries

- Public GET endpoints are intentionally read-only. If `MARKET_RADAR_READ_TOKEN` is configured, API GET requests require a bearer token; the public terminal must then be configured to send it.
- Push ingestion is disabled unless `INGEST_BEARER_TOKEN` is set and requires constant-time bearer-token comparison.
- CORS is an origin policy, not authentication. Keep the production allowlist explicit.

## Webhook validation

- Ingested links must use public HTTP(S), cannot contain embedded credentials, local/private IP literals, local-only hostnames or nonstandard ports.
- Market Radar stores links but does not fetch webhook-provided URLs, so this validation is a browser-link trust boundary rather than an SSRF fetch filter.
- Publication timestamps must be timezone-aware ISO values within the previous 365 days and no more than ten minutes ahead.
- Text fields are length-bounded and control characters are stripped; `priority_source` must be a JSON boolean.
- The request body limit is 256 KiB.

## Response protections

- API responses set `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy` and a restrictive `Permissions-Policy`.
- HSTS is set when the request arrives over HTTPS.
- Read-token query parameters are rejected; use the Authorization header so tokens do not leak into browser history or request logs.

## Secret and dependency handling

- Keep `DATABASE_URL`, `TELEGRAM_BOT_TOKEN`, `INGEST_BEARER_TOKEN`, and any read token in Render's secret environment variables only.
- Keep `NEON_DIRECT_DATABASE_URL` in GitHub Actions secrets for the private backup workflow. Never put secrets in `NEXT_PUBLIC_*` variables, URLs, logs, issue comments or browser storage.
- CI runs `pip-audit` and `npm audit`. The current security-hardening branch adds input-validation and response-header tests; review every new public endpoint before deployment.
