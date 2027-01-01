# Market Radar Editorial Policy

## Publishing

- Every report remains a distinct publication with its own publisher, author/account, original URL, and original publication timestamp.
- Direct statements and social posts are quoted and attributed. Do not rewrite the speaker's words.
- X RSS bridge posts are attributed to the supplied `@handle`; a configured handle is not treated as identity authentication. Bluesky posts retain their published handle attribution.
- Publisher reports may be rewritten only when a configured editorial model is available. The rewrite must preserve meaning, numbers, names, uncertainty, and attribution; direct quotations remain verbatim.
- Do not add public-facing labels such as "unverified", "not independently confirmed", or "source confidence" as a routine disclaimer.
- A source's identity establishes who made a statement; it does not establish that every factual claim in the statement is true.

## Disagreement

- Competing statements are published separately with clear attribution.
- Market Radar does not automatically decide which speaker is correct, suppress one side, or rewrite the disagreement into a consensus.
- Similar reports may be linked as related coverage, but each source item remains independently visible.
- Opposing-claim detection is a heuristic triage signal, not a truth classifier. When it fires, both items remain separate and the story detail shows both sources for operator review. No side is selected automatically.

## Chronology and speed

- The main feed sorts by publisher publication time when supplied. Secondary discovery feeds use their index timestamp as a fallback and record it separately; it must not be represented internally as the publisher timestamp.
- Discovery, first-seen, update, and processing times remain separate from publication time.
- RSS collection runs on a 15-second default cycle with a 15-second safety minimum. Provider backoff and retry-after headers always take precedence. The REST recovery snapshot refreshes every 10 seconds by default; SSE remains the immediate delivery path.
- SSE publishes new events immediately; the REST snapshot is a recovery path, not the live delivery mechanism.

## Sources and reuse

- Prefer publisher-owned feeds and official primary sources.
- Secondary aggregators are discovery-only and must preserve the publisher identity when supplied by the feed.
- CNN's legacy public RSS endpoints are stale; the CNN feed uses site-filtered Google News RSS as a secondary discovery route.
- Fox News RSS terms prohibit editing RSS content and limit its use. Market Radar therefore uses site-filtered secondary discovery instead of directly ingesting Fox's RSS feed.
- Daily Mail and NPR are ingested through their public RSS feeds. Reuters, Associated Press, CNN, Fox News, Axios and Politico are included through site-filtered Google News discovery; these are secondary discovery feeds, not direct publisher feeds. Original publisher names and article links are retained where supplied.
- No source is guaranteed real-time delivery. Polling frequency cannot force a publisher or index to publish faster.

## Operational boundary

Provider health, connection state, latency metrics, and ingestion diagnostics belong in operator tooling and are not displayed as public newsroom status labels.


## API provider policy
- GNews is an optional secondary discovery provider. It is disabled until `GNEWS_API_KEY` is configured.
- The safe default polls every 15 minutes to stay within the free plan's 100-request/day ceiling. The free plan is delayed by 12 hours and non-commercial; it is not a live-news solution.
- For paid real-time use, the Essential plan currently lists 1,000 requests/day. Set `GNEWS_POLL_INTERVAL_SECONDS=100` and `GNEWS_MAX_ARTICLES=25` to stay below that request budget with a small margin.
- Keep provider API keys on the backend only. Never place them in `NEXT_PUBLIC_*` variables or frontend code.
- Third-party API stories retain the publisher name and original article URL. They are discovery results, not primary-source verification.
