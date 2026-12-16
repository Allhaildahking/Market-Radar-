from scripts.load_test import percentile, summarize


def test_load_test_percentiles_use_nearest_rank():
    assert percentile([4.0, 1.0, 3.0, 2.0], 0.50) == 2.0
    assert percentile([4.0, 1.0, 3.0, 2.0], 0.95) == 4.0
    assert percentile([], 0.95) is None


def test_load_test_summary_reports_endpoint_failures_and_latency():
    records = [
        {"endpoint": "/health", "status": 200, "duration_seconds": 0.1, "response_bytes": 100},
        {"endpoint": "/health", "status": 503, "duration_seconds": 1.2, "response_bytes": 40, "error": "HTTP 503"},
        {"endpoint": "/api/news?limit=200", "status": 200, "duration_seconds": 0.4, "response_bytes": 1000},
    ]

    result = summarize(records)

    assert result["requests"] == 3
    assert result["failures"] == 1
    assert result["http_statuses"] == {"200": 2, "503": 1}
    assert result["endpoints"]["/health"]["failures"] == 1
    assert result["endpoints"]["/api/news?limit=200"]["p95_seconds"] == 0.4
