from datetime import UTC, datetime

from market_radar.bls_failover import parse_new_york_fed_bls_calendar
from market_radar.calendar import parse_icalendar

RETRIEVED_AT = datetime(2026, 9, 12, 10, tzinfo=UTC)

CALENDAR = """<table><tr>
<td><div>04<br/><a>Employment Situation</a><br/>(08:30)</div></td>
<td><div>10<br/><a>Producer Price Index (PPI)</a><br/>(08:30)</div></td>
<td><div>11<br/><a>Consumer Price Index</a><br/>(08:30)</div></td>
<td><div>29<br/><a>JOLTS</a><br/>(10:00)</div></td>
</tr></table>"""


def test_fallback_parses_four_reviewed_release_families_in_eastern_time():
    events = parse_new_york_fed_bls_calendar(
        CALENDAR, 2026, 9, retrieved_at=RETRIEVED_AT
    )
    assert [event["title"] for event in events] == [
        "Employment Situation",
        "Producer Price Index",
        "Consumer Price Index",
        "Job Openings and Labor Turnover Survey",
    ]
    assert events[0]["starts_at"] == "2026-09-04T12:30:00+00:00"
    assert events[-1]["starts_at"] == "2026-09-29T14:00:00+00:00"
    assert all(event["source"] == "US Bureau of Labor Statistics" for event in events)
    assert all(event["schedule_provider"] == "Federal Reserve Bank of New York" for event in events)
    assert all(event["schedule_status"] == "tentative" for event in events)


def test_fallback_and_primary_ics_share_canonical_event_identity():
    primary = parse_icalendar(
        """BEGIN:VCALENDAR
BEGIN:VEVENT
UID:unrelated-uid
DTSTART;TZID=America/New_York:20260911T083000
SUMMARY:Consumer Price Index, August 2026
END:VEVENT
END:VCALENDAR"""
    )
    fallback = parse_new_york_fed_bls_calendar(
        "<td><div>11<a>Consumer Price Index</a>(08:30)</div></td>",
        2026, 9, retrieved_at=RETRIEVED_AT,
    )
    assert primary[0]["id"] == fallback[0]["id"]


def test_unreviewed_events_are_not_misclassified_as_bls_releases():
    events = parse_new_york_fed_bls_calendar(
        "<td><div>15<a>Empire State Manufacturing Survey</a>(08:30)</div></td>",
        2026, 9, retrieved_at=RETRIEVED_AT,
    )
    assert events == []


def test_invalid_day_is_ignored_without_creating_an_event():
    events = parse_new_york_fed_bls_calendar(
        "<td><div>31<a>Consumer Price Index</a>(08:30)</div></td>",
        2026, 9, retrieved_at=RETRIEVED_AT,
    )
    assert events == []
