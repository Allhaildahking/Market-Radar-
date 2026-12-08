from datetime import datetime
from zoneinfo import ZoneInfo

from market_radar.calendar import parse_icalendar, parse_statcan_schedule


def test_bls_ics_event_is_normalized_from_eastern_to_utc():
    payload = """BEGIN:VCALENDAR
BEGIN:VEVENT
UID:employment-situation-20261204
DTSTART;TZID=America/New_York:20261204T083000
SUMMARY:Employment Situation\\, November 2026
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
    <ul><li><p>(lockup)Labour Force Survey, November 2026</p><p class="contact">(Andrew Fields, 613-290-1655)</p></li>
    <li>Production of principal field crops, November 2026<p class="contact">(John Seay, 613-796-2719)</p></li></ul>
    <h2>December 8</h2><ul><li>Canadian international merchandise trade, October 2026<p class="contact">(Benoît Carrière, 613-415-5305)</p></li></ul>
    <p>Produced by Statistics Canada, November 27, 2026.</p>
    </body></html>"""
    now = datetime(2026, 12, 4, 9, 0, tzinfo=ZoneInfo("America/New_York"))
    events = parse_statcan_schedule(html, now=now)
    assert len(events) == 3
    labour = next(event for event in events if "Labour Force Survey" in event["title"])
    assert labour["starts_at"] == "2026-12-04T13:30:00+00:00"
    assert labour["title"] == "Labour Force Survey, November 2026"
    assert labour["country"] == "CA"
    assert labour["source"] == "Statistics Canada"


def test_bls_monthly_schedule_mirror_parses_release_time_and_timezone():
    from market_radar.calendar import parse_bls_schedule_list

    html = """<table><tr><td><h1>December 2026</h1></td></tr><tr><td>
    <table><thead><tr><th><p>Date</p></th><th><p>Time</p></th><th><p>Release</p></th></tr></thead>
    <tbody><tr><td><p>Friday, December 4, 2026</p></td><td><p>08:30 AM</p></td>
    <td><p><strong>Employment Situation</strong> for November 2026</p></td></tr>
    <tr><td><p>Tuesday, December 8, 2026</p></td><td><p>08:30 AM</p></td>
    <td><p><strong>Productivity and Costs (R)</strong> for Third Quarter 2026</p></td></tr></tbody></table>
    </td></tr></table><p>Last Modified Date: November 09, 2026</p>"""
    events = parse_bls_schedule_list(html, 2026, 12)
    assert len(events) == 2
    event = next(item for item in events if "Employment Situation" in item["title"])
    assert event["starts_at"] == "2026-12-04T13:30:00+00:00"
    assert event["country"] == "US"
    assert event["source"] == "US Bureau of Labor Statistics"


def test_bls_mirror_schedule_rejects_stale_snapshot():
    from market_radar.calendar import parse_bls_schedule_list

    html = """<table><tr><td>Friday, December 4, 2026</td><td>08:30 AM</td>
    <td>Employment Situation for November 2026</td></tr></table>
    <p>Last Modified Date: September 29, 2025</p>"""
    assert parse_bls_schedule_list(html, 2026, 12) == []


def test_bls_mirror_accepts_current_schedule_rows_with_frozen_footer_date():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from market_radar.calendar import parse_bls_schedule_list

    html = """<table><tr><td>Date</td><td>Time</td><td>Release</td></tr>
    <tr><td>Friday, December 4, 2026</td><td>08:30 AM</td>
    <td>Employment Situation for November 2026</td></tr>
    <tr><td>Thursday, December 10, 2026</td><td>08:30 AM</td>
    <td>Consumer Price Index for November 2026</td></tr></table>
    <p>Last Modified Date: September 29, 2025</p>"""
    now = datetime(2026, 12, 4, 9, 0, tzinfo=ZoneInfo("America/New_York"))
    events = parse_bls_schedule_list(
        html, 2026, 12,
        source_url="https://blsmon1.bls.gov/schedule/2026/12_sched_list.htm",
        now=now,
    )
    assert len(events) == 2
    assert {event["title"] for event in events} == {
        "Employment Situation for November 2026",
        "Consumer Price Index for November 2026",
    }


