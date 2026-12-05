import unittest
from datetime import datetime, timezone

from market_radar.calendar import attach_release_metrics_to_calendar


class MutatingCalendarHub:
    def __init__(self, events):
        self.calendar_events = events
        self.published = []

    async def publish(self, event_type, event):
        self.published.append((event_type, event.get("title")))
        # Simulate the calendar refresh task adding an event while the release
        # attachment coroutine is awaiting its SSE publish.
        self.calendar_events[f"concurrent-{len(self.published)}"] = {
            "title": "Concurrent calendar update",
            "starts_at": datetime.now(timezone.utc).isoformat(),
        }


class CalendarConcurrencyTests(unittest.IsolatedAsyncioTestCase):
    async def test_release_attachment_uses_snapshot_during_concurrent_calendar_updates(self):
        now = datetime.now(timezone.utc)
        hub = MutatingCalendarHub({
            "nfp": {"title": "Employment Situation", "starts_at": now.isoformat()},
            "cpi": {"title": "Consumer Price Index", "starts_at": now.isoformat()},
        })
        release = {
            "published": now.isoformat(),
            "source": "FRED via UnlimitedPipe mirror",
            "release_metrics": {
                "indicator": "NFP",
                "status": "actuals_from_secondary_fred_mirror",
                "nonfarm_payroll_change": -6000,
            },
        }

        attached = await attach_release_metrics_to_calendar(hub, release)

        self.assertEqual(attached, 1)
        self.assertEqual(hub.calendar_events["nfp"]["release_metrics"]["nonfarm_payroll_change"], -6000)
        self.assertEqual(hub.calendar_events["nfp"]["release_status"], "actuals_from_secondary_fred_mirror")
        self.assertEqual(hub.published, [("calendar", "Employment Situation")])


if __name__ == "__main__":
    unittest.main()
