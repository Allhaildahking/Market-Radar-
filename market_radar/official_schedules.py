"""Official BEA, Census and Federal Reserve calendar adapters.

The reviewed parsing and validation approach is adapted from the MIT-licensed
macro-event-telegram-alerts project:
https://github.com/bockuden/macro-event-telegram-alerts
See THIRD_PARTY_NOTICES.md for attribution and license terms.
"""

from datetime import UTC, date, datetime, time, timedelta
from hashlib import sha256
import re
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

BEA_SCHEDULE_URL = "https://www.bea.gov/news/schedule/full"
CENSUS_CALENDAR_URL = "https://www.census.gov/economic-indicators/calendar-listview.html"
FOMC_CALENDAR_URL = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
EASTERN = ZoneInfo("America/New_York")

_BEA_FAMILIES = {
    "gdp": (
        "Gross Domestic Product (GDP)",
        (
            "GDP (Advance Estimate)",
            "GDP (Second Estimate)",
            "GDP (Third Estimate)",
            "GDP (Updated Estimate)",
            "Gross Domestic Product,",
        ),
    ),
    "pce": (
        "Personal Income and Outlays (PCE)",
        ("Personal Income and Outlays,",),
    ),
}
_FOMC_MONTHS = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3,
    "april": 4, "apr": 4, "may": 5, "june": 6, "jun": 6, "july": 7,
    "jul": 7, "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10, "november": 11, "nov": 11, "december": 12,
    "dec": 12,
}
_REGULAR_DATES = re.compile(r"^(\d{1,2})-(\d{1,2})(?:\*)?$")
_STATEMENT_PATH = re.compile(r"^/newsevents/pressreleases/monetary(\d{8})a\.htm$", re.I)
_PRESS_PATH = re.compile(r"^/monetarypolicy/fomc(?:press|pres)conf(\d{8})\.htm$", re.I)


def _require_utc(value):
    if value.tzinfo is None or value.utcoffset() is None or value.utcoffset() != timedelta(0):
        raise ValueError("retrieved_at must be timezone-aware UTC")


def _source_url(base, href, allowed_host):
    if not href:
        return base
    url = urljoin(base, href)
    parsed = urlsplit(url)
    hostname = parsed.hostname.casefold() if parsed.hostname else ""
    if parsed.scheme != "https" or not (hostname == allowed_host or hostname.endswith("." + allowed_host)):
        raise ValueError(f"release URL must use HTTPS on {allowed_host}")
    return url


def _eastern_datetime(year, month, day, clock):
    naive = datetime.strptime(
        f"{year:04d}-{month:02d}-{day:02d} {clock}", "%Y-%m-%d %I:%M %p"
    )
    candidates = {}
    for fold in (0, 1):
        candidate = naive.replace(tzinfo=EASTERN, fold=fold)
        round_trip = candidate.astimezone(UTC).astimezone(EASTERN)
        if round_trip.replace(tzinfo=None) == naive:
            candidates[candidate.utcoffset()] = candidate
    if not candidates:
        raise ValueError("release uses a nonexistent Eastern time")
    if len(candidates) > 1:
        raise ValueError("release uses an ambiguous Eastern time")
    return next(iter(candidates.values()))


