"""Fast local cross-source matching with publication-time safeguards."""
import re
import os
from .storage import write_store
from .latency import metrics
from .classifier import classify, apply_event_evolution_score, LEVELS
from .story_analysis import analyze_story
from .telegram import telegram_alert_eligibility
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
        candidate_title = candidate.get("title", "")
        score = _similarity(title, candidate_title)
        # Correction headlines often use different wording. Allow only a
        # narrow match when the distinctive aircraft and country anchors agree.
        combined = f"{title} {candidate_title}".lower()
        correction_context = bool(re.search(r"\b(withdraws?|retracts?|corrects?|correction|walks back|friendly fire|disputes?|denies?)\b", combined))
        aircraft_anchor = bool(re.search(r"\bf[- ]?16\b", title, re.I) and re.search(r"\bf[- ]?16\b", candidate_title, re.I))
        iran_anchor = bool(re.search(r"\biran\w*\b", title, re.I) and re.search(r"\biran\w*\b", candidate_title, re.I))
        hormuz_anchor = bool(re.search(r"\bhormuz\b", title, re.I) and re.search(r"\bhormuz\b", candidate_title, re.I))
        correction_match = correction_context and aircraft_anchor and (iran_anchor or hormuz_anchor)
        if score >= threshold or correction_match:
            matches.append((max(score, 0.43 if correction_match else score), candidate))
    matches.sort(key=lambda row: row[0], reverse=True)
    return [{
        "id": candidate.get("id"),
        "source": candidate.get("source"),
        "title": candidate.get("title"),
        "url": candidate.get("source_url") or candidate.get("link"),
        "timestamp": candidate.get("source_timestamp") or candidate.get("published"),
        "similarity": round(score, 3),
    } for score, candidate in matches[:limit]]


