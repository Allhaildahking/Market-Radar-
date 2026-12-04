"""Fast local cross-source matching. Original alerts publish before this enrichment runs."""
import re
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

def find_related(item, store, threshold=0.42, limit=5):
    title = item.get("title", "")
    own_source = item.get("source", "")
    own_domain = _domain(item.get("source_url") or item.get("link", ""))
    matches = []
    for candidate in store.latest_items(250):
        if candidate.get("id") == item.get("id") or candidate.get("source") == own_source:
            continue
        candidate_domain = _domain(candidate.get("source_url") or candidate.get("link", ""))
        if own_domain and candidate_domain and own_domain == candidate_domain:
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
    """Publish immediately, then attach related reporting without delaying first alert."""
    store.save_item(item)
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
    if hasattr(store, "update_item"):
        store.update_item(item)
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
            store.update_item(prior)
            await hub.publish("story_update", prior)
    return item
