"""Official economic-calendar ingestion from agency-owned schedules.

BLS, BEA, Census, FOMC and Statistics Canada provide primary release schedules.
The New York Fed supplies a narrowly scoped BLS fallback and supplementary US
macro events. All timestamps are normalized to UTC for client-side display.
"""
import asyncio
import hashlib
import logging
import re
import time
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
from urllib.parse import urlparse
from bs4 import BeautifulSoup

from .bls_failover import canonical_bls_identity, parse_new_york_fed_bls_calendar
from .official_schedules import (
    BEA_SCHEDULE_URL,
    CENSUS_CALENDAR_URL,
    FOMC_CALENDAR_URL,
    parse_bea_schedule,
    parse_census_schedule,
    parse_fomc_calendar,
)

log = logging.getLogger("market_radar.calendar")
ET = ZoneInfo("America/New_York")
UTC = timezone.utc
MONTHS = {1:"jan",2:"feb",3:"mar",4:"apr",5:"may",6:"jun",7:"jul",8:"aug",9:"sep",10:"oct",11:"nov",12:"dec"}
BASE = "https://www.newyorkfed.org/research/calendars/i-{mon}{yy}.html"
BLS_ICS = "https://www.bls.gov/schedule/news_release/bls.ics"
STATCAN_URL = "https://www150.statcan.gc.ca/n1/dai-quo/cal2-eng.htm"
BLS_URL = "https://blsmon1.bls.gov/news.release/empsit.nr0.htm"
BLS_MAIN_SCHEDULE = "https://www.bls.gov/schedule/{year}/{month:02d}_sched_list.htm"
BLS_MIRROR_SCHEDULE = "https://blsmon1.bls.gov/schedule/{year}/{month:02d}_sched_list.htm"
IMPACT_HIGH = ("initial claims", "employment situation", "labour force survey", "labor force survey",
               "consumer price", "producer price", "personal income", "pce", "gross domestic product",
               "fomc", "interest rate", "employment change", "unemployment",
               "advance monthly sales for retail", "retail and food services")
IMPACT_MED = ("ism", "jolts", "retail sales", "industrial production", "trade", "consumer confidence",
              "empire state", "philadelphia fed", "durable goods", "housing", "payroll", "productivity")


async def _persist_store_write(store, operation, *args):
    if store is None:
        return
    if hasattr(store, "write"):
        await store.write(operation, *args)
    elif hasattr(store, operation):
        getattr(store, operation)(*args)


def _calendar_semantic_payload(event):
    """Ignore fetch timestamps so unchanged schedules aren't rewritten every poll."""
    return {key: value for key, value in event.items() if key not in {"fetched_at"}}


def _impact(title):
    low = title.lower()
    return "HIGH" if any(k in low for k in IMPACT_HIGH) else "MEDIUM" if any(k in low for k in IMPACT_MED) else "LOW"


def is_valid_calendar_event(event):
    """Reject malformed persisted or newly parsed Statistics Canada rows."""
    if not isinstance(event, dict):
        return False
    title = re.sub(r"\s+", " ", str(event.get("title") or "")).strip()
    if not title or len(title) > 220 or "@" in title:
        return False
    if str(event.get("source") or "").casefold() != "statistics canada":
        return True
    if len(title) < 8 or re.fullmatch(r"\d{1,2},\s*\d{4}", title):
        return False
    lowered = title.casefold()
    return not (
        len(title) > 120
        or re.search(r"[.!?]", title)
        or "[email protected]" in lowered
        or "email protected" in lowered
        or any(token in lowered for token in (
            "this list is compiled", "planning purposes", "releases are published",
            "each working day", "media relations", "date modified",
            "upcoming releases", "produced by statistics canada",
            "for more information", "may also be updated",
        ))
    )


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
                            identity = (
                                canonical_bls_identity(summary, local)
                                if source == "US Bureau of Labor Statistics" and country == "US"
                                else None
                            )
                            event = _make_event(
                                summary, local, source, url, country,
                                identity or current.get("UID") or None, str(local.tzinfo)
                            )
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


