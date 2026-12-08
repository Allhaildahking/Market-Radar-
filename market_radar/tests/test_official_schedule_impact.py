from market_radar.calendar import _impact


def test_official_macro_releases_keep_high_impact_classification():
    assert _impact("Advance Monthly Sales for Retail and Food Services") == "HIGH"
    assert _impact("Gross Domestic Product (GDP)") == "HIGH"
    assert _impact("Personal Income and Outlays (PCE)") == "HIGH"
    assert _impact("FOMC Policy Statement") == "HIGH"
