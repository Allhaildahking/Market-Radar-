"""BLS schedule fallback using the public New York Fed calendar.

Adapted from the MIT-licensed implementation in
https://github.com/bockuden/macro-event-telegram-alerts (Copyright 2026
Yehor Maksimov). See THIRD_PARTY_NOTICES.md for the license notice.
"""

from datetime import UTC, datetime
from html.parser import HTMLParser
import re

NYFED_CALENDAR_URL = "https://www.newyorkfed.org/research/calendars/"

_RULES = {
    "consumer price index": (
        "Consumer Price Index",
        "cpi",
        "https://www.bls.gov/news.release/cpi.nr0.htm",
    ),
    "producer price index (ppi)": (
        "Producer Price Index",
        "ppi",
        "https://www.bls.gov/news.release/ppi.nr0.htm",
    ),
    "employment situation": (
        "Employment Situation",
        "employment_situation",
        "https://www.bls.gov/news.release/empsit.nr0.htm",
    ),
    "jolts": (
        "Job Openings and Labor Turnover Survey",
        "jolts",
        "https://www.bls.gov/news.release/jolts.nr0.htm",
    ),
    "productivity & costs": (
        "Productivity and Costs",
        "productivity",
        "https://www.bls.gov/news.release/prod2.nr0.htm",
    ),
    "u.s. import and export price indexes": (
        "U.S. Import and Export Price Indexes",
        "import_export_prices",
        "https://www.bls.gov/news.release/ximpim.nr0.htm",
    ),
    # The NY Fed uses this shorter label on some monthly calendar pages.
    "imports and exports": (
        "U.S. Import and Export Price Indexes",
        "import_export_prices",
        "https://www.bls.gov/news.release/ximpim.nr0.htm",
    ),
    "real earnings": (
        "Real Earnings",
        "real_earnings",
        "https://www.bls.gov/news.release/realer.nr0.htm",
    ),
    "employment cost index": (
        "Employment Cost Index",
        "employment_cost_index",
        "https://www.bls.gov/news.release/eci.nr0.htm",
    ),
}


_IDENTITY_ALIASES = {
    "consumer price index": _RULES["consumer price index"],
    "consumer price indexes": _RULES["consumer price index"],
    "producer price index": _RULES["producer price index (ppi)"],
    "producer price indexes": _RULES["producer price index (ppi)"],
    "producer price index (ppi)": _RULES["producer price index (ppi)"],
    "employment situation": _RULES["employment situation"],
    "jolts": _RULES["jolts"],
    "job openings and labor turnover survey": _RULES["jolts"],
    "job openings and labor turnover": _RULES["jolts"],
    "productivity & costs": _RULES["productivity & costs"],
    "productivity and costs": _RULES["productivity & costs"],
    "u.s. import and export price indexes": _RULES["u.s. import and export price indexes"],
    "import and export price indexes": _RULES["u.s. import and export price indexes"],
    "imports and exports": _RULES["u.s. import and export price indexes"],
    "real earnings": _RULES["real earnings"],
    "employment cost index": _RULES["employment cost index"],
}


def canonical_bls_identity(title, local):
    """Return a stable identity shared by BLS ICS and its NY Fed fallback."""
    normalized = re.sub(r"\s+", " ", str(title or "")).strip().casefold()
    rule = next(
        (
            value
            for alias, value in _IDENTITY_ALIASES.items()
            if normalized == alias
            or normalized.startswith(alias + ",")
            or normalized.startswith(alias + " for ")
            or normalized.startswith(alias + " (")
        ),
        None,
    )
    if rule is None:
        return None
    return f"bls:{rule[1]}:{local.astimezone(UTC).isoformat()}"


class _MonthlyBlsParser(HTMLParser):
    """Read only reviewed BLS release labels and their displayed ET times."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.matches = []
        self._td_depth = 0
        self._day = None
        self._anchor_text = None
        self._anchor_parts = []
        self._pending_rule = None

    def handle_starttag(self, tag, attrs):
        del attrs
        if tag == "td":
            self._td_depth += 1
            if self._td_depth == 1:
                self._day = None
                self._pending_rule = None
        elif tag == "a" and self._td_depth:
            self._anchor_text = True
            self._anchor_parts = []

    def handle_endtag(self, tag):
        if tag == "a" and self._anchor_text:
            label = re.sub(r"\s+", " ", "".join(self._anchor_parts)).strip().casefold()
            label = re.sub(r"\s*\((?:revised|preliminary)\)\s*$", "", label)
            self._pending_rule = _RULES.get(label)
            self._anchor_text = None
        elif tag == "td" and self._td_depth:
            self._td_depth -= 1
            if self._td_depth == 0:
                self._day = None
                self._pending_rule = None

    def handle_data(self, data):
        if not self._td_depth:
            return
        if self._anchor_text:
            self._anchor_parts.append(data)
            return
        value = " ".join(data.split())
        if not value:
            return
        if self._day is None and value.isdigit() and 1 <= int(value) <= 31:
            self._day = int(value)
            return
        if self._pending_rule and self._day is not None:
            match = re.fullmatch(r"\((\d{1,2}:\d{2})\)", value)
            if match:
                self.matches.append((self._day, self._pending_rule, match.group(1)))
                self._pending_rule = None


def parse_new_york_fed_bls_calendar(html, year, month, retrieved_at=None):
    """Return BLS-attributed events parsed from one NY Fed monthly page.

    The NY Fed calendar is a fallback schedule, not a BLS response. Each
    normalized event keeps the BLS release page as its destination and records
    the NY Fed as the schedule provider.
    """
    from zoneinfo import ZoneInfo
    from .calendar import _make_event

    retrieved_at = retrieved_at or datetime.now(UTC)
    if retrieved_at.tzinfo is None or retrieved_at.utcoffset() != UTC.utcoffset(retrieved_at):
        raise ValueError("retrieved_at must be timezone-aware UTC")
    if not 1 <= month <= 12:
        raise ValueError("month must be between 1 and 12")

    parser = _MonthlyBlsParser()
    parser.feed(html or "")
    parser.close()
    eastern = ZoneInfo("America/New_York")
    events = []
    seen = set()
    for day, rule, time_text in parser.matches:
        title, family, release_url = rule
        try:
            local = datetime.strptime(
                f"{year:04d}-{month:02d}-{day:02d} {time_text}",
                "%Y-%m-%d %H:%M",
            ).replace(tzinfo=eastern)
        except ValueError:
            continue
        identity = f"bls:{family}:{local.astimezone(UTC).isoformat()}"
        if identity in seen:
            continue
        seen.add(identity)
        event = _make_event(
            title, local, "US Bureau of Labor Statistics", release_url, "US",
            identity, "America/New_York",
        )
        if event:
            event.update({
                "schedule_provider": "Federal Reserve Bank of New York",
                "schedule_provider_url": f"{NYFED_CALENDAR_URL}i-{local.strftime('%b').lower()}{year % 100:02d}.html",
                "schedule_status": "tentative",
                "fallback_source": True,
                "fetched_at": retrieved_at.isoformat(),
            })
            events.append(event)
    return events
