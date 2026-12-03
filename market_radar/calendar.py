"""Economic calendar ingestion from the New York Fed's public monthly calendar.

Times are published in US Eastern Time and normalized to UTC. This feed is a
schedule, not a source of actual/forecast/previous values.
"""
import asyncio
import logging
import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from bs4 import BeautifulSoup

log = logging.getLogger("market_radar.calendar")
ET = ZoneInfo("America/New_York")
MONTHS = {1:"jan",2:"feb",3:"mar",4:"apr",5:"may",6:"jun",7:"jul",8:"aug",9:"sep",10:"oct",11:"nov",12:"dec"}
BASE = "https://www.newyorkfed.org/research/calendars/i-{mon}{yy}.html"
IMPACT_HIGH = ("initial claims", "employment situation", "consumer price", "producer price",
               "personal income", "pce", "gross domestic product", "fomc", "interest rate")
IMPACT_MED = ("ism", "jolts", "retail sales", "industrial production", "trade", "consumer confidence",
              "empire state", "philadelphia fed", "durable goods", "housing", "payroll")


def _parse_month(html, year, month):
    soup = BeautifulSoup(html, "html.parser")
    found = []
    seen = set()
    for cell in soup.select("td"):
        text = " ".join(cell.stripped_strings)
        day_match = re.match(r"^\s*(\d{1,2})\b", text)
        if not day_match:
            continue
        day = int(day_match.group(1))
        if not 1 <= day <= 31:
            continue
        for link in cell.select("a"):
            title = " ".join(link.stripped_strings).strip()
            if not title or title.lower() in {"image", "pdf"}:
                continue
            # Calendar times appear immediately after each linked event.
            tail = []
            node = link.next_sibling
            for _ in range(4):
                if node is None:
                    break
                tail.append(node.get_text(" ", strip=True) if hasattr(node, "get_text") else str(node).strip())
                node = node.next_sibling
            time_match = re.search(r"\((\d{1,2}:\d{2})\)", " ".join(tail))
            if not time_match:
                continue
            hour, minute = map(int, time_match.group(1).split(":"))
            try:
                local = datetime(year, month, day, hour, minute, tzinfo=ET)
            except ValueError:
                continue
            key = (local.isoformat(), title)
            if key in seen:
                continue
            seen.add(key)
            low = title.lower()
            impact = "HIGH" if any(k in low for k in IMPACT_HIGH) else "MEDIUM" if any(k in low for k in IMPACT_MED) else "LOW"
            found.append({
                "id": "nyfed:" + local.strftime("%Y%m%d%H%M") + ":" + re.sub(r"[^a-z0-9]+", "-", low).strip("-"),
                "title": title, "country": "US", "source": "Federal Reserve Bank of New York",
                "source_url": f"https://www.newyorkfed.org/research/calendars/i-{MONTHS[month]}{str(year)[-2:]}.html",
                "starts_at": local.astimezone(timezone.utc).isoformat(),
                "timestamp": int(local.timestamp() * 1000),
                "date_text": local.strftime("%a %b %d · %I:%M %p ET"),
                "local_time": local.strftime("%H:%M ET"), "timezone": "America/New_York",
                "impact": impact, "actual": None, "forecast": None, "previous": None,
                "verified": True, "schedule_only": True,
                "fetched_at": datetime.now(timezone.utc).isoformat(),
            })
    return found


async def economic_calendar(session, hub):
    """Refresh current and next month's official NY Fed indicator calendar."""
    delay = 900
    published = {}
    while True:
        try:
            now = datetime.now(ET)
            months = [(now.year, now.month)]
            if now.month == 12:
                months.append((now.year + 1, 1))
            else:
                months.append((now.year, now.month + 1))
            total = 0
            for year, month in months:
                url = BASE.format(mon=MONTHS[month], yy=str(year)[-2:])
                async with session.get(url, headers={"User-Agent":"MarketRadar/1.0 (+economic calendar)"}) as response:
                    response.raise_for_status()
                    html = await response.text()
                events = _parse_month(html, year, month)
                for event in events:
                    previous = published.get(event["id"])
                    if previous != event["starts_at"]:
                        await hub.publish("calendar", event)
                        published[event["id"]] = event["starts_at"]
                    total += 1
            log.info("Economic calendar refreshed: %s scheduled events across %s months", total, len(months))
            delay = 900
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("New York Fed calendar refresh failed: %s", exc)
            delay = min(delay * 2, 3600)
        await asyncio.sleep(delay)


# Backwards-compatible task name for existing imports.
bls_calendar = economic_calendar
