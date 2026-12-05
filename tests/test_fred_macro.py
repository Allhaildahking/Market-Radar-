from datetime import datetime, timezone

from market_radar.fred_macro import build_nfp_snapshot


def test_fred_snapshot_calculates_payroll_change_and_unemployment():
    payems = """observation_date,PAYEMS
2026-10-01,159215
2026-11-01,159209
"""
    unrate = """observation_date,UNRATE
2026-10-01,4.1
2026-11-01,4.0
"""
    now = datetime(2026, 12, 5, 9, 30, tzinfo=timezone.utc)
    item = build_nfp_snapshot(payems, unrate, detected_at=now)

    assert item is not None
    assert item["release_metrics"]["nonfarm_payroll_change"] == -6000
    assert item["release_metrics"]["unemployment_rate_percent"] == 4.0
    assert item["release_metrics"]["reference_month"] == "November 2026"
    assert item["event_type"] == "macro_release_snapshot"
    assert item["source_fallback"] == "fred_public_csv_secondary"
    assert item["verification_status"] == "SECONDARY_FRED_SERIES_BLS_DERIVED"
    assert item["source_published_at"] is None
    assert item["published"] == now.isoformat()


def test_fred_snapshot_does_not_claim_a_release_without_two_payroll_observations():
    payems = """observation_date,PAYEMS
2026-11-01,159209
"""
    unrate = """observation_date,UNRATE
2026-11-01,4.0
"""
    assert build_nfp_snapshot(payems, unrate) is None


def test_fred_snapshot_rejects_stale_monthly_data():
    payems = """observation_date,PAYEMS
2025-10-01,158000
2025-11-01,158100
"""
    unrate = """observation_date,UNRATE
2025-10-01,4.2
2025-11-01,4.1
"""
    now = datetime(2026, 12, 5, tzinfo=timezone.utc)
    assert build_nfp_snapshot(payems, unrate, detected_at=now) is None
