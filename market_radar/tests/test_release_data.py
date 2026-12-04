from market_radar.release_data import parse_employment_situation


def test_parse_official_employment_release_headline_and_revision():
    result = parse_employment_situation(
        "Payroll employment rises by 165,000 in October; unemployment rate changes little at 4.1%",
        "The change for August was revised up by 53,000, from +133,000 to +186,000."
    )

    assert result["source"] == "U.S. Bureau of Labor Statistics"
    assert result["reference_month"] == "October"
    assert result["nonfarm_payroll_change"] == 165000
    assert result["unemployment_rate_percent"] == 4.1
    assert result["revisions"] == [{
        "reference_month": "August",
        "direction": "up",
        "revision": 53000,
        "previous": 133000,
        "revised": 186000,
    }]
    assert result["forecast"] is None


def test_parse_negative_payroll_change_without_inventing_missing_values():
    result = parse_employment_situation(
        "Payroll employment fell by 92,000 in February; unemployment rate was 4.4%"
    )

    assert result["nonfarm_payroll_change"] == -92000
    assert result["unemployment_rate_percent"] == 4.4
    assert result["average_hourly_earnings_usd"] is None
    assert result["forecast"] is None


def test_unrecognized_headline_does_not_create_release_metrics():
    assert parse_employment_situation("BLS publishes a labor market report") is None