def parse_bls_schedule_list(html, year, month, source_url=None, now=None):
    """Parse a BLS monthly list, validating event dates when mirror metadata is stale."""
    soup = BeautifulSoup(html or "", "html.parser")
    page_text = soup.get_text(" ", strip=True)
    modified = re.search(r"Last Modified Date:\s*([A-Za-z]+\s+\d{1,2},\s+\d{4})", page_text, re.I)
    if not modified:
        return []
    try:
        modified_at = datetime.strptime(modified.group(1), "%B %d, %Y").replace(tzinfo=UTC)
    except ValueError:
        return []
    now = now or datetime.now(ET)
    if now.tzinfo is None:
        now = now.replace(tzinfo=ET)
    metadata_stale = (now.astimezone(UTC) - modified_at).total_seconds() > 90 * 86400
    mirror_source = bool(source_url and urlparse(source_url).hostname == "blsmon1.bls.gov")
    if metadata_stale and not mirror_source:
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
            if date_value.year != year or date_value.month != month:
                continue
            local = date_value.replace(tzinfo=ET)
            if metadata_stale:
                # The BLS mirror's Last Modified footer is frozen, even while its
                # official schedule rows are refreshed. Trust only rows in a tight
                # date window around now, never an old month copied forward.
                day_delta = (local.date() - now.date()).days
                if not mirror_source or day_delta < -7 or day_delta > 90:
                    continue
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
            # BLS release families are attributed to BLS, not duplicated as
            # ordinary New York Fed macro-calendar entries.
            bls_label = re.sub(r"\s*\((?:revised|preliminary)\)\s*$", "", title, flags=re.IGNORECASE).strip().casefold()
            if bls_label in {
                "consumer price index", "producer price index (ppi)",
                "employment situation", "jolts",
                "productivity & costs", "productivity and costs",
                "u.s. import and export price indexes",
                "import and export price indexes", "imports and exports",
                "real earnings", "employment cost index",
            }:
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
        if title.rstrip(",").strip().lower() == "labour force survey":
            reference_month = datetime(event_year, month_num, 1) - timedelta(days=1)
            title = f"Labour Force Survey, {reference_month.strftime('%B %Y')}"
        # A release row must be a concise indicator name, never page boilerplate,
        # contact details, email-obfuscation tokens, or explanatory prose.
        if len(title) < 8 or len(title) > 120 or re.fullmatch(r"\d{1,2},\s*\d{4}", title):
            return
        lowered = title.casefold()
        if (title.startswith("(") or "@" in title or "[email protected]" in lowered
                or "email protected" in lowered
                or re.search(r"\b\d{3}[-.) ]\d{3}[- -]\d{4}\b", title)
                or re.search(r"[.!?]", title)
                or any(token in lowered for token in (
                    "this list is compiled", "planning purposes", "releases are published",
                    "each working day", "media relations", "date modified",
                    "upcoming releases", "produced by statistics canada",
                    "for more information", "may also be updated",
                ))):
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
            if node.name in {"ul", "ol"}:
                for item in node.find_all("li", recursive=False):
                    title_text = item.get_text(" ", strip=True)
                    for contact in item.find_all("p"):
                        contact_text = contact.get_text(" ", strip=True)
                        contact_classes = contact.get("class", [])
                        if "contact" in contact_classes or re.search(r"\b\d{3}[-.) ]\d{3}[- -]\d{4}\b", contact_text) or "@" in contact_text:
                            # Some agency templates place the reference period beside contact details.
                            periods = re.findall(
                                r"((?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{4})",
                                contact_text, re.I,
                            )
                            title_text = title_text.replace(contact_text, " ".join(periods))
                    add_release(title_text, event_year, month_num, day)
            node = node.find_next_sibling()

    # Deliberately do not parse free-form page text as events. Only dated
    # headings with structured list items above are eligible for insertion.

    log.info("Statistics Canada calendar parsed %d releases from %d dated headings; sample=%s",
             len(results), dated_headings, [event["title"] for event in results if "labour force survey" in event["title"].lower()])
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


