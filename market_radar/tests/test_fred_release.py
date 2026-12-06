from market_radar.fred_release import (
    _reference_month_from_title,
    build_employment_metrics,
    parse_fred_csv,
)


def test_parse_fred_csv_reads_series_observations():
    values = parse_fred_csv(
        "\ufeffobservation_date,PAYEMS\n2026-10-01,159215\n2026-11-01,159209\n",
        "PAYEMS",
    )
    assert values == {"2026-10-01": 159215.0, "2026-11-01": 159209.0}


def test_parse_fred_csv_skips_missing_and_nonfinite_values():
    values = parse_fred_csv(
        "observation_date,UNRATE\n2026-11-01,4.0\n2026-12-01,.\n2027-01-01,NaN\n",
        "UNRATE",
    )
    assert values == {"2026-11-01": 4.0}


def test_employment_metrics_calculate_monthly_payroll_change_and_label_vintage():
    metrics = build_employment_metrics(
        "November 2026",
        {"2026-10-01": 159215.0, "2026-11-01": 159209.0},
        {"2026-11-01": 4.0},
        {"2026-11-01": 38.10},
    )
    assert metrics is not None
    assert metrics["nonfarm_payroll_change"] == -6000
    assert metrics["unemployment_rate_percent"] == 4.0
    assert metrics["average_hourly_earnings_usd"] == 38.10
    assert metrics["data_vintage"] == "latest_revised"
    assert metrics["status"] == "actuals_from_fred_series_latest_vintage"


def test_employment_metrics_require_all_reference_month_observations():
    metrics = build_employment_metrics(
        "November 2026",
        {"2026-10-01": 159215.0},
        {"2026-11-01": 4.0},
        {"2026-11-01": 38.10},
    )
    assert metrics is None


def test_reference_month_is_read_from_employment_situation_title():
    assert _reference_month_from_title("Employment Situation for November 2026") == "November 2026"
    assert _reference_month_from_title("Employment Situation") is None
