from datetime import datetime, timezone

from market_radar.fred_csv_fallback import parse_fred_employment_csv


def test_fred_csv_pairs_latest_payems_and_unrate_and_calculates_monthly_change():
    csv = """observation_date,PAYEMS,UNRATE
2026-10-01,159000.0,4.1
2026-11-01,159125.0,4.0
"""
    result = parse_fred_employment_csv(csv, now=datetime(2026, 12, 13, tzinfo=timezone.utc))
    assert result["data_period"] == "2026-11"
    assert result["nonfarm_payroll_change"] == 125000
    assert result["unemployment_rate_percent"] == 4.0
    assert result["average_hourly_earnings_usd"] is None


def test_fred_csv_rejects_missing_adjacent_payroll_month():
    csv = """observation_date,PAYEMS,UNRATE
2026-09-01,158900.0,4.2
2026-11-01,159125.0,4.0
"""
    assert parse_fred_employment_csv(csv, now=datetime(2026, 12, 13, tzinfo=timezone.utc)) is None


def test_fred_employment_values_publish_when_no_matching_calendar_event_exists(tmp_path):
    import asyncio
    from market_radar.fred_csv_fallback import publish_fred_employment_update
    from market_radar.storage import Store
    from market_radar.stream import EventHub

    store = Store(str(tmp_path / "fred-fallback.sqlite3"))
    hub = EventHub(store=store)
    item = {
        "id": "fred-employment-2026-11",
        "title": "U.S. employment indicators - November 2026",
        "source": "Federal Reserve Economic Data (FRED)",
        "source_url": "https://fred.stlouisfed.org/graph/?g=PAYEMS,UNRATE",
        "link": "https://fred.stlouisfed.org/graph/?g=PAYEMS,UNRATE",
        "published": "2026-12-13T21:00:00+00:00",
        "timestamp_type": "server_detection_time",
        "release_metrics": {
            "indicator": "NFP",
            "status": "actuals_from_fred_latest_series",
            "reference_month": "November 2026",
            "nonfarm_payroll_change": 125000,
            "unemployment_rate_percent": 4.0,
        },
    }

    result = asyncio.run(publish_fred_employment_update(item, hub, store))

    assert result == {"attached_events": 0, "standalone_published": True}
    saved = store.latest_items(10)
    assert len(saved) == 1
    assert saved[0]["event_type"] == "macro_release_update"
    assert saved[0]["timestamp_type"] == "server_detection_time"
    assert "not a preserved first-release BLS vintage" in saved[0]["summary"]
    assert any(packet["event"] == "news" for packet in hub.recent)
    store.close()