def test_calendar_deduplication_keeps_the_most_descriptive_title():
    import asyncio
    from market_radar.calendar import _publish_events

    class Hub:
        def __init__(self):
            self.calendar_events = {}
            self.published = []

        async def publish(self, name, event):
            self.published.append((name, event.copy()))

    hub = Hub()
    short = {
        "id": "short", "title": "Labour Force Survey,", "starts_at": "2026-12-04T13:30:00+00:00",
        "source": "Statistics Canada",
    }
    detailed = {
        "id": "detailed", "title": "Labour Force Survey, November 2026",
        "starts_at": "2026-12-04T13:30:00+00:00", "source": "Statistics Canada",
    }
    asyncio.run(_publish_events(hub, [short, detailed]))
    assert len(hub.calendar_events) == 1
    event = next(iter(hub.calendar_events.values()))
    assert event["title"] == "Labour Force Survey, November 2026"


def test_statcan_parser_preserves_reference_period_near_contact_details():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from market_radar.calendar import parse_statcan_schedule

    html = """<html><body><h3>December 4</h3><ul>
    <li>Labour Force Survey,<p class="contact">November 2026 (Andrew Fields, 613-290-1655)</p></li>
    </ul></body></html>"""
    now = datetime(2026, 12, 4, 9, 0, tzinfo=ZoneInfo("America/New_York"))
    events = parse_statcan_schedule(html, now=now)
    assert len(events) == 1
    assert events[0]["title"] == "Labour Force Survey, November 2026"


def test_statcan_labour_force_survey_uses_previous_month_reference_period():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from market_radar.calendar import parse_statcan_schedule

    html = """<html><body><h3>December 4</h3><ul>
    <li>Labour Force Survey,</li>
    </ul></body></html>"""
    now = datetime(2026, 12, 4, 9, 0, tzinfo=ZoneInfo("America/New_York"))
    events = parse_statcan_schedule(html, now=now)
    assert len(events) == 1
    assert events[0]["title"] == "Labour Force Survey, November 2026"


def test_event_utc_timestamp_converts_to_lagos_time_during_us_standard_time():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from market_radar.calendar import _make_event

    source_time = datetime(2026, 12, 4, 8, 30, tzinfo=ZoneInfo("America/New_York"))
    event = _make_event("Employment Situation", source_time, "BLS", "https://www.bls.gov", "US")
    utc_time = datetime.fromisoformat(event["starts_at"])
    lagos_time = utc_time.astimezone(ZoneInfo("Africa/Lagos"))
    assert event["starts_at"] == "2026-12-04T13:30:00+00:00"
    assert lagos_time.strftime("%Y-%m-%d %H:%M") == "2026-12-04 14:30"


def test_event_utc_timestamp_converts_to_lagos_time_during_us_daylight_time():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from market_radar.calendar import _make_event

    source_time = datetime(2026, 7, 10, 8, 30, tzinfo=ZoneInfo("America/New_York"))
    event = _make_event("Employment Situation", source_time, "BLS", "https://www.bls.gov", "US")
    utc_time = datetime.fromisoformat(event["starts_at"])
    lagos_time = utc_time.astimezone(ZoneInfo("Africa/Lagos"))
    assert event["starts_at"] == "2026-07-10T12:30:00+00:00"
    assert lagos_time.strftime("%Y-%m-%d %H:%M") == "2026-07-10 13:30"


def test_official_release_metrics_attach_to_matching_calendar_event():
    import asyncio
    from market_radar.calendar import attach_release_metrics_to_calendar

    class Hub:
        def __init__(self):
            self.calendar_events = {
                "nfp": {
                    "id": "nfp",
                    "title": "Employment Situation for November 2026",
                    "starts_at": "2026-12-04T13:30:00+00:00",
                    "schedule_only": True,
                }
            }
            self.published = []

        async def publish(self, event_name, data):
            self.published.append((event_name, data.copy()))

    hub = Hub()
    release = {
        "published": "2026-12-04T13:30:02+00:00",
        "source": "US BLS Employment Situation",
        "link": "https://www.bls.gov/news.release/empsit.nr0.htm",
        "release_metrics": {
            "indicator": "NFP",
            "status": "actuals_from_official_release",
            "nonfarm_payroll_change": -6000,
            "unemployment_rate_percent": 4.0,
            "forecast": None,
        },
    }
    attached = asyncio.run(attach_release_metrics_to_calendar(hub, release))
    event = hub.calendar_events["nfp"]
    assert attached == 1
    assert event["actual"]["nonfarm_payroll_change"] == -6000
    assert event["actual"]["unemployment_rate_percent"] == 4.0
    assert event["schedule_only"] is False
    assert hub.published[-1][0] == "calendar"


