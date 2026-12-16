import asyncio
from datetime import datetime, timezone

from aiohttp import web
from aiohttp.test_utils import make_mocked_request

from market_radar.api import (
    _add_security_headers,
    clean_ingest_text,
    cors_middleware,
    normalize_ingest_timestamp,
    valid_public_http_url,
)


def test_public_http_url_accepts_public_web_links():
    assert valid_public_http_url("https://example.com/news?id=4")
    assert valid_public_http_url("http://example.com:80/story")
    assert valid_public_http_url("https://example.com:443/story")


def test_public_http_url_rejects_private_hosts_credentials_and_unsafe_ports():
    rejected = [
        "http://localhost/admin",
        "http://example.local/path",
        "http://127.0.0.1/admin",
        "http://10.0.0.8/private",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "https://user:password@example.com/",
        "https://example.com:8443/",
        "file:///etc/passwd",
        "javascript:alert(1)",
    ]
    assert all(not valid_public_http_url(value) for value in rejected)


def test_ingest_timestamp_requires_timezone_and_reasonable_age():
    now = datetime(2026, 12, 16, 0, 0, tzinfo=timezone.utc)
    assert normalize_ingest_timestamp("2026-12-15T12:00:00Z", now=now) == "2026-12-15T12:00:00+00:00"
    assert normalize_ingest_timestamp("2026-12-15T12:00:00", now=now) is None
    assert normalize_ingest_timestamp("not-a-date", now=now) is None
    assert normalize_ingest_timestamp("2026-12-16T01:00:00Z", now=now) is None
    assert normalize_ingest_timestamp("2025-12-15T00:00:00Z", now=now) is None


def test_ingest_text_strips_control_characters_and_bounds_length():
    assert clean_ingest_text("  market\x00 news\x01  ", 20) == "market news"
    assert clean_ingest_text("first\nsecond", 20, multiline=True) == "first\nsecond"
    assert clean_ingest_text("a" * 40, 8) == "a" * 8
    assert clean_ingest_text({"unexpected": "object"}, 20) == ""


def test_api_security_headers_are_set_for_https_responses():
    response = web.Response()
    request = make_mocked_request(
        "GET", "/health", headers={"X-Forwarded-Proto": "https"}
    )
    _add_security_headers(response, request)

    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert response.headers["Strict-Transport-Security"].startswith("max-age=31536000")


def test_cors_middleware_keeps_security_headers_on_denials(monkeypatch):
    monkeypatch.setenv("MARKET_RADAR_READ_TOKEN", "read-secret")
    request = make_mocked_request(
        "GET",
        "/api/news",
        headers={
            "Origin": "https://market-radar-web.onrender.com",
            "X-Forwarded-Proto": "https",
        },
    )

    async def handler(_request):
        return web.json_response({"ok": True})

    response = asyncio.run(cors_middleware(request, handler))

    assert response.status == 401
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Strict-Transport-Security"].startswith("max-age=31536000")
