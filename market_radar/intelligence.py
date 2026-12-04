"""Source-first event enrichment. Never blocks first publication on corroboration."""
import hashlib
import re
from datetime import datetime, timezone

def event_key(title, source_url=""):
    text = re.sub(r"[^a-z0-9 ]", " ", (title or "").lower())
    words = [w for w in text.split() if len(w) > 2]
    canonical = " ".join(words[:18]) or source_url
    return hashlib.sha256(canonical.encode()).hexdigest()[:24]

def source_event(item, source_type="publisher"):
    now = datetime.now(timezone.utc).isoformat()
    url = item.get("link") or item.get("url") or ""
    title = item.get("title") or item.get("text") or "Untitled source update"
    return {
        **item,
        "event_key": item.get("event_key") or event_key(title, url),
        "source_type": source_type,
        "publication_status": "SOURCE_PUBLISHED",
        "verification_status": "ATTRIBUTED_NOT_INDEPENDENTLY_VERIFIED",
        "first_seen_at": item.get("detected") or now,
        "source_url": url,
        "source_author": item.get("author") or item.get("source") or "Unknown source",
        "is_original_source": bool(item.get("is_original_source", source_type in {
            "official_announcement", "official_economic_release",
            "official_social", "configured_official_x_account",
            "central_bank", "economic_data", "regulator",
        })),
    }