async def attach_release_metrics_to_calendar(hub, release, store=None):
    """Attach an official release's parsed values to its matching scheduled event."""
    metrics = release.get("release_metrics") if isinstance(release, dict) else None
    if not isinstance(metrics, dict):
        return 0
    indicator = str(metrics.get("indicator") or "").upper()
    title_needles = {
        "NFP": ("employment situation", "nonfarm payroll", "payroll employment"),
        "CPI": ("consumer price index", "consumer prices", "cpi"),
        "PPI": ("producer price index", "producer prices", "ppi"),
        "JOLTS": ("job openings", "jolts"),
    }.get(indicator, ())
    if not title_needles:
        return 0
    try:
        published = datetime.fromisoformat(str(release.get("published") or "").replace("Z", "+00:00"))
        if published.tzinfo is None:
            published = published.replace(tzinfo=UTC)
    except (TypeError, ValueError):
        return 0
    reference_month = str(metrics.get("reference_month") or "").strip()
    reference_date = None
    if reference_month:
        for month_format in ("%B %Y", "%Y-%m"):
            try:
                reference_date = datetime.strptime(reference_month, month_format).replace(day=1, tzinfo=UTC)
                break
            except ValueError:
                continue
    timestamp_type = str(release.get("timestamp_type") or metrics.get("timestamp_type") or "")
    attached = 0
    for event in tuple(getattr(hub, "calendar_events", {}).values()):
        event_title = str(event.get("title") or "").lower()
        if not any(term in event_title for term in title_needles):
            continue
        event_source = str(event.get("source") or "").lower()
        is_bls_event = "labor statistics" in event_source or "bls" in event_source
        try:
            scheduled = datetime.fromisoformat(str(event.get("starts_at") or "").replace("Z", "+00:00"))
            if scheduled.tzinfo is None:
                scheduled = scheduled.replace(tzinfo=UTC)
        except (TypeError, ValueError):
            continue
        if timestamp_type == "server_detection_time" and reference_date is not None:
            # Delayed series values require an explicitly BLS-attributed event.
            # This prevents US CPI values from attaching to Statistics Canada.
            if not is_bls_event:
                continue
            # BLS monthly series are often detected days after release. Match by
            # reference period, not the later fetch timestamp. NFP/CPI/PPI are
            # released the following month; JOLTS is typically released two
            # months after its reference month.
            month_offset = 2 if indicator == "JOLTS" else 1
            month_index = reference_date.year * 12 + reference_date.month - 1 + month_offset
            expected_year, expected_month_zero = divmod(month_index, 12)
            if (scheduled.year, scheduled.month) != (expected_year, expected_month_zero + 1):
                continue
        else:
            # Timestamped first-release records retain the original tight
            # time match. Older test/legacy event rows may not carry a source;
            # when a source is present, it must still identify BLS.
            if event_source and not is_bls_event:
                continue
            if abs((published - scheduled).total_seconds()) > 72 * 3600:
                continue
        existing_metrics = event.get("release_metrics")
        if isinstance(existing_metrics, dict):
            if existing_metrics == metrics:
                continue
            from .release_reconciliation import compare_release_metrics
            conflicts = compare_release_metrics(existing_metrics, metrics)
            if conflicts:
                prior_conflicts = list(event.get("data_conflicts") or [])
                for conflict in conflicts:
                    if conflict not in prior_conflicts:
                        prior_conflicts.append(conflict)
                event["data_conflicts"] = prior_conflicts[-20:]
                sources = list(event.get("release_data_sources") or [])
                for source_name in (existing_metrics.get("source"), metrics.get("source")):
                    if source_name and source_name not in sources:
                        sources.append(source_name)
                event["release_data_sources"] = sources
                existing_status = str(existing_metrics.get("status") or "")
                incoming_status = str(metrics.get("status") or "")
                # Prefer incoming only when it is official and the current value
                # is secondary. Otherwise keep the existing displayed value and
                # surface both sources; never silently overwrite a disagreement.
                prefer_incoming = (
                    incoming_status.startswith("actuals_from_official")
                    and not existing_status.startswith("actuals_from_official")
                )
                if not prefer_incoming:
                    await _persist_store_write(store, "save_calendar_event", event)
                    await hub.publish("calendar", event)
                    attached += 1
                    continue
            existing_status = str(existing_metrics.get("status") or "")
            incoming_status = str(metrics.get("status") or "")
            if existing_status.startswith("actuals_from_official") and not incoming_status.startswith("actuals_from_official"):
                continue
        event["release_metrics"] = metrics
        event["actual"] = metrics.get("actual") if isinstance(metrics.get("actual"), dict) else {
            key: metrics.get(key) for key in ("nonfarm_payroll_change", "unemployment_rate_percent", "average_hourly_earnings_usd")
            if metrics.get(key) is not None
        }
        event["forecast"] = metrics.get("forecast")
        event["previous"] = metrics.get("previous")
        event["release_status"] = metrics.get("status") or "actuals_from_official_release"
        event["release_source"] = metrics.get("source") or release.get("source")
        event["release_source_url"] = metrics.get("source_url") or release.get("source_url") or release.get("link")
        report_url = release.get("link")
        if report_url and report_url != event["release_source_url"]:
            event["release_report_url"] = report_url
        # Detection time from a secondary series mirror is not the release time.
        event["release_published_at"] = (
            release.get("source_published_at")
            or (release.get("published") if release.get("timestamp_type") != "server_detection_time" else None)
        )
        event["schedule_only"] = False
        await _persist_store_write(store, "save_calendar_event", event)
        await hub.publish("calendar", event)
        attached += 1
    return attached


