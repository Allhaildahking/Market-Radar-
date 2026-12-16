import asyncio

from market_radar.calendar import attach_release_metrics_to_calendar
from market_radar.bls_indicators import attach_principal_indicators_to_calendar


class FakeHub:
    def __init__(self, events):
        self.calendar_events = {event["event_id"]: event for event in events}
        self.published = []

    async def publish(self, event_type, event):
        self.published.append((event_type, event["event_id"]))


class FakeStore:
    def __init__(self):
        self.saved = []

    def save_calendar_event(self, event):
        self.saved.append(event["event_id"])


def test_delayed_nfp_series_matches_reference_month_not_detection_date():
    event = {
        "event_id": "nfp-2026-12",
        "title": "Employment Situation",
        "source": "US Bureau of Labor Statistics",
        "starts_at": "2026-12-04T13:30:00+00:00",
        "schedule_only": True,
    }
    hub, store = FakeHub([event]), FakeStore()
    release = {
        "published": "2026-12-16T00:23:00+00:00",
        "timestamp_type": "server_detection_time",
        "release_metrics": {
            "indicator": "NFP",
            "reference_month": "November 2026",
            "status": "actuals_from_bls_public_timeseries_preliminary",
            "nonfarm_payroll_change": -6000,
            "unemployment_rate_percent": 4.0,
            "average_hourly_earnings_usd": 38.1,
        },
    }

    attached = asyncio.run(attach_release_metrics_to_calendar(hub, release, store))

    assert attached == 1
    assert event["actual"] == {
        "nonfarm_payroll_change": -6000,
        "unemployment_rate_percent": 4.0,
        "average_hourly_earnings_usd": 38.1,
    }
    assert event["schedule_only"] is False
    assert store.saved == ["nfp-2026-12"]


def test_bls_cpi_metrics_do_not_attach_to_canadian_cpi_event():
    us_event = {
        "event_id": "us-cpi",
        "title": "Consumer Price Index for November 2026",
        "source": "US Bureau of Labor Statistics",
        "starts_at": "2026-12-10T13:30:00+00:00",
        "schedule_only": True,
    }
    ca_event = {
        "event_id": "ca-cpi",
        "title": "Consumer Price Index, November 2026",
        "source": "Statistics Canada",
        "starts_at": "2026-12-14T13:30:00+00:00",
        "schedule_only": True,
    }
    hub, store = FakeHub([us_event, ca_event]), FakeStore()
    release = {
        "published": "2026-12-16T00:30:00+00:00",
        "timestamp_type": "server_detection_time",
        "release_metrics": {
            "indicator": "CPI",
            "reference_month": "November 2026",
            "status": "latest_revised_series_values",
            "actual": {"value": 337.196, "change_percent": -0.083, "unit": "index"},
            "previous": {"value": 337.476, "period": "2026-10"},
        },
    }

    attached = asyncio.run(attach_release_metrics_to_calendar(hub, release, store))

    assert attached == 1
    assert us_event["actual"]["value"] == 337.196
    assert us_event["schedule_only"] is False
    assert "actual" not in ca_event
    assert store.saved == ["us-cpi"]


def test_principal_indicator_series_attach_cpi_ppi_and_jolts_events():
    events = [
        {"id": "cpi", "event_id": "cpi", "title": "Consumer Price Index for November 2026",
         "source": "US Bureau of Labor Statistics", "starts_at": "2026-12-10T13:30:00+00:00"},
        {"id": "ppi", "event_id": "ppi", "title": "Producer Price Index for November 2026",
         "source": "US Bureau of Labor Statistics", "starts_at": "2026-12-15T13:30:00+00:00"},
        {"id": "jolts", "event_id": "jolts", "title": "Job Openings and Labor Turnover Survey",
         "source": "US Bureau of Labor Statistics", "starts_at": "2026-12-01T15:00:00+00:00"},
    ]
    hub, store = FakeHub(events), FakeStore()
    indicators = {
        "cpi": {"period": "2026-11", "value": 337.196, "previous_value": 337.476,
                "previous_period": "2026-10", "change": -0.28, "change_percent": -0.083,
                "unit": "index", "series_id": "CUSR0000SA0"},
        "ppi": {"period": "2026-11", "value": 159.731, "previous_value": 159.931,
                "previous_period": "2026-10", "change": -0.2, "change_percent": -0.125,
                "unit": "index", "series_id": "WPSFD4"},
        "jolts_openings": {"period": "2026-10", "value": 6875, "previous_value": 6653,
                           "previous_period": "2026-09", "change": 222, "change_percent": 3.337,
                           "unit": "thousand jobs", "series_id": "JTS100000000000000JOL"},
    }

    attached = asyncio.run(
        attach_principal_indicators_to_calendar(
            indicators, hub, store, "2026-12-16T00:31:00+00:00"
        )
    )

    assert attached == 3
    assert {event_id for _, event_id in hub.published} == {"cpi", "ppi", "jolts"}
    assert all(event["schedule_only"] is False for event in hub.calendar_events.values())
    assert store.saved == ["cpi", "ppi", "jolts"]


def test_persisted_principal_series_are_reattached_after_calendar_load(tmp_path):
    from market_radar.calendar import attach_existing_release_metrics
    from market_radar.storage import Store

    store = Store(tmp_path / "bls-series.sqlite3")
    indicators = {
        "cpi": {"period": "2026-11", "value": 337.196, "previous_value": 337.476,
                "previous_period": "2026-10", "change": -0.28, "change_percent": -0.083,
                "unit": "index", "series_id": "CUSR0000SA0"},
        "ppi": {"period": "2026-11", "value": 159.731, "previous_value": 159.931,
                "previous_period": "2026-10", "change": -0.2, "change_percent": -0.125,
                "unit": "index", "series_id": "WPSFD4"},
        "jolts_openings": {"period": "2026-10", "value": 6875, "previous_value": 6653,
                           "previous_period": "2026-09", "change": 222, "change_percent": 3.337,
                           "unit": "thousand jobs", "series_id": "JTS100000000000000JOL"},
    }
    store.save_item({
        "id": "bls-principal-snapshot",
        "source": "US BLS Principal Economic Indicators",
        "title": "BLS principal indicators snapshot",
        "link": "https://www.bls.gov/",
        "published": "2026-12-16T00:30:00+00:00",
        "detected": "2026-12-16T00:30:00+00:00",
        "level": "MEDIUM",
        "release_metrics": {
            "indicator": "BLS_PRINCIPAL_INDICATORS",
            "timestamp_type": "server_detection_time",
            "indicators": indicators,
        },
    })
    events = [
        {"id": "cpi", "event_id": "cpi", "title": "Consumer Price Index for November 2026",
         "source": "US Bureau of Labor Statistics", "starts_at": "2026-12-10T13:30:00+00:00"},
        {"id": "ppi", "event_id": "ppi", "title": "Producer Price Index for November 2026",
         "source": "US Bureau of Labor Statistics", "starts_at": "2026-12-15T13:30:00+00:00"},
        {"id": "jolts", "event_id": "jolts", "title": "Job Openings and Labor Turnover Survey",
         "source": "US Bureau of Labor Statistics", "starts_at": "2026-12-01T15:00:00+00:00"},
    ]
    hub = FakeHub(events)

    asyncio.run(attach_existing_release_metrics(hub, store))

    assert all(event.get("actual") for event in hub.calendar_events.values())
    assert len(store.db.execute("SELECT * FROM calendar_events").fetchall()) == 3
    store.db.close()
