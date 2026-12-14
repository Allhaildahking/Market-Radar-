# Connector foundation and live intelligence

The first principle is **source-first publication**: once a monitored source publishes an item and the collector receives it, Market Radar publishes it immediately with attribution. It does not wait for a major news outlet or an independent confirmation. Later coverage is attached as additional context; it never blocks the first alert.

## Backend and streaming

- `/api/news`: persisted recent stories
- `/api/stream`: sequenced Server-Sent Events with reconnect replay using Last-Event-ID
- `/api/events`: recent event envelope
- `/api/sources`: connector health
- `/api/latency`: internal processing measurements
- `/health`: process, source, stream and latency diagnostics

The browser receives news, calendar and liquidation event types over the same stream. The stream uses bounded per-client queues and drops the oldest queued packet on overflow rather than blocking ingestion. SSE heartbeat frames carry a server-emission timestamp; the terminal displays event-to-browser receipt time in milliseconds. This measures delivery after the backend emits an event, not the time between the original X/news post and our collector receiving it.

## Neon idle-compute behavior

Ticker snapshots are process-memory only; the latest quote per symbol is served from the EventHub cache and is not written to PostgreSQL. Health checks, source-health polling, dashboard snapshots, SSE heartbeats, and SSE reconnect replay use process caches and do not query Neon. News and meaningful calendar changes update the process cache immediately and are written to PostgreSQL in the 30-minute batch. Explicit Telegram alert/outbox writes remain immediate for durable alert tracking. Lower-priority stream history, source-fetch metadata, story enrichment updates, and Telegram delivery-state changes are also coalesced into that transaction. Seven-day stream-event cleanup runs as part of the batch, not as a separate hourly database poll. A graceful shutdown flushes pending writes; an abrupt process loss can discard up to 30 minutes of queued non-urgent news, calendar, and telemetry updates (collectors can repopulate them on the next fetch).

## X intelligence without a paid X API

X does not provide unrestricted free public timeline access. Configure `X_RSS_BRIDGE_URL` as a permitted RSS bridge URL template containing `{handle}`, and `X_WATCHLIST` as comma-separated public handles. The bridge's access, freshness, rate limits and terms determine coverage. Direct login scraping and access-control bypass are not used. The X adapter publishes source-attributed posts as soon as they arrive from the bridge.

## Cross-web discovery

The GDELT DOC API adapter runs free article discovery queries and publishes matching publisher coverage as separate source events. New X watchlist posts also enqueue a targeted headline search; the queue wakes the discovery worker without delaying the original alert. A one-second spacing guard is used between targeted searches. This is a discovery layer, not a guarantee of instant web-wide coverage: publisher indexing can lag the original publication, and the API may take longer to respond. Static discovery queries run on a slower cadence.


## Push ingestion for low-latency sources

`POST /api/ingest` accepts source-attributed JSON events from permitted webhook or bridge integrations. Configure a long random `INGEST_BEARER_TOKEN`; requests must send `Authorization: Bearer <token>`. The endpoint validates title, source and an HTTP(S) original link, deduplicates, publishes immediately, then queues targeted GDELT discovery for X events. This lets a source bridge push events instead of waiting for RSS polling. It does not grant X access by itself; the upstream source must support permitted push delivery.

## Cross-source story matching

When another publisher reports a similar headline, a lightweight local matcher compares recent titles and links the coverage to the original story. The first source event is emitted before this matching work begins. Later matches arrive as `story_update` events and are visible in the story drawer. Similarity is a discovery hint only: it does not prove that the underlying claim is true, and syndicated copies may not be independent reporting.

## Economic calendar

The initial adapter reads the official BLS release schedule and publishes candidate release events with source attribution. Actual, forecast and previous remain null unless an official release supplies those values. The HTML parser still requires fixture/live markup validation. Add separate official adapters for BEA, Census and central banks.

## Liquidations

Binance USD-M public force-order WebSocket is connected without credentials. Its all-market stream is sampled/aggregated and is not a complete exchange-wide tape. Other exchanges need their own documented public streams and normalization adapters.

## Latency contract

The sub-second target applies to **internal receive → normalize/classify → event fanout → browser delivery** after an upstream event reaches our process. It does not apply to the time an outside platform takes to publish, expose or index that event. `/api/latency` reports measured internal stages; do not claim the one-second target until measured under realistic deployment load.

## Production notes

SQLite and an in-process event hub are a single-instance prototype. Horizontal scaling needs durable shared storage and a shared pub/sub broker. Configure explicit `MARKET_RADAR_CORS_ORIGINS` values in production, add API rate limiting and authentication before exposing private operational endpoints, and use an always-on worker.