async def attach_existing_release_metrics(hub, store=None):
    """Reconcile persisted official releases against the current in-memory schedule."""
    releases = {}
    for packet in tuple(getattr(hub, "recent", ())):
        if packet.get("event") in {"news", "story_update"}:
            release = packet.get("data")
            if isinstance(release, dict) and release.get("release_metrics"):
                releases[release.get("id") or release.get("link")] = release
    if store is not None and hasattr(store, "latest_release_items"):
        for release in store.latest_release_items(500):
            releases[release.get("id") or release.get("link")] = release
    for release in releases.values():
        metrics = release.get("release_metrics") if isinstance(release, dict) else None
        if (
            isinstance(metrics, dict)
            and metrics.get("indicator") == "BLS_PRINCIPAL_INDICATORS"
            and isinstance(metrics.get("indicators"), dict)
        ):
            # The compact persisted BLS snapshot is the durable source for
            # CPI/PPI/JOLTS attachments after a restart or delayed calendar load.
            from .bls_indicators import attach_principal_indicators_to_calendar
            detected_at = release.get("published") or release.get("detected") or datetime.now(UTC).isoformat()
            await attach_principal_indicators_to_calendar(
                metrics["indicators"], hub, store, detected_at
            )
        else:
            await attach_release_metrics_to_calendar(hub, release, store)


