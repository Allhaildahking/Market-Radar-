from datetime import datetime
from zoneinfo import ZoneInfo

from market_radar.calendar import parse_icalendar, parse_statcan_schedule


def test_bls_ics_event_is_normalized_from_eastern_to_utc():
    payload = """BEGIN:VCALENDAR
BEGIN:VEVENT
UID:employment-situation-20261204
DTSTART;TZID=America/New_York:20261204T083000
SUMMARY:Employment Situation\\\\, November 2026
URL:https://www.bls.gov/news.release/empsit.nr0.htm
END:VEVENT
END:VCALENDAR"""
    events = parse_icalendar(payload)
    assert len(events) == 1
    event = events[0]
    assert event["title"] == "Employment Situation, November 2026"
    assert event["starts_at"] == "2026-12-04T13:30:00+00:00"
    assert event["country"] == "US"
    assert event["verified"] is True


def test_statcan_schedule_includes_today_release_at_official_daily_time():
    html = """<html><body>
    <h2>Upcoming releases</h2>
    <h3>December 4</h3>
    <ul><li>Labour Force Survey, November 2026</li>
    <li>Production of principal field crops, November 2026</li></ul>
    <h3>December 8</h3><ul><li>Canadian international merchandise trade, October 2026</li></ul>
    </body></html>"""
    now = datetime(2026, 12, 4, 9, 0, tzinfo=ZoneInfo("America/New_York"))
    events = parse_statcan_schedule(html, now=now)
    assert len(events) == 3
    labour = next(event for event in events if "Labour Force Survey" in event["title"])
    assert labour["starts_at"] == "2026-12-04T13:30:00+00:00"
    assert labour["country"] == "CA"
    assert labour["source"] == "Statistics Canada"
