from market_radar.latency import LatencyMetrics


def test_latency_metrics_report_percentiles_and_scope():
    metrics = LatencyMetrics()
    metrics.record("ingest_to_publish", 4.25)
    metrics.record("ingest_to_publish", 8.5)
    result = metrics.snapshot()
    assert result["target_ms"] == 1000
    assert result["scope"] == "server-side measurements; excludes upstream publication and browser acknowledgement"
    assert result["stages"]["ingest_to_publish"]["samples"] == 2
