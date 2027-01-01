# Market Radar news provider setup

## Recommended first API: GNews

GNews adds a second discovery path alongside the publisher-owned RSS feeds. It returns the publisher name, original article URL, headline, description and provider-reported publication time. Market Radar keeps those source details and does not present GNews as the original publisher.

### 1. Create an account

- Sign up: https://gnews.io/register
- API documentation: https://gnews.io/docs/top-headlines-endpoint
- Pricing and plan limits: https://gnews.io/pricing

The current Free plan is limited to 100 requests/day, returns up to 10 articles/request, delays articles by 12 hours and is for non-commercial use. It will not improve breaking-news speed.

The Essential plan currently lists $49/month, 1,000 requests/day, up to 25 articles/request and real-time article availability for commercial projects. It includes a 10-day trial. Check the current terms before starting a trial or subscription.

### 2. Add the key to the backend

In the Render dashboard, open the **Market Radar API** service, then Environment. Add these variables:

| Variable | Value |
|---|---|
| `GNEWS_API_KEY` | Your private API key |
| `GNEWS_POLL_INTERVAL_SECONDS` | `100` |
| `GNEWS_MAX_ARTICLES` | `25` |
| `GNEWS_CATEGORY` | `general` |

Optional: set `GNEWS_QUERY` to adjust the search terms. The default query covers markets, economy, central banks, inflation, oil, sanctions, crypto, stocks, tariffs and war.

A 100-second interval uses about 864 requests/day, below the Essential plan's 1,000-request daily limit. Do not lower it without checking your plan quota.

For a Free-plan integration test only, use `GNEWS_POLL_INTERVAL_SECONDS=1000` and `GNEWS_MAX_ARTICLES=10`. That stays below 100 requests/day, but the 12-hour delay makes it unsuitable for live news.

### 3. Keep the key private

- Put the key only in the backend Render environment.
- Never use a `NEXT_PUBLIC_*` variable for this key.
- Never commit it to GitHub or paste it into frontend code.
- Do not send the key in chat. Tell the maintainer once it has been added to Render.

### 4. What the integration does

- Starts automatically when `GNEWS_API_KEY` exists.
- Polls GNews independently of RSS, so a slow RSS publisher does not block it.
- Keeps the publisher name and original article URL.
- Uses provider-reported publication time for sorting.
- Deduplicates against stories already stored.
- Backs off on quota and rate-limit responses.

This is a REST polling integration, not a push stream. If Market Radar later needs push delivery, NewsData.io offers a WebSocket news stream, but its real-time paid tier currently starts at a substantially higher price and charges credits per delivered article. Do not enable a broad stream before setting strict filters and a credit budget.
