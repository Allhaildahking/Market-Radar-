import aiohttp
from datetime import datetime, timezone
from html import escape

class TelegramRejected(RuntimeError):
    """Telegram returned a definite API rejection, not an ambiguous network result."""

def telegram_alert_eligibility(item, now=None):
    """Conservative Telegram gate. Terminal ingestion remains broader than alerts."""
    import re
    from datetime import datetime, timezone

    item = item if isinstance(item, dict) else {}
    title = str(item.get("title") or "").strip()
    summary = str(item.get("summary") or "").strip()
    source = str(item.get("source") or "").strip().lower()
    url = str(item.get("source_url") or item.get("link") or "").strip().lower()
    source_type = str(item.get("source_type") or "").lower()
    platform = str(item.get("platform") or "").lower()
    domain = url.split("//", 1)[-1].split("/", 1)[0].removeprefix("www.")
    official_domains = (
        "federalreserve.gov", "newyorkfed.org", "ecb.europa.eu",
        "bankofengland.co.uk", "boj.or.jp", "rba.gov.au", "rbnz.govt.nz",
        "bankofcanada.ca", "bis.org", "bls.gov", "bea.gov", "home.treasury.gov",
        "sec.gov", "cftc.gov", "opec.org", "imf.org", "worldbank.org",
        "ec.europa.eu", "gov.uk",
    )
    trusted_domains = (
        "reuters.com", "bloomberg.com", "ft.com", "wsj.com", "apnews.com",
        "cnbc.com", "marketwatch.com", "nytimes.com", "theguardian.com",
        "bbc.com", "bbc.co.uk", "coindesk.com", "cointelegraph.com",
    )
    trusted_names = (
        "reuters", "bloomberg", "financial times", "wall street journal",
        "associated press", "cnbc", "marketwatch", "the new york times",
        "the guardian", "bbc", "coindesk", "cointelegraph",
    )
    official = (
        any(domain == d or domain.endswith("." + d) for d in official_domains)
        or (bool(item.get("is_original_source")) and source_type in {
            "official_announcement", "official_economic_release",
            "official_social", "configured_official_x_account",
        })
        or str(item.get("verification_status") or "").upper() in {
            "OFFICIAL_PUBLISHER_PRIMARY_SOURCE", "VERIFIED_OFFICIAL_ACCOUNT",
        }
    )
    trusted = official or any(domain == d or domain.endswith("." + d) for d in trusted_domains) or any(
        name in source for name in trusted_names
    )
    social = platform in {"bluesky", "bsky", "x", "twitter"} or "bsky.social" in source or source.startswith(("x @", "twitter @"))
    if social and not official:
        return False, "unverified social account", False
    if not trusted:
        return False, "source is not on the trusted/official allowlist", False

    if not title or len(title) < 35:
        return False, "headline is too short or incomplete", False
    if re.search(r"\(\s*\d+\s*/\s*\d+\s*\)|\b(thread|part\s+\d+\s+of)\b|(?:^|\s)\.\.\.$", title, re.I):
        return False, "thread fragment", False
    words = re.findall(r"[a-z']+", (title + " " + summary).lower())
    english = {"the", "and", "for", "with", "from", "after", "before", "as", "to", "of", "in", "on", "by", "at", "is", "are", "has", "have", "will", "its", "new", "says", "said", "that", "this", "reports", "report", "publishes", "published", "consumer", "price", "prices", "index", "market", "markets", "rate", "rates", "economic", "growth", "announced", "announces", "cuts", "raises", "unexpectedly", "deal", "agreement", "government", "company", "shares", "oil", "inflation", "employment"}
    non_english = {"und", "nicht", "keine", "dass", "der", "die", "das", "mit", "für", "des", "ist", "sind", "ein", "eine", "los", "para", "por", "con", "una", "del", "que", "des", "est", "les", "une", "pour", "avec", "sono", "della", "che", "per", "una", "não", "uma", "dos", "das"}
    english_hits = sum(word in english for word in words)
    foreign_hits = sum(word in non_english for word in words)
    if foreign_hits >= 2 and foreign_hits > english_hits:
        return False, "non-English post", False
    if len(words) < 7 or english_hits == 0:
        return False, "fragment or language could not be validated as English", False

    from .events import as_utc
    stamp = None
    for published in (item.get("source_timestamp"), item.get("source_published_at"), item.get("published")):
        stamp = as_utc(published)
        if stamp:
            break
    if not stamp:
        return False, "publication timestamp missing or invalid", False
    now = now or datetime.now(timezone.utc)
    age = (now - stamp).total_seconds()
    if age < -300 or age > 600:
        return False, "publication timestamp missing, future-dated or older than 10 minutes", False

    text = (title + " " + summary).lower()
    action = re.search(r"\b(signs?|agrees? to|reaches?|announces?|publishes?|reports?|raises?|cuts?|hikes?|crashes?|slashes?|halts?|suspends?|defaults?|intervenes?|approves?|imposes?|lifts?|bans?|attacks?|strikes?|closes?|shuts?|blocks?|sanctions?|seizes?|rescinds?|files? for bankruptcy|breaches?|hacks?)\b", text)
    event = re.search(r"\b(federal reserve|central bank|interest rates?|policy rate|rate decision|inflation|consumer prices?|payrolls?|employment report|unemployment|nonfarm|gdp|trade deal|trade agreement|tariffs?|sanctions?|opec|oil supply|oil exports?|strait of hormuz|sovereign debt|default|bank failure|systemic bank|bitcoin etf|spot etf|exchange hack|market closure|bitcoin|crypto|capital controls?|currency intervention|government bond)\b", text)
    try:
        score = float(item.get("score") or 0)
    except (TypeError, ValueError):
        score = 0
    level = str(item.get("level") or item.get("impact") or "").upper()
    generic_reason = str(item.get("reason") or "").strip().lower().startswith("general market headline")
    major = bool(action and event and score >= 70 and not generic_reason)
    if generic_reason:
        return False, "generic market headline has no specific market-moving event", False
    official_release = bool(
        official and (level in {"HIGH", "CRITICAL"} or score >= 70) and (
            source_type == "official_economic_release"
            or item.get("release_metrics")
            or str(item.get("feed_category") or item.get("category") or "").lower() in {"central_bank", "economic_data", "macro"}
        ) and re.search(r"\b(cpi|consumer price index|ppi|producer price index|pce|payroll|employment situation|nonfarm|gdp|rate decision|monetary policy decision|policy statement|inflation report|interest rate decision)\b", text)
    )
    if level in {"HIGH", "CRITICAL"} and not (trusted and (major or official_release)):
        return False, "HIGH requires a trusted source and a specific major event with strong score", official_release
    return True, "eligible", official_release



