"""Fast local cross-source matching with publication-time safeguards."""
import re
from .storage import write_store
from .latency import metrics
from .classifier import classify
from .story_analysis import analyze_story
from datetime import datetime, timezone
from urllib.parse import urlparse


def _tokens(text):
    return {word for word in re.findall(r"[a-z0-9]{3,}", (text or "").lower())}


def _domain(url):
    try:
        host = urlparse(url).netloc.lower().split(":")[0]
        return host.removeprefix("www.")
    except Exception:
        return ""


def _similarity(left, right):
    a, b = _tokens(left), _tokens(right)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _timestamp(item):
    """Return publisher-supplied chronology only; ingestion time is not publication time."""
    for field in ("source_timestamp", "source_published_at", "published"):
        value = item.get(field)
        if not value:
            continue
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc)
        except (TypeError, ValueError):
            continue
    return None


def find_related(item, store, threshold=0.42, limit=5, max_age_hours=72):
    title = item.get("title", "")
    own_source = item.get("source", "")
    own_domain = _domain(item.get("source_url") or item.get("link", ""))
    own_time = _timestamp(item)
    matches = []
    for candidate in store.latest_items(250):
        if candidate.get("id") == item.get("id") or candidate.get("source") == own_source:
            continue
        candidate_domain = _domain(candidate.get("source_url") or candidate.get("link", ""))
        if own_domain and candidate_domain and own_domain == candidate_domain:
            continue
        candidate_time = _timestamp(candidate)
        # Without timestamps, don't assert that two headlines cover the same event.
        if own_time is None or candidate_time is None:
            continue
        if abs((own_time - candidate_time).total_seconds()) > max_age_hours * 3600:
            continue
        score = _similarity(title, candidate.get("title", ""))
        if score >= threshold:
            matches.append((score, candidate))
    matches.sort(key=lambda row: row[0], reverse=True)
    return [{
        "id": candidate.get("id"),
        "source": candidate.get("source"),
        "title": candidate.get("title"),
        "url": candidate.get("source_url") or candidate.get("link"),
        "similarity": round(score, 3),
    } for score, candidate in matches[:limit]]


async def publish_source_event(item, store, hub):
    """Persist and publish a classified event before asynchronous story enrichment."""
    timing = metrics.record_source(item.get("source"), item.get("source_published_at", item.get("published")), item.get("detected"))
    item["timestamp_valid"] = timing["timestamp_valid"]
    item["source_lag_ms"] = round(timing["source_lag_ms"], 3) if timing["source_lag_ms"] is not None else None
    classification = classify(item.get("title", ""), item.get("summary", ""))
    item.update(analyze_story(item))
    item.setdefault("impact", item.get("level") or classification.impact)
    item.setdefault("bias", classification.bias)
    item.setdefault("assets", classification.assets)
    item.setdefault("event_type", "news")
    inserted = await write_store(store, "save_item", item)
    if inserted is False:
        return None
    await hub.publish("news", item)
    if item.get("release_metrics"):
        from .calendar import attach_release_metrics_to_calendar
        await attach_release_metrics_to_calendar(hub, item)
    related = find_related(item, store)
    if not related:
        return item
    item["related_coverage"] = related
    item["coverage_count"] = len(related)
    item["coverage_status"] = "ADDITIONAL_REPORTING_FOUND"
    item.update(analyze_story(item))
    if hasattr(store, "update_item"):
        await write_store(store, "update_item", item)
    await hub.publish("story_update", item)
    for reference in related:
        prior = next((row for row in store.latest_items(250) if row.get("id") == reference["id"]), None)
        if not prior:
            continue
        coverage = prior.setdefault("related_coverage", [])
        if not any(entry.get("id") == item.get("id") for entry in coverage):
            coverage.append({
                "id": item.get("id"), "source": item.get("source"),
                "title": item.get("title"), "url": item.get("source_url") or item.get("link"),
            })
            prior["coverage_count"] = len(coverage)
            prior["coverage_status"] = "ADDITIONAL_REPORTING_FOUND"
            prior.update(analyze_story(prior))
            await write_store(store, "update_item", prior)
            await hub.publish("story_update", prior)
    return item
