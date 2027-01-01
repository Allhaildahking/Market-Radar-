# Market Radar Editorial Policy

## Publishing

- Every report remains a distinct publication with its own publisher, author/account, original URL, and original publication timestamp.
- Direct statements and social posts are quoted and attributed. Do not rewrite the speaker's words.
- For X posts from the configured `elonmusk` handle, the display attribution is "Elon Musk says". Other social accounts retain their handle attribution.
- Publisher reports may be rewritten only when a configured editorial model is available. The rewrite must preserve meaning, numbers, names, uncertainty, and attribution; direct quotations remain verbatim.
- Do not add public-facing labels such as "unverified", "not independently confirmed", or "source confidence" as a routine disclaimer.
- A source's identity establishes who made a statement; it does not establish that every factual claim in the statement is true.

## Disagreement

- Competing statements are published separately with clear attribution.
- Market Radar does not automatically decide which speaker is correct, suppress one side, or rewrite the disagreement into a consensus.
- Similar reports may be linked as related coverage, but each source item remains independently visible.
- Do not attach a warning badge merely because two sources disagree. Escalate editorial decisions to the operator when a manual decision is needed.

## Chronology and speed

- The main feed sorts by original publisher publication time, newest first.
- Discovery, first-seen, update, and processing times remain separate from publication time.
- RSS collection runs on a 20-second default cycle with a 15-second safety minimum. Provider backoff and retry-after headers always take precedence.
- SSE publishes new events immediately; the REST snapshot is a recovery path, not the live delivery mechanism.

## Sources and reuse

- Prefer publisher-owned feeds and official primary sources.
- Secondary aggregators are discovery-only and must preserve the publisher identity when supplied by the feed.
- CNN's legacy public RSS endpoints are stale; the CNN feed uses site-filtered Google News RSS as a secondary discovery route.
- Fox News RSS terms prohibit editing RSS content and limit its use. Market Radar therefore uses site-filtered secondary discovery instead of directly ingesting Fox's RSS feed.
- Daily Mail is ingested through its public news RSS feed. Original article links remain attached.
- No source is guaranteed real-time delivery. Polling frequency cannot force a publisher or index to publish faster.

## Operational boundary

Provider health, connection state, latency metrics, and ingestion diagnostics belong in operator tooling and are not displayed as public newsroom status labels.