class Telegram:
    def __init__(self, session: aiohttp.ClientSession, token: str, chat_id: str, enabled: bool = False):
        self.session = session
        self.enabled = bool(enabled and token and chat_id)
        self.base = f"https://api.telegram.org/bot{token}" if token else ""
        self.chat_id = chat_id

    async def send(self, text: str):
        if not self.enabled:
            return
        url = f"{self.base}/sendMessage"
        payload = {
            "chat_id": self.chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        async with self.session.post(url, json=payload) as response:
            body = await response.text()
            if response.status >= 500:
                raise RuntimeError(f"Telegram HTTP {response.status}; delivery outcome may be ambiguous")
            if response.status >= 300:
                raise TelegramRejected(f"Telegram HTTP {response.status}: {body[:300]}")
            try:
                import json
                result = json.loads(body)
            except (TypeError, ValueError):
                raise RuntimeError("Telegram returned an unreadable response after the send request")
            if result.get("ok") is not True:
                raise TelegramRejected(f"Telegram API rejected the message: {body[:300]}")
            return result.get("result", {})

    async def startup(self):
        await self.send("🟢 <b>MARKET RADAR ONLINE</b>\nCollector started. Monitoring configured feeds.")

def format_alert(item: dict) -> str:
    title = escape(item["title"][:350])
    source = escape(item["source"])
    level = escape(item["level"])
    assets = escape(", ".join(item["assets"]))
    reason = escape(item["reason"])
    link = escape(item["link"], quote=True)
    published = escape(item.get("published") or "Not supplied by source")
    detected = escape(item["detected"])
    delay = escape(item.get("delay") or "Unavailable")
    emoji = {"CRITICAL": "🚨", "HIGH": "🔴", "MEDIUM": "🟠", "LOW": "⚪"}.get(level, "📰")
    return (
        f"{emoji} <b>MARKET RADAR · {level}</b>\n\n"
        f"<b>{title}</b>\n\n"
        f"<b>Potentially relevant:</b> {assets}\n"
        f"<b>Why flagged:</b> {reason}\n\n"
        f"<b>Source:</b> {source}\n"
        f"<b>Published:</b> {published}\n"
        f"<b>Detected:</b> {detected}\n"
        f"<b>Feed-to-detection:</b> {delay}\n"
        f'<a href="{link}">Open original source</a>\n\n'
        "<i>Impact tags are screening hints, not trade signals.</i>"
    )


async def telegram_outbox_worker(store, telegram, poll_interval=5, hub=None):
    """At-most-once outbox delivery with durable claims and immediate acknowledgements."""
    import asyncio
    import logging
    from .storage import write_store

    from datetime import datetime, timezone

    log = logging.getLogger("market_radar.telegram")
    recovered = False
    boot_at = datetime.now(timezone.utc).isoformat()
    health = getattr(hub, "telegram_health", None) if hub is not None else None
    if isinstance(health, dict):
        health["status"] = "running" if getattr(telegram, "enabled", True) else "disabled"
        health["started_at"] = boot_at
    while True:
        if not getattr(telegram, "enabled", True):
            if isinstance(health, dict):
                health["status"] = "disabled"
            await asyncio.sleep(poll_interval)
            continue
        try:
            if not recovered:
                recover = getattr(store, "recover_inflight_telegram_alerts", None)
                if callable(recover):
                    count = await write_store(store, "recover_inflight_telegram_alerts", boot_at)
                    if count:
                        log.warning("Quarantined %d interrupted Telegram sends as unknown; they will not be replayed", count)
                recovered = True
            expire = getattr(store, "expire_stale_telegram_alerts", None)
            if callable(expire):
                await write_store(store, "expire_stale_telegram_alerts", 10)
            pending = store.pending_telegram_alerts(25)
            if isinstance(health, dict):
                health["last_outbox_check_at"] = datetime.now(timezone.utc).isoformat()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if isinstance(health, dict):
                health["status"] = "degraded"
                health["outbox_read_failures"] = int(health.get("outbox_read_failures", 0)) + 1
                health["consecutive_failures"] = int(health.get("consecutive_failures", 0)) + 1
                health["last_failure_at"] = datetime.now(timezone.utc).isoformat()
                health["last_error_type"] = type(exc).__name__
            log.exception("Could not read Telegram alert outbox")
            await asyncio.sleep(poll_interval)
            continue

        if not pending:
            if isinstance(health, dict) and int(health.get("consecutive_failures", 0)) == 0:
                health["status"] = "idle"
            await asyncio.sleep(poll_interval)
            continue

        for alert in pending:
            alert_id = alert["alert_id"]
            item = alert.get("item")
            if not isinstance(item, dict):
                await write_store(store, "mark_telegram_alert_filtered", alert_id, "missing source record; not replayed")
                if isinstance(health, dict):
                    health["filtered_total"] = int(health.get("filtered_total", 0)) + 1
                continue
            eligible, reason, official_release = telegram_alert_eligibility(item)
            if not eligible:
                await write_store(store, "mark_telegram_alert_filtered", alert_id, reason)
                if isinstance(health, dict):
                    health["filtered_total"] = int(health.get("filtered_total", 0)) + 1
                log.info("Telegram alert filtered: %s (%s)", alert_id, reason)
                continue
            count_fn = getattr(store, "recent_telegram_sent_count", None)
            sent_last_hour = count_fn() if callable(count_fn) else 0
            if sent_last_hour >= 5 and not official_release:
                # Keep scanning: a major official release later in this batch
                # must still bypass the ordinary-alert cap.
                continue
            claim = getattr(store, "claim_telegram_alert", None)
            if callable(claim):
                claimed = await write_store(store, "claim_telegram_alert", alert_id)
                if not claimed:
                    continue
            try:
                await telegram.send(alert["message"])
                delivered_at = datetime.now(timezone.utc).isoformat()
                item.setdefault("timestamps", {})["delivered"] = delivered_at
                # This write is deliberately synchronous/durable in the store:
                # a successful Telegram response must never wait for the 30m batch.
                await write_store(store, "mark_telegram_alert_sent", alert_id)
                if isinstance(health, dict):
                    health["status"] = "healthy"
                    health["sent_total"] = int(health.get("sent_total", 0)) + 1
                    health["consecutive_failures"] = 0
                    health["last_success_at"] = delivered_at
                    health.pop("last_error_type", None)
                log.info("Telegram alert delivered and acknowledged: %s", alert_id)
            except asyncio.CancelledError:
                raise
            except TelegramRejected as exc:
                if isinstance(health, dict):
                    health["status"] = "degraded"
                    health["rejected_total"] = int(health.get("rejected_total", 0)) + 1
                    health["consecutive_failures"] = int(health.get("consecutive_failures", 0)) + 1
                    health["last_failure_at"] = datetime.now(timezone.utc).isoformat()
                    health["last_error_type"] = type(exc).__name__
                attempts = int(alert.get("attempts") or 0)
                delay = min(21600, 15 * (2 ** min(attempts, 10)))
                try:
                    await write_store(store, "retry_telegram_alert", alert_id, str(exc)[:500], delay)
                except Exception:
                    log.exception("Could not schedule rejected Telegram alert retry for %s", alert_id)
                log.warning("Telegram rejected alert %s; retrying in %ss: %s", alert_id, delay, str(exc)[:180])
            except Exception as exc:
                if isinstance(health, dict):
                    health["status"] = "degraded"
                    health["unknown_total"] = int(health.get("unknown_total", 0)) + 1
                    health["consecutive_failures"] = int(health.get("consecutive_failures", 0)) + 1
                    health["last_failure_at"] = datetime.now(timezone.utc).isoformat()
                    health["last_error_type"] = type(exc).__name__
                # The request may have reached Telegram even if its response was lost.
                # Quarantine instead of retrying: this trades a possible missed alert
                # for protection against duplicate delivery after a restart.
                try:
                    await write_store(store, "mark_telegram_alert_unknown", alert_id, str(exc)[:500])
                except Exception:
                    log.exception("Could not quarantine ambiguous Telegram result for %s", alert_id)
                log.error("Telegram result is ambiguous for %s; quarantined to prevent replay: %s", alert_id, str(exc)[:180])
        await asyncio.sleep(1)
