"""Official economic-calendar ingestion from agency-owned schedules.

BLS events come from its public iCalendar feed, Statistics Canada events from
its official release schedule, and US indicators from the New York Fed.
All timestamps are normalized to UTC; clients render them in local time.
"""
import asyncio
import hashlib
import logging
import re
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
from bs4 import BeautifulSoup

log = logging.getLogger("market_radar.calendar")
ET = ZoneInfo("America/New_York")
CENTRAL = ZoneInfo("America/Chicago")
UTC = timezone.utc
MONTHS = {1:"jan",2:"feb",3:"mar",4:"apr",5:"may",6:"jun",7:"jul",8:"aug",9:"sep",10:"oct",11:"nov",12:"dec"}
BASE = "https://www.newyorkfed.org/research/calendars/i-{mon}{yy}.html"
BLS_ICS = "https://www.bls.gov/schedule/news_release/bls.ics"
STATCAN_URL = "https://www150.statcan.gc.ca/n1/dai-quo/cal2-eng.htm"
BLS_URL = "https://blsmon1.bls.gov/news.release/empsit.nr0.htm"
FRED_CALENDAR = "https://fred.stlouisfed.org/releases/calendar?ve={date}&view=week&vs={date}"
BLS_MAIN_SCHEDULE = "https://www.bls.gov/schedule/{year}/{month:02d}_sched_list.htm"
BLS_MIRROR_SCHEDULE = "https://blsmon1.bls.gov/schedule/{year}/{month:02d}_sched_list.htm"
IMPACT_HIGH = ("initial claims", "employment situation", "labour force survey", "labor force survey",
               "consumer price", "producer price", "personal income", "pce", "gross domestic product",
               "fomc", "interest rate", "employment change", "unemployment")
IMPACT_MED = ("ism", "jolts", "retail sales", "industrial production", "trade", "consumer confidence",
              "empire state", "philadelphia fed", "durable goods", "housing", "payroll", "productivity")


def _impact(title):
    low = title.lower()
    return "HIGH" if any(k in low for k in IMPACT_HIGH) else "MEDIUM" if any(k in low for k in IMPACT_MED) else "LOW"


def _make_event(title, local, source, source_url, country, source_id=None, timezone_name="America/New_York"):
    title = re.sub(r"\s+", " ", title).strip()
    if not title or not isinstance(local, datetime):
        return None
    if local.tzinfo is None:
        local = local.replace(tzinfo=ET)
    utc = local.astimezone(UTC)
    identity = source_id or f"{source}|{utc.isoformat()}|{title}"
    event_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]
    return {
        "id": event_id, "title": title, "country": country, "source": source,
        "source_url": source_url, "starts_at": utc.isoformat(),
        "timestamp": int(utc.timestamp() * 1000),
        "date_text": local.strftime("%a %b %d · %I:%M %p %Z"),
        "local_time": local.strftime("%H:%M %Z"), "timezone": timezone_name,
        "impact": _impact(title), "actual": None, "forecast": None, "previous": None,
        "verified": True, "schedule_only": True,
        "fetched_at": datetime.now(UTC).isoformat(),
    }


def _unescape_ical(value):
    return value.replace(r"\n", " ").replace(r"\,", ",").replace(r"\;", ";").replace(r"\\", "\\")