async def _publish_events(hub, events, store=None):
    for event in events:
        if not is_valid_calendar_event(event):
            log.warning("Rejected malformed calendar event from %s: %r", event.get("source"), event.get("title"))
            continue
        title_key = re.sub(r"[^a-z0-9]+", "", event.get("title", "").lower())
        duplicate = None
        for existing in tuple(hub.calendar_events.values()):
            if existing.get("starts_at") != event.get("starts_at"):
                continue
            existing_key = re.sub(r"[^a-z0-9]+", "", existing.get("title", "").lower())
            if len(title_key) > 8 and (title_key == existing_key or title_key in existing_key or existing_key in title_key):
                duplicate = existing
                break
        if duplicate:
            sources = list(duplicate.get("also_reported_by", []))
            if event.get("source") and event["source"] != duplicate.get("source") and event["source"] not in sources:
                sources.append(event["source"])

            # A stable source identity means this is an update to the same event.
            # Refresh schedule metadata (for example tentative -> exact) while
            # preserving release values already attached by the news pipeline.
            if duplicate.get("id") == event.get("id"):
                release_fields = {
                    key: duplicate.get(key) for key in (
                        "release_metrics", "actual", "forecast", "previous",
                        "release_status", "release_source", "release_source_url", "release_report_url",
                        "release_published_at",
                    ) if duplicate.get(key) is not None
                }
                updated = dict(duplicate)
                updated.update(event)
                for key, value in release_fields.items():
                    if updated.get(key) is None:
                        updated[key] = value
                if sources:
                    updated["also_reported_by"] = sources
                if _calendar_semantic_payload(updated) != _calendar_semantic_payload(duplicate):
                    hub.calendar_events[updated["id"]] = updated
                    await _persist_store_write(store, "save_calendar_event", updated)
                    await hub.publish("calendar", updated)
                continue

            # For a different source identity, prefer the most descriptive title.
            if len(event.get("title", "")) > len(duplicate.get("title", "")):
                old_id = duplicate.get("id")
                reported_by = list(sources)
                release_fields = {
                    key: duplicate.get(key) for key in (
                        "release_metrics", "actual", "forecast", "previous",
                        "release_status", "release_source", "release_source_url",
                        "release_published_at",
                    ) if duplicate.get(key) is not None
                }
                updated = dict(duplicate)
                updated.update(event)
                for key, value in release_fields.items():
                    if updated.get(key) is None:
                        updated[key] = value
                updated["also_reported_by"] = reported_by
                if old_id:
                    hub.calendar_events.pop(old_id, None)
                hub.calendar_events[updated["id"]] = updated
                if old_id and old_id != updated["id"]:
                    await _persist_store_write(store, "delete_calendar_event", old_id)
                await _persist_store_write(store, "save_calendar_event", updated)
                await hub.publish("calendar", updated)
            else:
                if duplicate.get("also_reported_by") != sources:
                    duplicate["also_reported_by"] = sources
                    await _persist_store_write(store, "save_calendar_event", duplicate)
            continue
        previous = hub.calendar_events.get(event["id"])
        if previous is None or _calendar_semantic_payload(previous) != _calendar_semantic_payload(event):
            hub.calendar_events[event["id"]] = event
            await _persist_store_write(store, "save_calendar_event", event)
            await hub.publish("calendar", event)

    await attach_existing_release_metrics(hub, store)


