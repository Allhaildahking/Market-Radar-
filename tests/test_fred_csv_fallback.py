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
    from market_radar.fred_csv_fallback import publish_employment_update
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

    result = asyncio.run(publish_employment_update(item, hub, store))

    assert result == {"attached_events": 0, "standalone_published": True}
    saved = store.latest_items(10)
    assert len(saved) == 1
    assert saved[0]["event_type"] == "macro_release_update"
    assert saved[0]["timestamp_type"] == "server_detection_time"
    assert "not a preserved first-release BLS vintage" in saved[0]["summary"]
    assert any(packet["event"] == "news" for packet in hub.recent)
    store.close()


def test_latest_bls_reference_month_requires_all_current_series_and_previous_payroll():
    from market_radar.fred_csv_fallback import latest_bls_reference_month
    from market_radar.bls_release import SERIES

    series = {
        SERIES["payrolls"]: {
            ("2026", "M09"): {"value": 159000.0},
            ("2026", "M10"): {"value": 159100.0},
            ("2026", "M11"): {"value": 159200.0},
        },
        SERIES["unemployment"]: {
            ("2026", "M10"): {"value": 4.1},
            ("2026", "M11"): {"value": 4.0},
        },
        SERIES["earnings"]: {
            ("2026", "M10"): {"value": 36.0},
            ("2026", "M11"): {"value": 36.1},
        },
    }

    assert latest_bls_reference_month(series) == "November 2026"


def test_bls_public_api_update_is_labeled_as_latest_series_not_first_release(tmp_path):
    import asyncio
    from market_radar.fred_csv_fallback import publish_employment_update
    from market_radar.storage import Store
    from market_radar.stream import EventHub

    store = Store(str(tmp_path / "bls-fallback.sqlite3"))
    hub = EventHub(store=store)
    item = {
        "id": "bls-employment-2026-11",
        "title": "The Employment Situation - November 2026",
        "source": "U.S. Bureau of Labor Statistics (Public Data API v1 · latest)",
        "source_url": "https://www.bls.gov/developers/",
        "link": "https://www.bls.gov/news.release/empsit.nr0.htm",
        "published": "2026-12-13T21:00:00+00:00",
        "timestamp_type": "server_detection_time",
        "release_metrics": {
            "indicator": "NFP",
            "status": "actuals_from_bls_public_api_latest",
            "reference_month": "November 2026",
            "nonfarm_payroll_change": 125000,
            "unemployment_rate_percent": 4.0,
            "average_hourly_earnings_usd": 36.10,
        },
    }

    result = asyncio.run(publish_employment_update(item, hub, store))

    assert result == {"attached_events": 0, "standalone_published": True}
    saved = store.latest_items(10)[0]
    assert "BLS Public Data API v1" in saved["summary"]
    assert "not a preserved first-release vintage" in saved["summary"]
    store.close()
