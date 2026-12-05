from datetime import UTC, datetime

import pytest

from market_radar.official_schedules import parse_census_schedule

RETRIEVED_AT = datetime(2026, 12, 4, 12, tzinfo=UTC)


def test_census_schedule_parses_retail_sales_dates_in_eastern_time():
    html = open("market_radar/tests/fixtures/census_calendar.html", encoding="utf-8").read()
    events = parse_census_schedule(html, RETRIEVED_AT)
    assert len(events) == 2
    assert events[0]["starts_at"] == "2027-01-15T13:30:00+00:00"
    assert events[0]["title"] == "Advance Monthly Sales for Retail and Food Services"
    assert events[0]["source"] == "U.S. Census Bureau"
    assert events[0]["schedule_provider"] == "U.S. Census Bureau"


def test_census_schedule_rejects_missing_reviewed_release():
    with pytest.raises(ValueError, match="no reviewed retail releases"):
        parse_census_schedule("<html>no retail rows</html>", RETRIEVED_AT)
