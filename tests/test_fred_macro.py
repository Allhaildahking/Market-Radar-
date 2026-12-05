from datetime import datetime, timezone

from market_radar.fred_macro import build_nfp_snapshot_from_feed


def _feed(payroll_title, unemployment_title, built="Sat, 05 Dec 2026 00:01:14 +0000"):
    return f"""<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0"><channel>
<title>US economic indicators (FRED)</title>
<lastBuildDate>{built}</lastBuildDate>
<item><title>{payroll_title}</title><link>https://fred.stlouisfed.org/series/PAYEMS</link></item>
<item><title>{unemployment_title}</title><link>https://fred.stlouisfed.org/series/UNRATE</link></item>
</channel></rss>"""


def test_fred_mirror_pairs_payrolls_and_unemployment_without_inventing_release_time():
    xml = _feed(
        "US jobs report: payrolls change: -6,000 jobs (2026-11)",
        "US unemployment rate: 4.0% (2026-11)",
    )
    now = datetime(2026, 12, 5, 9, 30, tzinfo=timezone.utc)
    item = build_nfp_snapshot_from_feed(xml, detected_at=now)

    assert item is not None
    assert item["release_metrics"]["nonfarm_payroll_change"] == -6000
    assert item["release_metrics"]["unemployment_rate_percent"] == 4.0
    assert item["release_metrics"]["reference_month"] == "November 2026"
    assert item["event_type"] == "macro_release_snapshot"
    assert item["source_fallback"] == "unlimitedpipe_fred_rss_mirror"
    assert item["verification_status"] == "SECONDARY_FRED_SERIES_BLS_DERIVED_VIA_PUBLIC_MIRROR"
    assert item["source_published_at"] is None
    assert item["timestamp_type"] == "detection_only"
    assert item["published"] is None
    assert item["detected"] == now.isoformat()


def test_fred_mirror_requires_a_paired_month():
    xml = _feed(
        "US jobs report: payrolls change: -6,000 jobs (2026-11)",
        "US unemployment rate: 4.1% (2026-10)",
    )
    assert build_nfp_snapshot_from_feed(xml) is None


def test_fred_mirror_rejects_stale_data_period():
    xml = _feed(
        "US jobs report: payrolls change: +100,000 jobs (2025-11)",
        "US unemployment rate: 4.1% (2025-11)",
    )
    now = datetime(2026, 12, 5, tzinfo=timezone.utc)
    assert build_nfp_snapshot_from_feed(xml, detected_at=now) is None


def test_fred_mirror_rejects_stale_feed_build():
    xml = _feed(
        "US jobs report: payrolls change: -6,000 jobs (2026-11)",
        "US unemployment rate: 4.0% (2026-11)",
        built="Mon, 01 Dec 2026 00:01:14 +0000",
    )
    now = datetime(2026, 12, 5, 9, 30, tzinfo=timezone.utc)
    assert build_nfp_snapshot_from_feed(xml, detected_at=now) is None
