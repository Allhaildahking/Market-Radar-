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


def test_bls_cpi_actuals_are_parsed_without_inventing_consensus():
    from market_radar.release_data import parse_bls_release_metrics

    metrics = parse_bls_release_metrics(
        "Consumer Price Index - October 2026",
        "The Consumer Price Index for All Urban Consumers (CPI-U) increased 0.3 percent "
        "in October on a seasonally adjusted basis. Over the last 12 months, the all items "
        "index increased 3.0 percent.",
    )
    assert metrics["indicator"] == "CPI"
    assert metrics["actual"]["month_over_month_percent"] == 0.3
    assert metrics["actual"]["year_over_year_percent"] == 3.0
    assert metrics["forecast"] is None
    assert metrics["previous"] is None


def test_bls_ppi_actuals_are_parsed_without_inventing_consensus():
    from market_radar.release_data import parse_bls_release_metrics

    metrics = parse_bls_release_metrics(
        "Producer Price Index - October 2026",
        "The Producer Price Index for final demand advanced 0.2 percent in October. "
        "Prices for final demand increased 2.7 percent over the year.",
    )
    assert metrics["indicator"] == "PPI"
    assert metrics["actual"]["month_over_month_percent"] == 0.2
    assert metrics["actual"]["year_over_year_percent"] == 2.7
    assert metrics["forecast"] is None


def test_bls_cpi_previous_month_is_parsed_when_explicit():
    from market_radar.release_data import parse_bls_release_metrics

    metrics = parse_bls_release_metrics(
        "Consumer Price Index - October 2026",
        "The CPI-U increased 0.3 percent in October after rising 0.2 percent in September. "
        "Over the last 12 months, the all items index increased 3.0 percent.",
    )
    assert metrics["previous"]["month_over_month_percent"] == 0.2
    assert metrics["previous"]["reference_month"] == "September"


def test_parse_current_bls_parenthesized_nfp_headline():
    from market_radar.release_data import parse_bls_release_metrics

    metrics = parse_bls_release_metrics(
        "Nov. payroll employment (-6,000) essentially unchanged; jobless rate (4.0%) changes little",
        "Total nonfarm payroll employment was essentially unchanged in November (-6,000), and the unemployment rate changed little at 4.0 percent.",
    )
    assert metrics["indicator"] == "NFP"
    assert metrics["nonfarm_payroll_change"] == -6000
    assert metrics["unemployment_rate_percent"] == 4.0


def test_parse_jolts_actuals_from_public_bls_summary():
    from market_radar.release_data import parse_bls_release_metrics

    metrics = parse_bls_release_metrics(
        "Job Openings and Labor Turnover Survey - October 2026",
        "Job openings were little changed at 7.7 million. Hires were little changed at 5.1 million and separations were little changed at 5.0 million.",
    )
    assert metrics["indicator"] == "JOLTS"
    assert metrics["actual"]["job_openings_millions"] == 7.7
    assert metrics["actual"]["hires_millions"] == 5.1
    assert metrics["actual"]["separations_millions"] == 5.0

def test_parse_current_nfp_when_summary_says_essentially_unchanged():
    result = parse_employment_situation(
        "The Employment Situation - November 2026",
        "Total nonfarm payroll employment was essentially unchanged in November (-6,000), "
        "and the unemployment rate changed little at 4.0 percent. "
        "In November, average hourly earnings for all employees on private nonfarm payrolls "
        "increased by 8 cents, or 0.2 percent, to $38.10. "
        "The change in total nonfarm payroll employment for September was revised down by "
        "57,000, from +60,000 to +3,000, and the change for October was revised down by "
        "21,000, from +165,000 to +144,000.",
    )
    assert result["reference_month"] == "November"
    assert result["nonfarm_payroll_change"] == -6000
    assert result["unemployment_rate_percent"] == 4.0
    assert result["average_hourly_earnings_usd"] == 38.10
    assert result["revisions"] == [
        {
            "reference_month": "September",
            "direction": "down",
            "revision": 57000,
            "previous": 60000,
            "revised": 3000,
        },
        {
            "reference_month": "October",
            "direction": "down",
            "revision": 21000,
            "previous": 165000,
            "revised": 144000,
        },
    ]

