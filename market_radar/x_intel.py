"""Source-first X watchlist ingestion through permitted RSS bridges.

Only posts with a trustworthy original publication timestamp inside the live
window are published. Discovery time is never substituted for publication time.
"""
import asyncio
import logging
import os
import re
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit
import feedparser
from .collector import normalize, published_is_fresh
from .intelligence import source_event
from .cross_source import publish_source_event
from .latency import metrics
from .classifier import is_market_relevant

log = logging.getLogger("market_radar.x")


def rewrite_x_headline(title, summary=""):
    """Turn noisy X alert wording into a concise, attributed market headline."""
    raw = re.sub(r"https?://\S+", "", (title or "")).strip()
    raw = re.sub(r"^[\W_]*(?:just in|breaking|alert)\s*[:：-]?\s*", "", raw, flags=re.IGNORECASE)
    raw = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF]", " ", raw)
    raw = re.sub(r"\s+", " ", raw).strip(" .,:;|-")
    # Common on-chain transfer alert: rewrite the event, not the social post.
    transfer = re.search(
        r"(?P<amount>[\d,.]+)\s*\$?(?P<asset>BTC|ETH|SOL|XRP|USDT|USDC)\b"
        r".{0,100}?\((?P<usd>[$]?[\d,.]+\s*(?:USD)?)\)"
        r".{0,100}?transferred?\s+from\s+(?P<source>.+?)\s+to\s+(?P<dest>[^.]+)",
        raw, re.IGNORECASE,
    )
    if transfer:
        amount = transfer.group("amount").replace(",", "")
        usd = transfer.group("usd").replace("USD", "").strip()
        usd = usd if usd.startswith("$") else "$" + usd
        source = re.sub(r"\s+", " ", transfer.group("source")).strip()
        dest = re.sub(r"\s+", " ", transfer.group("dest")).strip()
        return f"{source.capitalize()} transfers {amount} {transfer.group('asset').upper()} worth {usd} to {dest}"
    # Strip social-post decoration and links even when no safe rewrite template matches.
    return raw[:220] if raw else (summary or "Market update")[:220]


def _original_x_url(value):
    """Convert known Nitter mirror links to the corresponding X URL."""
    parts = urlsplit((value or "").strip())
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        return value
    host = parts.netloc.lower()
    if host.startswith("nitter.") or host in {"nitter.net", "nitter.privacydev.net"}:
        return urlunsplit(("https", "x.com", parts.path, parts.query, ""))
    return value