def parse_icalendar(text, source="US Bureau of Labor Statistics", country="US", default_tz=ET):
    """Parse timed VEVENTs from an ICS feed without an extra dependency."""
    unfolded = re.sub(r"\r?\n[ \t]", "", text or "")
    events, current = [], None
    for line in unfolded.splitlines():
        line = line.strip()
        if line == "BEGIN:VEVENT":
            current = {}
            continue
        if line == "END:VEVENT":
            if current:
                start_prop = current.get("DTSTART")
                summary = _unescape_ical(current.get("SUMMARY", ""))
                if start_prop and summary:
                    prop, value = start_prop
                    try:
                        if value.endswith("Z"):
                            local = datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
                        elif re.fullmatch(r"\d{8}T\d{6}", value):
                            zone_name = re.search(r"TZID=([^;:]+)", prop)
                            tz = ZoneInfo(zone_name.group(1)) if zone_name else default_tz
                            local = datetime.strptime(value, "%Y%m%dT%H%M%S").replace(tzinfo=tz)
                        elif re.fullmatch(r"\d{8}T\d{4}", value):
                            zone_name = re.search(r"TZID=([^;:]+)", prop)
                            tz = ZoneInfo(zone_name.group(1)) if zone_name else default_tz
                            local = datetime.strptime(value, "%Y%m%dT%H%M").replace(tzinfo=tz)
                        else:
                            local = None
                        if local:
                            url = _unescape_ical(current.get("URL", "")) or (BLS_URL if country == "US" else STATCAN_URL)
                            event = _make_event(summary, local, source, url, country,
                                                current.get("UID") or None, str(local.tzinfo))
                            if event:
                                events.append(event)
                    except (ValueError, KeyError):
                        log.debug("Skipping unparseable ICS event: %s", summary)
            current = None
            continue
        if current is None or ":" not in line:
            continue
        prop, value = line.split(":", 1)
        key = prop.split(";", 1)[0].upper()
        if key in {"DTSTART", "SUMMARY", "URL", "UID"}:
            current[key] = (prop, value) if key == "DTSTART" else value
    return list({e["id"]: e for e in events}.values())


def parse_bls_schedule_list(html, year, month, source_url=None):
    """Parse a fresh BLS monthly list view, requiring its Date/Time/Release table."""
    soup = BeautifulSoup(html or "", "html.parser")
    page_text = soup.get_text(" ", strip=True)
    modified = re.search(r"Last Modified Date:\s*([A-Za-z]+\s+\d{1,2},\s+\d{4})", page_text, re.I)
    if not modified:
        return []
    try:
        modified_at = datetime.strptime(modified.group(1), "%B %d, %Y").replace(tzinfo=UTC)
    except ValueError:
        return []
    if (datetime.now(UTC) - modified_at).total_seconds() > 90 * 86400:
        return []

    table = None
    for row in soup.select("tr"):
        cells = row.find_all(["td", "th"], recursive=False)
        headers = [re.sub(r"\s+", " ", cell.get_text(" ", strip=True)).lower() for cell in cells]
        if headers == ["date", "time", "release"]:
            table = row.find_parent("table")
            break
    if table is None:
        return []

    date_pattern = re.compile(
        r"(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),?\s+"
        r"(?P<month>[A-Za-z]+)\s+(?P<day>\d{1,2}),\s+(?P<year>\d{4})",
        re.I,
    )
    time_pattern = re.compile(r"(?P<hour>\d{1,2}:\d{2})\s*(?P<ampm>AM|PM)", re.I)
    events, seen = [], set()
    for row in table.select("tr"):
        cells = row.find_all(["td", "th"], recursive=False)
        if len(cells) != 3:
            continue
        date_text = cells[0].get_text(" ", strip=True)
        time_text = cells[1].get_text(" ", strip=True)
        title = re.sub(r"\s+", " ", cells[2].get_text(" ", strip=True)).strip()
        date_match = date_pattern.fullmatch(date_text)
        time_match = time_pattern.fullmatch(time_text)
        if not date_match or not time_match or not title:
            continue
        try:
            date_value = datetime.strptime(
                f"{date_match.group('month')} {date_match.group('day')} {date_match.group('year')} "
                f"{time_match.group('hour')} {time_match.group('ampm')}",
                "%B %d %Y %I:%M %p",
            )
            local = date_value.replace(tzinfo=ET)
        except ValueError:
            continue
        key = (local.isoformat(), title)
        if key in seen:
            continue
        seen.add(key)
        url = source_url or BLS_MIRROR_SCHEDULE.format(year=year, month=month)
        event = _make_event(title, local, "US Bureau of Labor Statistics", url, "US",
                            f"bls:{local.isoformat()}:{title}")
        if event:
            events.append(event)
    return events


