from datetime import UTC, datetime

import pytest

from market_radar.official_schedules import parse_bea_schedule, parse_fomc_calendar

RETRIEVED_AT = datetime(2026, 9, 3, 12, tzinfo=UTC)


def test_bea_schedule_normalizes_gdp_and_pce_with_official_links():
    html = open("market_radar/tests/fixtures/bea_schedule.html", encoding="utf-8").read()
    events = parse_bea_schedule(html, RETRIEVED_AT)
    assert [event["title"] for event in events] == [
        "Gross Domestic Product (GDP)",
        "Personal Income and Outlays (PCE)",
        "Gross Domestic Product (GDP)",
        "Personal Income and Outlays (PCE)",
        "Gross Domestic Product (GDP)",
        "Personal Income and Outlays (PCE)",
    ]
    assert events[0]["starts_at"] == "2026-08-26T12:30:00+00:00"
    assert events[-2]["starts_at"] == "2026-11-25T13:30:00+00:00"
    assert events[0]["source_url"].startswith("https://www.bea.gov/")
    assert events[0]["schedule_provider"] == "U.S. Bureau of Economic Analysis"


def test_bea_schedule_rejects_missing_family_and_external_links():
    html = open("market_radar/tests/fixtures/bea_schedule.html", encoding="utf-8").read()
    with pytest.raises(ValueError, match="missing reviewed families"):
        parse_bea_schedule(html.replace("Personal Income and Outlays,", "Household Spending,"), RETRIEVED_AT)
    with pytest.raises(ValueError, match="must use HTTPS on bea.gov"):
        parse_bea_schedule(html.replace("/news/2026/gdp-second-estimate-and-corporate-profits-2nd-quarter-2026", "https://example.com/gdp"), RETRIEVED_AT)


def test_fomc_calendar_builds_statement_and_press_conference_for_eight_meetings():
    html = open("market_radar/tests/fixtures/fomc_calendar.html", encoding="utf-8").read()
    events = parse_fomc_calendar(html, RETRIEVED_AT)
    assert len(events) == 32
    assert events[0]["title"] == "FOMC Policy Statement"
    assert events[1]["title"] == "FOMC Chair Press Conference"
    assert events[0]["starts_at"] == "2026-01-28T19:00:00+00:00"
    assert events[1]["starts_at"] == "2026-01-28T19:30:00+00:00"
    assert events[2]["starts_at"] == "2026-03-18T18:00:00+00:00"
    assert events[-1]["schedule_status"] == "tentative"
    assert events[-1]["starts_at"] == "2027-11-17T19:30:00+00:00"
    assert all(event["schedule_status"] == "tentative" for event in events[16:])
    assert events[0]["source_url"].startswith("https://www.federalreserve.gov/")


def test_fomc_calendar_rejects_missing_meeting_or_mismatched_official_link():
    html = open("market_radar/tests/fixtures/fomc_calendar.html", encoding="utf-8").read()
    with pytest.raises(ValueError, match="exactly 8 regular meetings"):
        parse_fomc_calendar(html.replace("8-9*", "9 (unscheduled)"), RETRIEVED_AT)
    with pytest.raises(ValueError, match="link date does not match"):
        parse_fomc_calendar(html.replace("monetary20260128a.htm", "monetary20260129a.htm"), RETRIEVED_AT)
