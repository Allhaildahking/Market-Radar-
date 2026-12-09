import aiohttp
from html import escape

class Telegram:
    def __init__(self, session: aiohttp.ClientSession, token: str, chat_id: str):
        self.session = session
        self.enabled = bool(token and chat_id)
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
            if response.status >= 300:
                raise RuntimeError(f"Telegram HTTP {response.status}: {body[:300]}")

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


async def telegram_outbox_worker(store, telegram, poll_interval=5):
    """Deliver durable Telegram alerts with unbounded, capped exponential retry."""
    import asyncio
    import logging
    from .storage import write_store

    log = logging.getLogger("market_radar.telegram")
    while True:
        if not getattr(telegram, "enabled", True):
            await asyncio.sleep(poll_interval)
            continue
        try:
            expire = getattr(store, "expire_stale_telegram_alerts", None)
            if callable(expire):
                await write_store(store, "expire_stale_telegram_alerts", 6)
            pending = store.pending_telegram_alerts(25)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Could not read Telegram alert outbox")
            await asyncio.sleep(poll_interval)
            continue

        if not pending:
            await asyncio.sleep(poll_interval)
            continue

        for alert in pending:
            try:
                await telegram.send(alert["message"])
                await write_store(store, "mark_telegram_alert_sent", alert["alert_id"])
                log.info("Telegram alert delivered: %s", alert["alert_id"])
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                attempts = int(alert.get("attempts") or 0)
                delay = min(21600, 15 * (2 ** min(attempts, 10)))
                try:
                    await write_store(
                        store, "retry_telegram_alert", alert["alert_id"],
                        str(exc)[:500], delay,
                    )
                except Exception:
                    log.exception("Could not schedule Telegram retry for %s", alert["alert_id"])
                    continue
                log.warning(
                    "Telegram alert %s failed (attempt %d); retrying in %ss: %s",
                    alert["alert_id"], attempts + 1, delay, str(exc)[:180],
                )
        await asyncio.sleep(1)
