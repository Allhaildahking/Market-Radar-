from market_radar.release_reconciliation import compare_release_metrics


def test_same_period_numeric_disagreement_is_flagged_with_both_sources():
    existing = {
        "indicator": "NFP", "reference_month": "November 2026",
        "nonfarm_payroll_change": 100000, "unemployment_rate_percent": 4.0,
        "source": "BLS original release",
    }
    incoming = {
        "indicator": "NFP", "data_period": "2026-11",
        "nonfarm_payroll_change": 95000, "unemployment_rate_percent": 4.2,
        "source": "BLS revised time series",
    }
    conflicts = compare_release_metrics(existing, incoming)
    assert {row["field"] for row in conflicts} == {"nonfarm_payroll_change", "unemployment_rate_percent"}
    assert all(row["existing_source"] == "BLS original release" for row in conflicts)
    assert all(row["incoming_source"] == "BLS revised time series" for row in conflicts)

def test_different_periods_and_small_rounding_differences_are_not_conflicts():
    existing = {"indicator": "CPI", "reference_month": "November 2026", "actual": {"month_over_month_percent": 0.3}}
    same = {"indicator": "CPI", "data_period": "2026-11", "actual": {"month_over_month_percent": 0.305}}
    other_period = {"indicator": "CPI", "data_period": "2026-10", "actual": {"month_over_month_percent": 0.9}}
    assert compare_release_metrics(existing, same) == []
    assert compare_release_metrics(existing, other_period) == []


def test_calendar_keeps_official_actual_and_surfaces_secondary_conflict():
    import asyncio
    from market_radar.calendar import attach_release_metrics_to_calendar

    class Hub:
        def __init__(self):
            self.calendar_events = {"event-1": {
                "id": "event-1", "title": "The Employment Situation", "starts_at": "2026-12-15T13:30:00+00:00",
                "release_metrics": {
                    "indicator": "NFP", "reference_month": "November 2026",
                    "nonfarm_payroll_change": 100000, "source": "BLS original release",
                    "status": "actuals_from_official_release",
                },
            }}
            self.published = []
        async def publish(self, event, data):
            self.published.append((event, data))

    class Store:
        def __init__(self): self.saved = []
        def save_calendar_event(self, event): self.saved.append(dict(event))

    hub, store = Hub(), Store()
    incoming = {
        "published": "2026-12-15T13:31:00+00:00",
        "release_metrics": {
            "indicator": "NFP", "reference_month": "November 2026",
            "nonfarm_payroll_change": 95000, "source": "BLS revised time series",
            "status": "latest_revised_series_values",
        },
    }
    attached = asyncio.run(attach_release_metrics_to_calendar(hub, incoming, store))
    event = hub.calendar_events["event-1"]
    assert attached == 1
    assert event["release_metrics"]["nonfarm_payroll_change"] == 100000
    assert event["data_conflicts"][0]["incoming_value"] == 95000
    assert event["release_data_sources"] == ["BLS original release", "BLS revised time series"]
    assert store.saved and hub.published


def test_two_official_sources_with_conflicting_actuals_do_not_overwrite_each_other():
    import asyncio
    from market_radar.calendar import attach_release_metrics_to_calendar

    class Hub:
        def __init__(self):
            self.calendar_events = {"event-2": {
                "id": "event-2", "title": "The Employment Situation", "starts_at": "2026-12-15T13:30:00+00:00",
                "release_metrics": {"indicator": "NFP", "reference_month": "November 2026",
                    "nonfarm_payroll_change": 100000, "source": "BLS official release A",
                    "status": "actuals_from_official_release"},
            }}
        async def publish(self, _event, _data): pass

    hub = Hub()
    incoming = {"published": "2026-12-15T13:31:00+00:00", "release_metrics": {
        "indicator": "NFP", "reference_month": "November 2026",
        "nonfarm_payroll_change": 95000, "source": "BLS official release B",
        "status": "actuals_from_official_release",
    }}
    asyncio.run(attach_release_metrics_to_calendar(hub, incoming))
    event = hub.calendar_events["event-2"]
    assert event["release_metrics"]["nonfarm_payroll_change"] == 100000
    assert event["data_conflicts"][0]["incoming_value"] == 95000
