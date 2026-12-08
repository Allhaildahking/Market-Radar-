from datetime import UTC, datetime

from market_radar.calendar import _parse_month
from market_radar.bls_failover import (
    canonical_bls_identity,
    parse_new_york_fed_bls_calendar,
)


def test_new_york_fed_fallback_covers_remaining_bls_principal_indicators():
    html = """
    <table>
      <tr><td>8<a href="/prod">Productivity &amp; Costs (Revised)</a>(08:30)</td></tr>
      <tr><td>10<a href="/real">Real Earnings</a>(08:30)</td></tr>
      <tr><td>17<a href="/imports">Imports and Exports</a>(08:30)</td></tr>
      <tr><td>29<a href="/eci">Employment Cost Index</a>(08:30)</td></tr>
    </table>
    """
    events = parse_new_york_fed_bls_calendar(
        html, 2027, 1, retrieved_at=datetime(2026, 12, 5, tzinfo=UTC)
    )
    by_title = {event["title"]: event for event in events}

    assert set(by_title) == {
        "Productivity and Costs",
        "Real Earnings",
        "U.S. Import and Export Price Indexes",
        "Employment Cost Index",
    }
    assert by_title["Productivity and Costs"]["source_url"].endswith("/prod2.nr0.htm")
    assert by_title["Real Earnings"]["source_url"].endswith("/realer.nr0.htm")
    assert by_title["U.S. Import and Export Price Indexes"]["source_url"].endswith("/ximpim.nr0.htm")
    assert by_title["Employment Cost Index"]["source_url"].endswith("/eci.nr0.htm")
    assert all(event["schedule_provider"] == "Federal Reserve Bank of New York" for event in events)
    assert all(event["schedule_provider_url"].endswith("/i-jan27.html") for event in events)
    assert all(event["schedule_status"] == "tentative" for event in events)


def test_canonical_identity_matches_nyfed_labels_to_bls_ics_names():
    local = datetime(2027, 1, 8, 8, 30, tzinfo=UTC)
    assert canonical_bls_identity("Productivity & Costs (Revised)", local) == canonical_bls_identity(
        "Productivity and Costs", local
    )
    assert canonical_bls_identity("U.S. Import and Export Price Indexes", local)
    assert canonical_bls_identity("Imports and Exports", local) == canonical_bls_identity(
        "U.S. Import and Export Price Indexes", local
    )
    assert canonical_bls_identity("Real Earnings", local)
    assert canonical_bls_identity("Employment Cost Index", local)

 
def test_new_york_fed_general_calendar_does_not_duplicate_new_bls_release_labels():
    html = """
    <table><tr>
      <td>8<a href="/prod">Productivity &amp; Costs (Revised)</a>(08:30)</td>
      <td>17<a href="/imports">Imports and Exports</a>(08:30)</td>
      <td>18<a href="/empire">Empire State Manufacturing Survey</a>(08:30)</td>
    </tr></table>
    """
    events = _parse_month(html, 2026, 12)
    assert [event["title"] for event in events] == ["Empire State Manufacturing Survey"]
    assert all(event["source"] == "Federal Reserve Bank of New York" for event in events)
