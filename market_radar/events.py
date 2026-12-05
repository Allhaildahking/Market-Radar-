"""Canonical event contract shared by RSS, WebSocket and push ingestion."""
from dataclasses import dataclass, field
from datetime import datetime, timezone
from hashlib import sha256
from typing import Any, Mapping
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
import re

_TRACKING_KEYS = {
    "fbclid", "gclid", "dclid", "msclkid", "mc_cid", "mc_eid",
    "igshid", "vero_id", "oly_anon_id", "oly_enc_id", "ref_src",
    "ref_url", "source", "campaign",
}


def as_utc(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, (int, float)) or str(value).strip().isdigit():
        try:
            epoch = float(value)
            if epoch > 100_000_000_000:
                epoch /= 1000.0
            return datetime.fromtimestamp(epoch, timezone.utc)
        except (TypeError, ValueError, OverflowError, OSError):
            return None
    else:
        try:
            parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def canonicalize_url(url: str) -> str:
    """Normalize equivalent article URLs and discard common tracking parameters."""
    parts = urlsplit((url or "").strip())
    if parts.scheme.lower() not in {"http", "https"} or not parts.netloc:
        return ""
    host = (parts.hostname or "").lower()
    if not host:
        return ""
    try:
        port = parts.port
    except ValueError:
        return ""
    if port and not ((parts.scheme.lower() == "http" and port == 80) or
                     (parts.scheme.lower() == "https" and port == 443)):
        host = f"{host}:{port}"
    # HTTPS is the canonical scheme for both HTTP and HTTPS publisher URLs.
    path = re.sub(r"/+", "/", parts.path or "/").rstrip("/") or "/"
    query = [
        (key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in _TRACKING_KEYS
    ]
    query.sort()
    return urlunsplit(("https", host, path, urlencode(query, doseq=True), ""))


def build_dedupe_key(title: str, url: str | None, detected_at: datetime) -> str:
    canonical_url = canonicalize_url(url or "")
    if canonical_url:
        raw = "url:" + canonical_url
    else:
        normalized = re.sub(r"[^a-z0-9\s]", " ", (title or "").lower())
        normalized = re.sub(r"\s+", " ", normalized).strip()
        day = detected_at.astimezone(timezone.utc).strftime("%Y-%m-%d")
        raw = f"title:{day}:{normalized}"
    return sha256(raw.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class MarketEvent:
    source: str
    transport: str
    title: str
    url: str | None
    published_at: datetime | None
    detected_at: datetime
    dedupe_key: str
    payload: Mapping[str, Any] = field(default_factory=dict)
    event_type: str = "news"
    impact: str = "LOW"
    assets: tuple[str, ...] = ()
    bias: str = "NEUTRAL"

    def to_item(self) -> dict[str, Any]:
        published = self.published_at.isoformat() if self.published_at else None
        detected = self.detected_at.isoformat()
        return {
            **dict(self.payload),
            "id": self.dedupe_key,
            "dedupe_key": self.dedupe_key,
            "source": self.source,
            "transport": self.transport,
            "title": self.title,
            "link": self.url or "",
            "source_url": self.url or "",
            "published": published,
            "detected": detected,
            "event_type": self.event_type,
            "impact": self.impact,
            "assets": list(self.assets),
            "bias": self.bias,
        }


def market_event(source: str, transport: str, title: str, url: str | None = None,
                 published_at: Any = None, detected_at: datetime | None = None,
                 payload: Mapping[str, Any] | None = None, event_type: str = "news",
                 impact: str | None = None, assets: Any = None, bias: str | None = None) -> MarketEvent:
    detected = as_utc(detected_at) or datetime.now(timezone.utc)
    published = as_utc(published_at)
    payload_data = dict(payload or {})
    if assets is None:
        assets = payload_data.get("assets") or ()
    if impact is None:
        impact = payload_data.get("impact") or payload_data.get("level") or "LOW"
    if bias is None:
        bias = payload_data.get("bias") or "NEUTRAL"
    return MarketEvent(
        source=source,
        transport=transport,
        title=(title or "").strip(),
        url=(url or "").strip() or None,
        published_at=published,
        detected_at=detected,
        dedupe_key=build_dedupe_key(title, url, detected),
        payload=payload_data,
        event_type=str(event_type or "news"),
        impact=str(impact or "LOW").upper(),
        assets=tuple(str(asset) for asset in (assets or ())),
        bias=str(bias or "NEUTRAL").upper(),
    )


def market_event_from_item(item: Mapping[str, Any], transport: str | None = None) -> MarketEvent:
    """Rehydrate a normalized item into the shared transport-neutral event contract."""
    detected = as_utc(item.get("detected")) or datetime.now(timezone.utc)
    published = as_utc(item.get("published"))
    title = str(item.get("title") or "").strip()
    url = str(item.get("source_url") or item.get("link") or "").strip() or None
    dedupe_key = str(item.get("dedupe_key") or build_dedupe_key(title, url, detected))
    reserved = {
        "id", "dedupe_key", "source", "transport", "title", "link",
        "source_url", "published", "detected",
    }
    payload = {key: value for key, value in item.items() if key not in reserved}
    return MarketEvent(
        source=str(item.get("source") or "unknown"),
        transport=transport or str(item.get("transport") or "rss"),
        title=title,
        url=url,
        published_at=published,
        detected_at=detected,
        dedupe_key=dedupe_key,
        payload=payload,
        event_type=str(item.get("event_type") or "news"),
        impact=str(item.get("impact") or item.get("level") or "LOW").upper(),
        assets=tuple(str(asset) for asset in (item.get("assets") or ())),
        bias=str(item.get("bias") or "NEUTRAL").upper(),
    )
