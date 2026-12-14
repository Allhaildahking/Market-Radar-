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


def test_calendar_events_are_persisted_without_relying_on_stream_history():
    class Store:
        def __init__(self):
            self.saved = {}
        def save_calendar_event(self, event):
            self.saved[event["id"]] = dict(event)
        def delete_calendar_event(self, event_id):
            self.saved.pop(event_id, None)

    hub = Hub()
    store = Store()
    event = {
        "id": "persisted-event",
        "title": "US CPI",
        "starts_at": "2027-01-13T13:30:00+00:00",
        "source": "BLS",
    }
    asyncio.run(_publish_events(hub, [event], store))
    assert store.saved["persisted-event"] == event
    assert hub.recent == []



def test_calendar_fetch_timestamp_only_change_does_not_rewrite_or_publish():
    class Store:
        def __init__(self): self.saved=[]
        def save_calendar_event(self,event): self.saved.append(dict(event))
    hub=Hub()
    store=Store()
    existing={"id":"stable","title":"US CPI","starts_at":"2027-01-13T13:30:00+00:00",
              "source":"BLS","fetched_at":"old"}
    hub.calendar_events["stable"]=existing
    incoming={**existing,"fetched_at":"new"}
    asyncio.run(_publish_events(hub,[incoming],store))
    assert hub.calendar_events["stable"] is existing
    assert store.saved==[]
    assert hub.published==[]