def test_calendar_reconciles_release_metrics_from_persisted_store(tmp_path):
    import asyncio
    from market_radar.calendar import attach_existing_release_metrics
    from market_radar.storage import Store

    class Hub:
        def __init__(self):
            self.calendar_events = {
                "nfp": {
                    "id": "nfp", "title": "Employment Situation for November 2026",
                    "starts_at": "2026-12-04T13:30:00+00:00", "schedule_only": True,
                }
            }
            self.recent = []
            self.published = []
        async def publish(self, name, data):
            self.published.append((name, data.copy()))

    store = Store(str(tmp_path / "calendar-reconcile.sqlite3"))
    store.save_item({
        "id": "release-1", "source": "US BLS Employment Situation",
        "title": "The Employment Situation - November 2026",
        "link": "https://www.bls.gov/news.release/empsit.nr0.htm",
        "published": "2026-12-04T13:30:02+00:00",
        "detected": "2026-12-04T13:31:00+00:00", "level": "HIGH",
        "release_metrics": {
            "indicator": "NFP", "status": "actuals_from_official_release",
            "nonfarm_payroll_change": 165000, "unemployment_rate_percent": 4.1,
        },
    })
    hub = Hub()
    asyncio.run(attach_existing_release_metrics(hub, store))
    event = hub.calendar_events["nfp"]
    assert event["actual"]["nonfarm_payroll_change"] == 165000
    assert event["actual"]["unemployment_rate_percent"] == 4.1
    assert event["schedule_only"] is False
    assert hub.published[-1][0] == "calendar"
    store.close()


def test_calendar_duplicate_merge_does_not_erase_attached_release_actuals():
    import asyncio
    from market_radar.calendar import _publish_events

    class Hub:
        def __init__(self):
            self.calendar_events = {
                "original": {
                    "id": "original", "title": "Employment Situation",
                    "starts_at": "2026-12-04T13:30:00+00:00",
                    "release_metrics": {"indicator": "NFP"},
                    "actual": {"nonfarm_payroll_change": 165000},
                    "schedule_only": False,
                }
            }
            self.recent = []
        async def publish(self, *_):
            pass

    hub = Hub()
    incoming = {
        "id": "more-descriptive", "title": "Employment Situation for November 2026",
        "starts_at": "2026-12-04T13:30:00+00:00", "source": "Second official source",
    }
    asyncio.run(_publish_events(hub, [incoming]))
    event = next(iter(hub.calendar_events.values()))
    assert event["title"] == "Employment Situation for November 2026"
    assert event["release_metrics"] == {"indicator": "NFP"}
    assert event["actual"]["nonfarm_payroll_change"] == 165000
    assert event["schedule_only"] is False


def test_statcan_rejects_boilerplate_paragraphs_and_cloudflare_email_tokens():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from market_radar.calendar import parse_statcan_schedule

    html = """<html><body>
    <h2>Upcoming releases</h2><h3>December 4</h3>
    <ul>
      <li>Labour Force Survey, November 2026</li>
      <li>18, 2026</li>
      <li>This list is compiled for planning purposes only. The list may also be updated periodically online.</li>
      <li>Each working day at 8:30 a.m. Eastern. For more information, contact Media Relations at</li>
      <li>[email protected]</li>
      <li>Production of principal field crops, November 2026</li>
    </ul>
    <p>This list is compiled for planning purposes only.</p>
    </body></html>"""
    now = datetime(2026, 12, 4, 9, 0, tzinfo=ZoneInfo("America/New_York"))
    events = parse_statcan_schedule(html, now=now)
    titles = [event["title"] for event in events]
    assert titles == ["Labour Force Survey, November 2026", "Production of principal field crops, November 2026"]


def test_statcan_parser_reads_ordered_release_lists_but_not_page_boilerplate():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from market_radar.calendar import parse_statcan_schedule

    html = """<html><body>
    <h2>Upcoming releases</h2>
    <p>This list is compiled for planning purposes only. For more information contact Media Relations at [email protected].</p>
    <h3>December 7</h3><hr>
    <ol>
      <li><p>Retail Commodity Survey, September 2026</p><p>(Nathan Otterman, 343-224-8390)</p></li>
      <li><p>Accommodation services, 2025</p><p>(Larry Arbenser, 613-218-0504)</p></li>
      <li><p>Farm Product Price Index, September 2026</p><p>(Guiying Zhao, 613-851-5724)</p></li>
    </ol>
    <p>Produced by Statistics Canada, December 4, 2026.</p>
    </body></html>"""
    now = datetime(2026, 12, 5, 9, 0, tzinfo=ZoneInfo("America/New_York"))
    events = parse_statcan_schedule(html, now=now)
    assert [event["title"] for event in events] == [
        "Retail Commodity Survey, September 2026",
        "Accommodation services, 2025",
        "Farm Product Price Index, September 2026",
    ]