class XIntel:
    def __init__(self, session, store, hub, discovery=None):
        self.session, self.store, self.hub = session, store, hub
        self.discovery = discovery
        self.template = os.getenv("X_RSS_BRIDGE_URL", "").strip()
        self.handles = [x.strip().lstrip("@") for x in os.getenv("X_WATCHLIST", "").split(",") if x.strip()]
        self.official_handles = {x.strip().lstrip("@").lower() for x in os.getenv("X_OFFICIAL_HANDLES", "").split(",") if x.strip()}
        self.interval = max(5, int(os.getenv("X_POLL_INTERVAL_SECONDS", "15")))
        self.max_age_hours = max(1, int(os.getenv("X_MAX_AGE_HOURS", "24")))
        self.enabled = bool(
            self.template and self.handles
            and os.getenv("X_INTEL_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"}
        )
        self.last_success = None
        self.last_error = None
        self.published = 0
        self.rejected_stale = 0
        self.rejected_undated = 0
        self.rejected_irrelevant = 0
        self.last_post_at = None
        self.source_health = {}

    async def run(self):
        if not self.enabled:
            log.warning("X bridge disabled; configure X_RSS_BRIDGE_URL and X_WATCHLIST.")
            return
        while True:
            cycle_errors = []
            for handle in self.handles:
                started = time.perf_counter()
                try:
                    url = self.template.format(handle=handle)
                    async with self.session.get(url, headers={"User-Agent": "MarketRadar/1.0 (permitted RSS reader)"}) as response:
                        response.raise_for_status()
                        parsed = feedparser.parse(await response.read())
                    for entry in reversed(parsed.entries):
                        item = normalize("X @" + handle, entry)
                        if not item:
                            continue
                        published = item.get("published")
                        if not published:
                            self.rejected_undated += 1
                            continue
                        if not published_is_fresh(published, self.max_age_hours):
                            self.rejected_stale += 1
                            continue
                        if not is_market_relevant(item.get("title", ""), item.get("summary", "")):
                            self.rejected_irrelevant += 1
                            continue
                        if self.store.has_seen(item["id"]):
                            continue
                        item["link"] = _original_x_url(item.get("link"))
                        item["original_x_text"] = item.get("title", "")
                        item["title"] = rewrite_x_headline(item.get("title", ""), item.get("summary", ""))
                        item.update({
                            "category": "Social",
                            "platform": "x",
                            "author": handle,
                            "source_url": item["link"],
                            "source_timestamp": published,
                            "source_freshness": "original_timestamp_verified",
                        })
                        is_official = handle.lower() in self.official_handles
                        event = source_event(item, "configured_official_x_account" if is_official else "x_watchlist_account")
                        event["account_class"] = "configured_official" if is_official else "watchlist"
                        event["verification_status"] = "ACCOUNT_CONFIGURED_AS_OFFICIAL_SOURCE" if is_official else "SOURCE_ATTRIBUTED_COMMENTARY"
                        event["priority_source"] = is_official
                        if is_official:
                            event["priority_reason"] = "Configured official primary-source account"
                        await publish_source_event(event, self.store, self.hub)
                        if self.discovery:
                            self.discovery.enqueue(event)
                        self.published += 1
                        self.last_post_at = published
                    self.last_success = datetime.now(timezone.utc).isoformat()
                    self.source_health[handle] = {
                        "status": "ok", "last_success": self.last_success,
                        "published": self.published, "last_error": None,
                    }
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    error = str(exc)[:240]
                    cycle_errors.append(f"{handle}: {error}")
                    prior = self.source_health.get(handle, {})
                    self.source_health[handle] = {
                        **prior, "status": "error", "last_error": error,
                    }
                    log.warning("X bridge %s failed: %s", handle, exc)
                finally:
                    metrics.record("x_source_poll", (time.perf_counter() - started) * 1000)
            # A success from one handle must not hide a failure from another.
            self.last_error = "; ".join(cycle_errors)[:300] if cycle_errors else None
            await asyncio.sleep(self.interval)

    def status(self):
        state = (
            "error" if self.enabled and self.last_error else
            "connected" if self.enabled and self.last_success else
            "connecting" if self.enabled else
            "not_configured" if not self.template else
            "watchlist_missing" if not self.handles else "disabled"
        )
        message = (
            "One or more X watchlist polls failed; inspect per-handle source health and the last error."
            if self.enabled and self.last_error else
            "RSS bridge reachable; only timestamped original posts inside the live window are admitted."
            if self.enabled and self.last_success else
            "Bridge configured; waiting for first successful poll."
            if self.enabled else
            "RSS bridge URL is missing. X does not provide a public unauthenticated timeline feed; configure a permitted bridge to ingest posts."
            if not self.template else
            "X watchlist is empty. Add account handles to X_WATCHLIST."
            if not self.handles else
            "X ingestion is intentionally disabled. Set X_INTEL_ENABLED=true only after validating the RSS bridge."
        )
        return {
            "enabled": self.enabled,
            "state": state,
            "bridge_configured": bool(self.template),
            "watchlist_configured": bool(self.handles),
            "configuration_message": message,
            "handles": self.handles if self.enabled else [],
            "configured_official_handles": sorted(self.official_handles),
            "interval_seconds": self.interval,
            "max_age_hours": self.max_age_hours,
            "last_success": self.last_success,
            "last_post_at": self.last_post_at,
            "last_error": self.last_error,
            "published": self.published,
            "rejected_stale": self.rejected_stale,
            "rejected_undated": self.rejected_undated,
            "rejected_irrelevant": self.rejected_irrelevant,
            "source_health": self.source_health,
        }