async def economic_calendar(session, hub, store=None):
    """Refresh each official schedule independently so one outage cannot blank the calendar."""
    if not hasattr(hub, "calendar_events"):
        hub.calendar_events = {}
    if not hasattr(hub, "calendar_sources"):
        hub.calendar_sources = {}
    delay = 900
    last_bea_fetch = 0.0
    last_fomc_fetch = 0.0
    last_census_fetch = 0.0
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
                            bls_error = bls_error or str(exc)[:200]
                            log.warning("BLS monthly schedule source failed for %s-%02d: %s", year, month, exc)
            if bls_events:
                await _publish_events(hub, bls_events, store)
                hub.calendar_sources["BLS"] = {"status": "ok", "events": len(bls_events),
                    "transport": "official_ical" if not bls_error else "official_monthly_html_mirror",
                    "last_success": datetime.now(UTC).isoformat(), "url": BLS_ICS}
            else:
                hub.calendar_sources["BLS"] = {"status": "degraded", "last_error": bls_error or "No parseable official BLS schedule entries", "url": BLS_ICS}

            # BEA and FOMC schedules change infrequently. Reuse the same pooled
            # session, but validate them on a six-hour cadence rather than every loop.
            now_mono = time.monotonic()
            if now_mono - last_bea_fetch >= 6 * 3600:
                try:
                    bea_html = await _get_text(session, BEA_SCHEDULE_URL)
                    bea_events = parse_bea_schedule(bea_html)
                    await _publish_events(hub, bea_events, store)
                    hub.calendar_sources["BEA"] = {
                        "status": "ok", "events": len(bea_events),
                        "last_success": datetime.now(UTC).isoformat(),
                        "url": BEA_SCHEDULE_URL,
                    }
                    last_bea_fetch = time.monotonic()
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    last_bea_fetch = time.monotonic() - 5 * 3600
                    hub.calendar_sources["BEA"] = {
                        "status": "degraded",
                        "last_error": str(exc)[:200],
                        "url": BEA_SCHEDULE_URL,
                    }
                    log.warning("BEA calendar refresh failed: %s", exc)

            now_mono = time.monotonic()
            if now_mono - last_fomc_fetch >= 6 * 3600:
                try:
                    fomc_html = await _get_text(session, FOMC_CALENDAR_URL)
                    fomc_events = parse_fomc_calendar(fomc_html)
                    await _publish_events(hub, fomc_events, store)
                    hub.calendar_sources["FOMC"] = {
                        "status": "ok", "events": len(fomc_events),
                        "last_success": datetime.now(UTC).isoformat(),
                        "url": FOMC_CALENDAR_URL,
                    }
                    last_fomc_fetch = time.monotonic()
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    last_fomc_fetch = time.monotonic() - 5 * 3600
                    hub.calendar_sources["FOMC"] = {
                        "status": "degraded",
                        "last_error": str(exc)[:200],
                        "url": FOMC_CALENDAR_URL,
                    }
                    log.warning("FOMC calendar refresh failed: %s", exc)

            now_mono = time.monotonic()
            if now_mono - last_census_fetch >= 6 * 3600:
                try:
                    census_html = await _get_text(session, CENSUS_CALENDAR_URL)
                    census_events = parse_census_schedule(census_html)
                    await _publish_events(hub, census_events, store)
                    hub.calendar_sources["Census"] = {
                        "status": "ok", "events": len(census_events),
                        "last_success": datetime.now(UTC).isoformat(),
                        "url": CENSUS_CALENDAR_URL,
                    }
                    last_census_fetch = time.monotonic()
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    last_census_fetch = time.monotonic() - 5 * 3600
                    hub.calendar_sources["Census"] = {
                        "status": "degraded",
                        "last_error": str(exc)[:200],
                        "url": CENSUS_CALENDAR_URL,
                    }
                    log.warning("Census calendar refresh failed: %s", exc)

            try:
                html = await _get_text(session, STATCAN_URL)
                events = parse_statcan_schedule(html, now=now)
                await _publish_events(hub, events, store)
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
            bls_fallback_events = []
            for year, month in months:
                try:
                    url = BASE.format(mon=MONTHS[month], yy=str(year)[-2:])
                    html = await _get_text(session, url)
                    events = _parse_month(html, year, month)
                    await _publish_events(hub, events, store)
                    total += len(events)
                    if not bls_events:
                        bls_fallback_events.extend(
                            parse_new_york_fed_bls_calendar(html, year, month)
                        )
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    log.warning("New York Fed calendar refresh failed for %s-%02d: %s", year, month, exc)
            if not bls_events and bls_fallback_events:
                await _publish_events(hub, bls_fallback_events, store)
                hub.calendar_sources["BLS"] = {
                    "status": "fallback",
                    "events": len(bls_fallback_events),
                    "transport": "new_york_fed_fallback",
                    "active_source": "Federal Reserve Bank of New York",
                    "primary_error": bls_error or "No parseable BLS schedule events",
                    "last_success": datetime.now(UTC).isoformat(),
                    "url": BLS_ICS,
                    "fallback_url": "https://www.newyorkfed.org/research/calendars/",
                }
            hub.calendar_sources["New York Fed"] = {"status": "ok" if total else "degraded", "events": total,
                "last_success": datetime.now(UTC).isoformat() if total else None,
                "url": "https://www.newyorkfed.org/research/calendars/"}

            log.info("Official calendar refreshed: %s unique events", len(hub.calendar_events))
            delay = 900
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("Economic calendar refresh failed: %s", exc)
            delay = min(delay * 2, 3600)
        await asyncio.sleep(delay)

        await attach_existing_release_metrics(hub, store)

bls_calendar = economic_calendar