def _parse_month(html, year, month):
    soup = BeautifulSoup(html, "html.parser")
    found, seen = [], set()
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
            tail, node = [], link.next_sibling
            for _ in range(6):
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
            url = BASE.format(mon=MONTHS[month], yy=str(year)[-2:])
            event = _make_event(title, local, "Federal Reserve Bank of New York", url, "US", f"nyfed:{key}")
            if event:
                found.append(event)
    return found


def parse_fred_calendar(html, source_url):
    """Parse one day from the St. Louis Fed's public release calendar (US Central time)."""
    soup = BeautifulSoup(html or "", "html.parser")
    events, active_date = [], None
    date_pattern = re.compile(
        r"(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\s+"
        r"(?P<month>[A-Za-z]+)\s+(?P<day>\d{1,2}),\s+(?P<year>\d{4})",
        re.I,
    )
    time_pattern = re.compile(r"(?P<hour>\d{1,2}:\d{2})\s*(?P<ampm>AM|PM)", re.I)
    for row in soup.select("tr"):
        cells = [cell.get_text(" ", strip=True) for cell in row.find_all(["td", "th"], recursive=False)]
        if not cells:
            continue
        date_match = date_pattern.search(cells[0])
        if date_match:
            try:
                active_date = (
                    int(date_match.group("year")),
                    datetime.strptime(date_match.group("month"), "%B").month,
                    int(date_match.group("day")),
                )
            except ValueError:
                active_date = None
            continue
        if not active_date or len(cells) < 2:
            continue
        time_match = time_pattern.search(cells[0])
        title = re.sub(r"\s+", " ", cells[1]).strip()
        if not time_match or not title:
            continue
        try:
            local = datetime(
                *active_date,
                int(time_match.group("hour").split(":")[0]),
                int(time_match.group("hour").split(":")[1]),
                tzinfo=CENTRAL,
            )
            if time_match.group("ampm").upper() == "PM" and local.hour != 12:
                local = local.replace(hour=local.hour + 12)
            elif time_match.group("ampm").upper() == "AM" and local.hour == 12:
                local = local.replace(hour=0)
        except ValueError:
            continue
        event = _make_event(title, local, "Federal Reserve Bank of St. Louis (FRED)",
                            source_url, "US",
                            f"fred:{active_date}:{local.strftime('%H:%M')}:{title}",
                            "America/Chicago")
        if event:
            events.append(event)
    return list({event["id"]: event for event in events}.values())


def parse_statcan_schedule(html, now=None):
    """Parse Statistics Canada's official dated release list; The Daily publishes at 08:30 ET."""
    soup = BeautifulSoup(html or "", "html.parser")
    now = now or datetime.now(ET)
    year, current_month = now.year, now.month
    results, dated_headings = [], 0
    date_re = re.compile(
        r"^(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2})$",
        re.I,
    )

    def add_release(title, event_year, month_num, day):
        title = re.sub(r"^\(lockup\)\s*", "", title, flags=re.I)
        title = re.sub(r"\s+", " ", title).strip()
        if len(title) < 8 or len(title) > 220:
            return
        if title.startswith("(") or "@" in title or re.search(r"\b\d{3}[-.) ]\d{3}[- -]\d{4}\b", title):
            return
        if re.search(r"^(produced by statistics canada|date modified|upcoming releases)", title, re.I):
            return
        try:
            local = datetime(event_year, month_num, day, 8, 30, tzinfo=ET)
        except ValueError:
            return
        event = _make_event(title, local, "Statistics Canada", STATCAN_URL, "CA",
                            f"statcan:{event_year}-{month_num:02d}-{day:02d}:{title}")
        if event:
            results.append(event)

    headings = soup.find_all(["h2", "h3", "h4"])
    for heading in headings:
        match = date_re.match(heading.get_text(" ", strip=True))
        if not match:
            continue
        dated_headings += 1
        month_num = datetime.strptime(match.group(1), "%B").month
        event_year = now.year + (1 if current_month == 12 and month_num == 1 else -1 if current_month == 1 and month_num == 12 else 0)
        day = int(match.group(2))
        node = heading.find_next_sibling()
        while node is not None:
            if node.name in {"h2", "h3", "h4"} and date_re.match(node.get_text(" ", strip=True)):
                break
            if node.name == "ul":
                for item in node.find_all("li", recursive=False):
                    for contact in item.find_all("p"):
                        contact_text = contact.get_text(" ", strip=True)
                        if contact_text.startswith("(") or re.search(r"\b\d{3}[-.) ]\d{3}[- -]\d{4}\b", contact_text):
                            contact.decompose()
                    add_release(item.get_text(" ", strip=True), event_year, month_num, day)
            node = node.find_next_sibling()

    # Fallback for alternate agency templates that render date headings as plain text.
    if not results:
        lines = [re.sub(r"\s+", " ", value).strip() for value in soup.get_text("\n", strip=True).splitlines()]
        active_date = None
        for line in (value for value in lines if value):
            match = date_re.match(line)
            if match:
                month_num = datetime.strptime(match.group(1), "%B").month
                event_year = now.year + (1 if current_month == 12 and month_num == 1 else -1 if current_month == 1 and month_num == 12 else 0)
                active_date = (event_year, month_num, int(match.group(2)))
                continue
            if not active_date:
                continue
            if line.lower() in {"upcoming releases", "the daily", "(lockup)"}:
                continue
            add_release(line, *active_date)

    log.info("Statistics Canada calendar parsed %d releases from %d dated headings", len(results), dated_headings)
    return list({event["id"]: event for event in results}.values())


