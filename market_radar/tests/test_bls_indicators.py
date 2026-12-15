from datetime import datetime, timezone

from market_radar.bls_indicators import (
    SERIES,
    build_indicators_snapshot,
    latest_pair,
    make_snapshot_item,
)


def test_latest_pair_selects_latest_and_previous_months():
    result = latest_pair({
        ("2026", "M09"): {"value": 336.298, "preliminary": False},
        ("2026", "M10"): {"value": 337.476, "preliminary": False},
        ("2026", "M11"): {"value": 337.196, "preliminary": False},
    })
    assert result["period"] == "2026-11"
    assert result["value"] == 337.196
    assert result["previous_period"] == "2026-10"
    assert result["previous_value"] == 337.476


def test_build_snapshot_requires_all_three_official_bls_series():
    series = {
        SERIES["cpi"]["id"]: {
            ("2026", "M10"): {"value": 337.476, "preliminary": False},
            ("2026", "M11"): {"value": 337.196, "preliminary": False},
        },
        SERIES["ppi"]["id"]: {
            ("2026", "M09"): {"value": 159.699, "preliminary": False},
            ("2026", "M10"): {"value": 160.254, "preliminary": False},
        },
        SERIES["jolts_openings"]["id"]: {
            ("2026", "M09"): {"value": 6653, "preliminary": False},
            ("2026", "M10"): {"value": 6875, "preliminary": False},
        },
    }
    snapshot = build_indicators_snapshot(series)
    assert snapshot["cpi"]["period"] == "2026-11"
    assert snapshot["ppi"]["period"] == "2026-10"
    assert snapshot["jolts_openings"]["value"] == 6875
    assert snapshot["cpi"]["change"] < 0
    assert snapshot["ppi"]["change"] > 0


def test_snapshot_item_is_explicit_about_detection_time_and_revisions():
    indicators = {
        "cpi": {"period": "2026-11", "value": 337.196, "change_percent": -0.083, "label": "CPI", "unit": "index", "series_id": "CUSR0000SA0"},
        "ppi": {"period": "2026-10", "value": 160.254, "change_percent": 0.347, "label": "PPI", "unit": "index", "series_id": "WPSFD4"},
        "jolts_openings": {"period": "2026-10", "value": 6875, "change_percent": 3.336, "label": "JOLTS", "unit": "thousand jobs", "series_id": "JTS100000000000000JOL"},
    }
    item = make_snapshot_item(indicators, "2026-12-14T08:00:00+00:00")
    assert item["timestamp_type"] == "server_detection_time"
    assert item["event_type"] == "macro_release_update"
    assert item["dedupe_key"] == item["id"]
    assert item["bootstrap_snapshot"] is True
    assert item["release_metrics"]["status"] == "latest_revised_series_values"
    assert "not first-release vintages" in item["summary"]
    assert item["published"] == "2026-12-14T08:00:00+00:00"


def test_principal_indicator_snapshots_use_value_based_dedupe_keys(tmp_path):
    from market_radar.storage import Store

    indicators = {
        "cpi": {"period": "2026-11", "value": 337.196, "change_percent": -0.083, "label": "CPI", "unit": "index", "series_id": "CUSR0000SA0"},
        "ppi": {"period": "2026-10", "value": 160.254, "change_percent": 0.347, "label": "PPI", "unit": "index", "series_id": "WPSFD4"},
        "jolts_openings": {"period": "2026-10", "value": 6875, "change_percent": 3.336, "label": "JOLTS", "unit": "thousand jobs", "series_id": "JTS100000000000000JOL"},
    }
    store = Store(str(tmp_path / "bls-principal-dedupe.sqlite3"))
    try:
        first = make_snapshot_item(indicators, "2026-12-15T10:00:00+00:00")
        same = make_snapshot_item(indicators, "2026-12-15T11:00:00+00:00")
        revised = {**indicators, "cpi": {**indicators["cpi"], "value": 338.0}}
        changed = make_snapshot_item(revised, "2026-12-15T12:00:00+00:00")
        assert store.save_item(first) is True
        assert store.save_item(same) is False
        assert store.has_seen(first["id"]) is True
        assert store.save_item(changed) is True
        assert store.has_seen(changed["id"]) is True
    finally:
        store.close()
