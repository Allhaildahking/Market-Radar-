from market_radar.bls_release import (
    build_employment_metrics,
    extract_series_observations,
    reference_month_from_title,
)


def _payload(series_id, rows):
    return {
        "status": "REQUEST_SUCCEEDED",
        "Results": {"series": [{"seriesID": series_id, "data": rows}]},
    }


def test_reference_month_is_read_from_employment_situation_title():
    assert reference_month_from_title("Employment Situation for November 2026") == "November 2026"
    assert reference_month_from_title("Employment Situation") is None


def test_extract_series_observations_reads_bls_v1_rows_and_preliminary_footnote():
    payload = _payload("CES0000000001", [
        {"year": "2026", "period": "M11", "value": "159209", "footnotes": [{"code": "P", "text": "preliminary"}]},
        {"year": "2026", "period": "M10", "value": "159215", "footnotes": [{"code": "P", "text": "preliminary"}]},
    ])
    observations = extract_series_observations(payload, "CES0000000001")
    assert observations[("2026", "M11")] == {"value": 159209.0, "preliminary": True}
    assert observations[("2026", "M10")] == {"value": 159215.0, "preliminary": True}


def test_build_employment_metrics_calculates_nfp_and_preserves_preliminary_status():
    metrics = build_employment_metrics(
        "November 2026",
        {
            ("2026", "M11"): {"value": 159209.0, "preliminary": True},
            ("2026", "M10"): {"value": 159215.0, "preliminary": True},
        },
        {("2026", "M11"): {"value": 4.0, "preliminary": False}},
        {("2026", "M11"): {"value": 38.10, "preliminary": True}},
    )
    assert metrics is not None
    assert metrics["nonfarm_payroll_change"] == -6000
    assert metrics["unemployment_rate_percent"] == 4.0
    assert metrics["average_hourly_earnings_usd"] == 38.10
    assert metrics["data_vintage"] == "preliminary"
    assert metrics["status"] == "actuals_from_bls_public_api_preliminary"


def test_build_employment_metrics_requires_both_payroll_months():
    metrics = build_employment_metrics(
        "November 2026",
        {("2026", "M11"): {"value": 159209.0, "preliminary": True}},
        {("2026", "M11"): {"value": 4.0, "preliminary": False}},
        {("2026", "M11"): {"value": 38.10, "preliminary": True}},
    )
    assert metrics is None
