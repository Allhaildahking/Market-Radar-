#!/usr/bin/env python3
"""Read-only sustained load test for the live Market Radar API."""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import aiohttp

ENDPOINTS = (
    "/health",
    "/api/news?limit=200",
    "/api/calendar",
    "/api/market-state",
    "/api/sources",
    "/api/latency",
)


def percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(fraction * len(ordered)) - 1))
    return round(ordered[index], 3)


def summarize(records: list[dict]) -> dict:
    durations = [float(row["duration_seconds"]) for row in records]
    status_counts = Counter(str(row.get("status")) for row in records)
    failures = [row for row in records if row.get("error") or int(row.get("status") or 0) >= 500 or int(row.get("status") or 0) == 429]
    by_endpoint = defaultdict(list)
    for row in records:
        by_endpoint[row["endpoint"]].append(row)
    endpoint_stats = {}
    for endpoint, rows in sorted(by_endpoint.items()):
        times = [float(row["duration_seconds"]) for row in rows]
        endpoint_failures = [
            row for row in rows
            if row.get("error") or int(row.get("status") or 0) >= 500 or int(row.get("status") or 0) == 429
        ]
        endpoint_stats[endpoint] = {
            "requests": len(rows),
            "failures": len(endpoint_failures),
            "error_rate_pct": round(100 * len(endpoint_failures) / len(rows), 2),
            "p50_seconds": percentile(times, 0.50),
            "p95_seconds": percentile(times, 0.95),
            "p99_seconds": percentile(times, 0.99),
            "max_seconds": round(max(times), 3) if times else None,
            "http_statuses": dict(Counter(str(row.get("status")) for row in rows)),
        }
    return {
        "requests": len(records),
        "failures": len(failures),
        "error_rate_pct": round(100 * len(failures) / len(records), 2) if records else 100.0,
        "p50_seconds": percentile(durations, 0.50),
        "p95_seconds": percentile(durations, 0.95),
        "p99_seconds": percentile(durations, 0.99),
        "max_seconds": round(max(durations), 3) if durations else None,
        "total_response_bytes": sum(int(row.get("response_bytes") or 0) for row in records),
        "http_statuses": dict(status_counts),
        "endpoints": endpoint_stats,
        "failures_sample": failures[:25],
    }


async def run_load(base_url: str, duration_seconds: int, concurrency: int, interval_seconds: float) -> dict:
    records: list[dict] = []
    start = time.monotonic()
    deadline = start + duration_seconds
    timeout = aiohttp.ClientTimeout(total=25, connect=10, sock_read=20)
    connector = aiohttp.TCPConnector(limit=max(10, concurrency * 2), ttl_dns_cache=60)
    headers = {"Accept": "application/json", "User-Agent": "MarketRadar-ReadOnly-LoadTest/1.0"}

    async with aiohttp.ClientSession(timeout=timeout, connector=connector, headers=headers) as session:
        async def worker(worker_id: int) -> None:
            request_index = worker_id
            while time.monotonic() < deadline:
                endpoint = ENDPOINTS[request_index % len(ENDPOINTS)]
                request_index += concurrency
                began = time.monotonic()
                status = None
                response_bytes = 0
                content_type = None
                error = None
                try:
                    async with session.get(base_url.rstrip("/") + endpoint) as response:
                        status = response.status
                        content_type = response.headers.get("Content-Type", "").lower()
                        body = await response.read()
                        response_bytes = len(body)
                        if status >= 400:
                            error = f"HTTP {status}"
                        elif status == 200 and "application/json" not in content_type:
                            error = "unexpected_content_type"
                        elif status == 200:
                            try:
                                json.loads(body)
                            except (TypeError, ValueError):
                                error = "invalid_json"
                except Exception as exc:  # network/timeouts are recorded, not hidden
                    error = type(exc).__name__
                elapsed = time.monotonic() - began
                records.append({
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "worker": worker_id,
                    "endpoint": endpoint,
                    "status": status,
                    "duration_seconds": round(elapsed, 4),
                    "response_bytes": response_bytes,
                    "content_type": content_type,
                    "error": error,
                })
                remaining = deadline - time.monotonic()
                if remaining > 0:
                    await asyncio.sleep(min(interval_seconds, remaining))

        await asyncio.gather(*(worker(index) for index in range(concurrency)))

    finished = time.monotonic()
    summary = summarize(records)
    return {
        "started_at": datetime.fromtimestamp(time.time() - (finished - start), timezone.utc).isoformat(),
        "duration_seconds": round(finished - start, 2),
        "configured_duration_seconds": duration_seconds,
        "concurrency": concurrency,
        "interval_seconds": interval_seconds,
        "base_url": base_url.rstrip("/"),
        "read_only": True,
        "summary": summary,
        "records": records,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=os.getenv("MARKET_RADAR_BASE_URL", "https://market-radar-api-240q.onrender.com"))
    parser.add_argument("--duration-seconds", type=int, default=int(os.getenv("DURATION_SECONDS", "300")))
    parser.add_argument("--concurrency", type=int, default=int(os.getenv("CONCURRENCY", "5")))
    parser.add_argument("--interval-seconds", type=float, default=float(os.getenv("INTERVAL_SECONDS", "5")))
    parser.add_argument("--output", default="load_test_report.json")
    args = parser.parse_args()
    if not 60 <= args.duration_seconds <= 900:
        parser.error("--duration-seconds must be between 60 and 900")
    if not 1 <= args.concurrency <= 12:
        parser.error("--concurrency must be between 1 and 12")
    if not 1 <= args.interval_seconds <= 30:
        parser.error("--interval-seconds must be between 1 and 30")

    report = asyncio.run(run_load(args.base_url, args.duration_seconds, args.concurrency, args.interval_seconds))
    Path(args.output).write_text(json.dumps(report, indent=2), encoding="utf-8")
    summary = report["summary"]
    print(json.dumps({
        "requests": summary["requests"],
        "failures": summary["failures"],
        "error_rate_pct": summary["error_rate_pct"],
        "p50_seconds": summary["p50_seconds"],
        "p95_seconds": summary["p95_seconds"],
        "p99_seconds": summary["p99_seconds"],
        "max_seconds": summary["max_seconds"],
        "endpoints": summary["endpoints"],
    }, indent=2))
    if summary["error_rate_pct"] > 2.0 or (summary["p95_seconds"] or 0) > 6.0 or (summary["p99_seconds"] or 0) > 20.0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