def parse_bea_schedule(html, retrieved_at=None):
    """Normalize GDP and Personal Income and Outlays from BEA's official schedule."""
    from .calendar import _make_event

    retrieved_at = retrieved_at or datetime.now(UTC)
    _require_utc(retrieved_at)
    soup = BeautifulSoup(html or "", "html.parser")
    tables = soup.find_all("table", id="release-schedule-table")
    if len(tables) != 1:
        raise ValueError("BEA schedule must contain exactly one release-schedule-table")
    table = tables[0]
    years = []
    for header in table.find_all("th"):
        match = re.fullmatch(r"Year\s+(20\d{2})", " ".join(header.stripped_strings))
        if match:
            years.append(int(match.group(1)))
    if len(years) != 1:
        raise ValueError("BEA schedule must contain exactly one year header")
    year = years[0]
    events = []
    families_seen = set()
    source_ids = set()

    for row in table.select("tbody tr"):
        classes = row.get("class", [])
        kind_classes = [value for value in classes if value.startswith("scheduled-releases-type-")]
        if kind_classes != ["scheduled-releases-type-press"]:
            continue
        title_node = row.select_one("td.release-title")
        if title_node is None:
            raise ValueError("BEA press row has no release title")
        source_title = " ".join(title_node.stripped_strings)
        normalized = " ".join(source_title.split()).casefold()
        matched = None
        for family_key, (family_title, prefixes) in _BEA_FAMILIES.items():
            if any(
                normalized == prefix.casefold()
                or normalized.startswith(prefix.casefold() + " ")
                or normalized.startswith(prefix.casefold() + ", ")
                for prefix in prefixes
            ):
                matched = (family_key, family_title)
                break
        if matched is None:
            continue

        date_node = row.select_one(".release-date")
        time_node = row.select_one("small.text-muted")
        if date_node is None or time_node is None:
            raise ValueError(f"BEA {matched[1]} has no date or scheduled time")
        date_text = " ".join(date_node.stripped_strings)
        time_text = " ".join(time_node.stripped_strings)
        try:
            naive = datetime.strptime(
                f"{year} {date_text} {time_text}", "%Y %B %d %I:%M %p"
            )
        except ValueError as error:
            raise ValueError("BEA release date or time is invalid") from error
        local = _eastern_datetime(year, naive.month, naive.day, time_text)
        links = row.find_all("a", href=True)
        if len(links) > 1:
            raise ValueError("BEA release row has multiple source links")
        release_url = _source_url(
            BEA_SCHEDULE_URL, links[0]["href"].strip() if links else None, "bea.gov"
        )
        digest = sha256(normalized.encode()).hexdigest()[:20]
        source_id = f"bea:{matched[0]}:{digest}"
        if source_id in source_ids:
            raise ValueError("BEA schedule contains duplicate release identities")
        source_ids.add(source_id)
        event = _make_event(
            matched[1], local, "U.S. Bureau of Economic Analysis", release_url, "US",
            source_id, "America/New_York",
        )
        if event:
            event.update({
                "schedule_provider": "U.S. Bureau of Economic Analysis",
                "schedule_provider_url": BEA_SCHEDULE_URL,
                "schedule_status": "scheduled",
                "fetched_at": retrieved_at.isoformat(),
            })
            events.append(event)
            families_seen.add(matched[0])

    missing = set(_BEA_FAMILIES) - families_seen
    if missing:
        raise ValueError("BEA schedule is missing reviewed families: " + ", ".join(sorted(missing)))
    return events


def _fomc_rows(html):
    soup = BeautifulSoup(html or "", "html.parser")
    rows = []
    current_year = None
    for node in soup.find_all(["h4", "div"]):
        if node.name == "h4":
            match = re.fullmatch(r"(20\d{2}) FOMC Meetings", " ".join(node.stripped_strings))
            if match:
                current_year = int(match.group(1))
            continue
        if "fomc-meeting" not in node.get("class", []):
            continue
        if current_year is None:
            raise ValueError("FOMC meeting appears before a year heading")
        month_node = node.select_one(".fomc-meeting__month")
        date_node = node.select_one(".fomc-meeting__date")
        if month_node is None or date_node is None:
            # The current Fed page can place a non-policy strategy-meeting
            # notice in the same row family. It is not a scheduled FOMC decision.
            if "monetary policy strategy meeting" in node.get_text(" ", strip=True).casefold():
                continue
            raise ValueError("FOMC meeting has no month or date")
        date_label = " ".join(date_node.stripped_strings)
        if "monetary policy strategy meeting" in date_label.casefold():
            continue
        links = [
            {"text": " ".join(link.stripped_strings), "href": link["href"].strip()}
            for link in node.find_all("a", href=True)
        ]
        rows.append({
            "year": current_year,
            "month": " ".join(month_node.stripped_strings),
            "dates": " ".join(date_node.stripped_strings),
            "links": links,
        })
    return rows


def _fomc_decision_date(row):
    match = _REGULAR_DATES.fullmatch(row["dates"])
    if match is None:
        raise ValueError(f"unsupported FOMC meeting date label: {row['dates']}")
    month_parts = [part.strip().casefold() for part in row["month"].split("/")]
    if len(month_parts) not in {1, 2} or any(not part for part in month_parts):
        raise ValueError(f"invalid FOMC month label: {row['month']}")
    month = _FOMC_MONTHS.get(month_parts[-1])
    if month is None:
        raise ValueError(f"unsupported FOMC month label: {row['month']}")
    try:
        start = date(row["year"], month, int(match.group(1)))
        decision = date(row["year"], month, int(match.group(2)))
    except ValueError as error:
        raise ValueError(f"invalid FOMC decision date: {row['dates']}") from error
    if start >= decision:
        raise ValueError(f"FOMC meeting dates must be chronological: {row['dates']}")
    return decision


