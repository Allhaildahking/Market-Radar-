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
