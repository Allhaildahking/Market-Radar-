import asyncio

from market_radar.calendar import _publish_events


class Hub:
    def __init__(self):
        self.calendar_events = {}
        self.recent = []
        self.published = []

    async def publish(self, topic, payload):
        self.published.append((topic, payload))


def test_same_identity_calendar_event_refreshes_status_and_preserves_release_data():
    hub = Hub()
    existing = {
        "id": "stable-event-id",
        "title": "FOMC Policy Statement",
        "starts_at": "2026-12-09T19:00:00+00:00",
        "source": "Federal Open Market Committee",
        "schedule_status": "tentative",
        "release_metrics": {"indicator": "RATE", "actual": 3.75},
        "actual": 3.75,
        "also_reported_by": ["Federal Reserve"],
    }
    hub.calendar_events[existing["id"]] = existing
    incoming = {
        "id": "stable-event-id",
        "title": "FOMC Policy Statement",
        "starts_at": "2026-12-09T19:00:00+00:00",
        "source": "Federal Open Market Committee",
        "schedule_status": "exact",
        "actual": None,
    }

    asyncio.run(_publish_events(hub, [incoming]))

    updated = hub.calendar_events["stable-event-id"]
    assert updated["schedule_status"] == "exact"
    assert updated["actual"] == 3.75
    assert updated["release_metrics"]["actual"] == 3.75
    assert updated["also_reported_by"] == ["Federal Reserve"]
    assert hub.published[-1] == ("calendar", updated)