def _fomc_link(row, decision_date, kind, retrieved_date):
    if kind == "statement":
        pattern = _STATEMENT_PATH
        candidates = [
            (link, match)
            for link in row["links"]
            if (match := pattern.fullmatch(urlsplit(link["href"]).path)) is not None
        ]
    else:
        pattern = _PRESS_PATH
        candidates = [
            (link, match)
            for link in row["links"]
            if link["text"].casefold() == "press conference"
            and (match := pattern.fullmatch(urlsplit(link["href"]).path)) is not None
        ]
    if len(candidates) > 1:
        raise ValueError(f"FOMC meeting has multiple {kind} links")
    if not candidates:
        if decision_date < retrieved_date:
            raise ValueError(f"past FOMC meeting has no official {kind} link")
        return FOMC_CALENDAR_URL
    link, match = candidates[0]
    if match.group(1) != decision_date.strftime("%Y%m%d"):
        raise ValueError(f"FOMC {kind} link date does not match meeting")
    return _source_url(FOMC_CALENDAR_URL, link["href"], "federalreserve.gov")


def parse_fomc_calendar(html, retrieved_at=None):
    """Normalize scheduled FOMC statements and press conferences."""
    from .calendar import _make_event

    retrieved_at = retrieved_at or datetime.now(UTC)
    _require_utc(retrieved_at)
    retrieved_date = retrieved_at.astimezone(EASTERN).date()
    rows = _fomc_rows(html)
    target_years = sorted({row["year"] for row in rows if row["year"] >= retrieved_date.year})
    if not target_years:
        raise ValueError("FOMC calendar has no current or future year")

    events = []
    for year in target_years:
        year_rows = [
            row for row in rows
            if row["year"] == year
            and "notation vote" not in row["dates"].casefold()
            and "unscheduled" not in row["dates"].casefold()
        ]
        meetings = [(_fomc_decision_date(row), row) for row in year_rows]
        if len(meetings) != 8:
            raise ValueError(f"FOMC {year} calendar must contain exactly 8 regular meetings")
        dates = [day for day, _ in meetings]
        if dates != sorted(dates) or len(dates) != len(set(dates)):
            raise ValueError(f"FOMC {year} meetings must be unique and chronological")

        for ordinal, (decision_date, row) in enumerate(meetings, start=1):
            precision = "exact" if decision_date <= retrieved_date else "tentative"
            for kind, title, hour, minute in (
                ("statement", "FOMC Policy Statement", 14, 0),
                ("press_conference", "FOMC Chair Press Conference", 14, 30),
            ):
                source_url = _fomc_link(row, decision_date, kind, retrieved_date)
                local = datetime.combine(decision_date, time(hour, minute)).replace(tzinfo=EASTERN)
                source_id = f"fomc:{year}:{ordinal:02d}:{kind}"
                event = _make_event(
                    title, local, "Federal Open Market Committee", source_url, "US",
                    source_id, "America/New_York",
                )
                if event:
                    event.update({
                        "schedule_provider": "Board of Governors of the Federal Reserve System",
                        "schedule_provider_url": FOMC_CALENDAR_URL,
                        "schedule_status": precision,
                        "timing_precision": precision,
                        "fetched_at": retrieved_at.isoformat(),
                    })
                    events.append(event)
    return events



def parse_census_schedule(html, retrieved_at=None):
    """Normalize the official Census advance monthly retail-sales schedule."""
    from .calendar import _make_event

    retrieved_at = retrieved_at or datetime.now(UTC)
    _require_utc(retrieved_at)
    soup = BeautifulSoup(html or "", "html.parser")
    events = []
    seen = set()
    for row in soup.find_all("tr"):
        cells = row.find_all("td", recursive=False)
        if len(cells) < 3:
            continue
        title = " ".join(cells[0].stripped_strings)
        if title.casefold() != "advance monthly sales for retail and food services":
            continue
        date_text = " ".join(cells[1].stripped_strings)
        time_text = " ".join(cells[2].stripped_strings)
        try:
            scheduled = datetime.strptime(
                f"{date_text} {time_text}", "%B %d, %Y %I:%M %p"
            )
            local = _eastern_datetime(
                scheduled.year, scheduled.month, scheduled.day, time_text
            )
        except ValueError as error:
            raise ValueError("Census retail release date or time is invalid") from error
        source_id = f"census:retail:{local.date().isoformat()}"
        if source_id in seen:
            continue
        seen.add(source_id)
        event = _make_event(
            "Advance Monthly Sales for Retail and Food Services",
            local,
            "U.S. Census Bureau",
            CENSUS_CALENDAR_URL,
            "US",
            source_id,
            "America/New_York",
        )
        if event:
            event.update({
                "schedule_provider": "U.S. Census Bureau",
                "schedule_provider_url": CENSUS_CALENDAR_URL,
                "schedule_status": "scheduled",
                "fetched_at": retrieved_at.isoformat(),
            })
            events.append(event)
    if not events:
        raise ValueError("Census calendar contains no reviewed retail releases")
    return events