async def _get_text(session, url):
    headers = {
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
    async with session.get(url, headers=headers, timeout=20) as response:
        response.raise_for_status()
        return await response.text()


async def _publish_events(hub, events):
    for event in events:
        title_key = re.sub(r"[^a-z0-9]+", "", event.get("title", "").lower())
        duplicate = None
        for existing in hub.calendar_events.values():
            if existing.get("starts_at") != event.get("starts_at"):
                continue
            existing_key = re.sub(r"[^a-z0-9]+", "", existing.get("title", "").lower())
            if len(title_key) > 8 and (title_key == existing_key or title_key in existing_key or existing_key in title_key):
                duplicate = existing
                break
        if duplicate:
            sources = duplicate.setdefault("also_reported_by", [])
            if event.get("source") and event["source"] != duplicate.get("source") and event["source"] not in sources:
                sources.append(event["source"])
            # Prefer the most descriptive title when a later source gives more context.
            if len(event.get("title", "")) > len(duplicate.get("title", "")):
                old_id = duplicate.get("id")
                reported_by = list(sources)
                duplicate.update(event)
                duplicate["also_reported_by"] = reported_by
                if old_id:
                    hub.calendar_events.pop(old_id, None)
                hub.calendar_events[duplicate["id"]] = duplicate
                await hub.publish("calendar", duplicate)
            continue
        previous = hub.calendar_events.get(event["id"])
        hub.calendar_events[event["id"]] = event
        if previous != event:
            await hub.publish("calendar", event)


async def economic_calendar(session, hub):
    """Refresh each official schedule independently so one outage cannot blank the calendar."""
    if not hasattr(hub, "calendar_events"):
        hub.calendar_events = {}
    if not hasattr(hub, "calendar_sources"):
        hub.calendar_sources = {}
    delay = 900
    while True:
        try:
            now = datetime.now(ET)
            bls_events = []
            bls_error = None
            try:
                ics = await _get_text(session, BLS_ICS)
                bls_events = parse_icalendar(ics)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                bls_error = str(exc)[:200]
                log.warning("BLS iCalendar feed unavailable; using official monthly schedule mirror: %s", exc)
            if not bls_events:
                for year, month in [(now.year, now.month), (now.year + (1 if now.month == 12 else 0), 1 if now.month == 12 else now.month + 1)]:
                    for template in (BLS_MAIN_SCHEDULE, BLS_MIRROR_SCHEDULE):
                        try:
                            url = template.format(year=year, month=month)
                            html = await _get_text(session, url)
                            month_events = parse_bls_schedule_list(html, year, month, url)
                            bls_events.extend(month_events)
                            if month_events:
                                break
                        except asyncio.CancelledError:
                            raise
                        except Exception as exc:
                            bls_error = str(exc)[:200]
                            log.warning("BLS monthly schedule source failed for %s-%02d: %s", year, month, exc)
            if bls_events:
                await _publish_events(hub, bls_events)
                hub.calendar_sources["BLS"] = {"status": "ok", "events": len(bls_events),
                    "transport": "official_ical" if not bls_error else "official_monthly_html_mirror",
                    "last_success": datetime.now(UTC).isoformat(), "url": BLS_ICS}
            else:
                hub.calendar_sources["BLS"] = {"status": "degraded", "last_error": bls_error or "No parseable official BLS schedule entries", "url": BLS_ICS}

            try:
                html = await _get_text(session, STATCAN_URL)
                events = parse_statcan_schedule(html, now=now)
                await _publish_events(hub, events)
                hub.calendar_sources["Statistics Canada"] = {
                    "status": "ok" if events else "degraded", "events": len(events),
                    "last_success": datetime.now(UTC).isoformat() if events else None,
                    "last_error": None if events else "No dated releases parsed from the official schedule",
                    "url": STATCAN_URL,
                }
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                hub.calendar_sources["Statistics Canada"] = {"status": "degraded", "last_error": str(exc)[:200], "url": STATCAN_URL}
                log.warning("Statistics Canada calendar refresh failed: %s", exc)

            months = [(now.year, now.month), (now.year + (1 if now.month == 12 else 0), 1 if now.month == 12 else now.month + 1)]
            total = 0
            for year, month in months:
                try:
                    url = BASE.format(mon=MONTHS[month], yy=str(year)[-2:])
                    html = await _get_text(session, url)
                    events = _parse_month(html, year, month)
                    await _publish_events(hub, events)
                    total += len(events)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    log.warning("New York Fed calendar refresh failed for %s-%02d: %s", year, month, exc)
            hub.calendar_sources["New York Fed"] = {"status": "ok" if total else "degraded", "events": total,
                "last_success": datetime.now(UTC).isoformat() if total else None,
                "url": "https://www.newyorkfed.org/research/calendars/"}

            # FRED is a Federal Reserve Bank of St. Louis schedule aggregator.
            # It provides an independent fallback for dated US releases when BLS blocks requests.
            fred_total, fred_errors = 0, []
            hub.calendar_sources["FRED"] = {"status": "loading", "events": 0, "url": "https://fred.stlouisfed.org/releases/calendar"}
            fred_now = datetime.now(CENTRAL)
            fred_days = [(fred_now.date() + timedelta(days=offset)).isoformat() for offset in range(8)]
            fred_urls = [FRED_CALENDAR.format(date=day) for day in fred_days]
            fred_results = await asyncio.gather(
                *(_get_text(session, url) for url in fred_urls),
                return_exceptions=True,
            )
            for day, url, result in zip(fred_days, fred_urls, fred_results):
                if isinstance(result, asyncio.CancelledError):
                    raise result
                if isinstance(result, Exception):
                    fred_errors.append(str(result)[:120])
                    log.warning("FRED release calendar failed for %s: %s", day, result)
                    continue
                events = parse_fred_calendar(result, url)
                await _publish_events(hub, events)
                fred_total += len(events)
            hub.calendar_sources["FRED"] = {
                "status": "ok" if fred_total else "degraded", "events": fred_total,
                "last_success": datetime.now(UTC).isoformat() if fred_total else None,
                "last_error": fred_errors[-1] if fred_errors and not fred_total else None,
                "url": "https://fred.stlouisfed.org/releases/calendar",
            }
            log.info("Official calendar refreshed: %s unique events", len(hub.calendar_events))
            delay = 900
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("Economic calendar refresh failed: %s", exc)
            delay = min(delay * 2, 3600)
        await asyncio.sleep(delay)


bls_calendar = economic_calendar
