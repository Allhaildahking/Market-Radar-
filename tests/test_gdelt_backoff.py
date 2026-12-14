import unittest

from market_radar.gdelt import GDELTDiscovery, GOOGLE_TIMEOUT, PUBLISHER_TIMEOUT, REQUEST_TIMEOUT, YAHOO_TIMEOUT, parse_retry_after


class GDELTBackoffTests(unittest.TestCase):
    def test_retry_after_honors_minimum_and_caps_extreme_delays(self):
        self.assertEqual(parse_retry_after("30"), 1800)
        self.assertEqual(parse_retry_after("7200"), 7200)
        self.assertEqual(parse_retry_after("999999"), 21600)

    def test_generic_network_errors_use_exponential_backoff(self):
        discovery = GDELTDiscovery(None, None, None, interval=900, queries=["gold"])
        first = discovery._schedule_generic_backoff(TimeoutError("upstream timeout"))
        self.assertEqual(first, 900)
        self.assertEqual(discovery.backoff_seconds, 120)
        self.assertEqual(discovery.consecutive_failures, 1)

        second = discovery._schedule_generic_backoff(RuntimeError("upstream unavailable"))
        self.assertEqual(second, 900)
        self.assertEqual(discovery.backoff_seconds, 240)
        self.assertEqual(discovery.consecutive_failures, 2)
        self.assertGreater(discovery.status()["next_retry_in_seconds"], 0)

    def test_gdelt_http_requests_have_bounded_timeouts(self):
        self.assertEqual(REQUEST_TIMEOUT.total, 35)
        self.assertEqual(REQUEST_TIMEOUT.connect, 8)
        self.assertEqual(REQUEST_TIMEOUT.sock_read, 25)
        self.assertEqual(GOOGLE_TIMEOUT.total, 20)
        self.assertEqual(GOOGLE_TIMEOUT.connect, 6)
        self.assertEqual(GOOGLE_TIMEOUT.sock_read, 15)
        self.assertEqual(YAHOO_TIMEOUT.total, 15)
        self.assertEqual(PUBLISHER_TIMEOUT.total, 12)

    def test_success_resets_failure_state(self):
        discovery = GDELTDiscovery(None, None, None, interval=900, queries=["gold"])
        discovery._schedule_generic_backoff(TimeoutError("timeout"))
        discovery.consecutive_failures = 0
        discovery.backoff_seconds = 60
        discovery.cooldown_until = 0
        status = discovery.status()
        self.assertEqual(status["consecutive_failures"], 0)
        self.assertEqual(status["next_retry_in_seconds"], 0)


if __name__ == "__main__":
    unittest.main()