async def publish_source_event(item, store, hub):
    """Persist and publish a classified event before asynchronous story enrichment."""
    timing = metrics.record_source(item.get("source"), item.get("source_published_at", item.get("published")), item.get("detected"))
    item["timestamp_valid"] = timing["timestamp_valid"]
    item["source_lag_ms"] = round(timing["source_lag_ms"], 3) if timing["source_lag_ms"] is not None else None
    classification = classify(item.get("title", ""), item.get("summary", ""))
    stage_times = dict(item.get("timestamps") or {})
    stage_times.setdefault("published", item.get("source_published_at") or item.get("published"))
    stage_times.setdefault("first_seen", item.get("detected") or datetime.now(timezone.utc).isoformat())
    stage_times.setdefault("fetched", item.get("detected") or stage_times.get("first_seen"))
    stage_times.setdefault("classified", datetime.now(timezone.utc).isoformat())
    item["timestamps"] = stage_times
    item.update(analyze_story(item))
    item.setdefault("title", "Untitled market event")
    item.setdefault("source", "Unknown source")
    item.setdefault("level", classification.level)
    item.setdefault("score", classification.score)
    item.setdefault("reason", classification.reason)
    if str(item.get("reason") or "").strip().lower() == "general market headline":
        if str(item.get("level") or classification.level).upper() in {"HIGH", "CRITICAL"}:
            item["level"] = "MEDIUM"
            item["impact"] = "MEDIUM"
        item["score"] = min(64, int(item.get("score") or classification.score))
        item["reason"] = "General market headline; insufficient specificity for HIGH impact"
    item.setdefault("impact", item.get("level") or classification.impact)
    item.setdefault("bias", classification.bias)
    item.setdefault("assets", classification.assets)
    item.setdefault("event_type", "news")
    # Queue all qualifying live-source alerts in the same database transaction as
    # the story insert. This covers RSS, X bridge, GDELT and authenticated webhooks.
    # A failed outbox write therefore rolls back the story insert too; a duplicate
    # delivery cannot strand a story without its notification.
    related = find_related(item, store)
    cross_source_duplicate = any(float(row.get("similarity") or 0) >= 0.65 for row in related)
    alert_allowed, alert_reason, official_release = telegram_alert_eligibility(item)
    item["telegram_alert_policy"] = {"eligible": alert_allowed, "reason": alert_reason, "official_release": official_release}
    published = item.get("published")
    is_fresh = False
    if published and not item.get("bootstrap_snapshot") and not item.get("historical_seed") and not item.get("stale_archive"):
        try:
            stamp = datetime.fromisoformat(str(published).replace("Z", "+00:00"))
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            age = (datetime.now(timezone.utc) - stamp.astimezone(timezone.utc)).total_seconds()
            max_age = max(1, int(os.getenv("NEWS_MAX_AGE_HOURS", "1"))) * 3600
            is_fresh = -300 <= age <= max_age
        except (TypeError, ValueError):
            is_fresh = False
    minimum = LEVELS.get(os.getenv("MIN_ALERT_LEVEL", "MEDIUM").upper(), LEVELS["MEDIUM"])
    level = LEVELS.get(str(item.get("level") or classification.level).upper(), 0)
    should_alert = (
        is_fresh and level >= minimum
        and item.get("event_type") != "macro_release_snapshot"
        and not item.get("bootstrap_snapshot")
        and alert_allowed and not cross_source_duplicate
    )
    item.setdefault("timestamps", {})["stored"] = datetime.now(timezone.utc).isoformat()
    atomic_alert_writer = getattr(store, "save_item_and_enqueue_telegram_alert", None)
    telegram_configured = bool(os.getenv("TELEGRAM_BOT_TOKEN", "").strip() and os.getenv("TELEGRAM_CHAT_ID", "").strip())
    if should_alert and telegram_configured and callable(atomic_alert_writer):
        from .telegram import format_alert
        item.setdefault("link", item.get("source_url") or "")
        item.setdefault("detected", datetime.now(timezone.utc).isoformat())
        inserted = await write_store(
            store, "save_item_and_enqueue_telegram_alert", item, format_alert(item)
        )
    else:
        # Lightweight adapters used by isolated tests do not implement the
        # production outbox contract; keep their persistence behavior unchanged.
        inserted = await write_store(store, "save_item", item)
    if inserted is False:
        return None
    await hub.publish("news", item)
    if item.get("release_metrics"):
        from .calendar import attach_release_metrics_to_calendar
        await attach_release_metrics_to_calendar(hub, item)
    if not related:
        return item
    def development_type(title):
        value = str(title or "").lower()
        if re.search(r"\b(withdraws?|retracts?|corrects?|correction|walks back|friendly fire|denies?|disputes?)\b", value):
            return "CORRECTION_OR_RETRACTION"
        if re.search(r"\b(officials believe|preliminary indications|reportedly|alleged|claims?)\b", value):
            return "UNCONFIRMED_DEVELOPMENT"
        return "ADDITIONAL_REPORTING"
    def evolution_entry(row):
        return {
            "id": row.get("id"), "source": row.get("source"), "title": row.get("title"),
            "url": row.get("source_url") or row.get("link"),
            "timestamp": row.get("timestamp") or row.get("source_timestamp") or row.get("published"),
            "development_type": development_type(row.get("title")),
        }
    item["related_coverage"] = [dict(row, development_type=development_type(row.get("title"))) for row in related]
    item["coverage_count"] = len(related)
    item["coverage_status"] = "ADDITIONAL_REPORTING_FOUND"
    item["event_evolution"] = [evolution_entry(item)] + [evolution_entry(row) for row in related]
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
            coverage[-1]["development_type"] = development_type(item.get("title"))
            prior["coverage_count"] = len(coverage)
            prior["coverage_status"] = "ADDITIONAL_REPORTING_FOUND"
            history = list(prior.get("event_evolution") or [])
            if not any(row.get("id") == prior.get("id") for row in history):
                history.insert(0, evolution_entry(prior))
            if not any(row.get("id") == item.get("id") for row in history):
                history.append(evolution_entry(item))
            prior["event_evolution"] = history[-20:]
            prior.update(analyze_story(prior))
            prior.update(apply_event_evolution_score(prior))
            await write_store(store, "update_item", prior)
            await hub.publish("story_update", prior)
    return item
