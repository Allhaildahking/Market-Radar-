"""Optional asynchronous editorial copy desk using an OpenAI-compatible provider.

Original publisher text is retained. Social posts and direct statements are never rewritten.
"""
import asyncio
import json
import logging
import os
from .storage import write_store

log = logging.getLogger("market_radar.editorial")
_QUEUE = asyncio.Queue(maxsize=300)


def enabled():
    return bool(
        os.getenv("EDITORIAL_REWRITE_API_KEY", "").strip()
        and os.getenv("EDITORIAL_REWRITE_MODEL", "").strip()
        and os.getenv("EDITORIAL_REWRITE_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"}
    )


def enqueue(item):
    if not enabled() or item.get("platform") in {"x", "bluesky"} or item.get("preserve_source_copy"):
        return False
    if not item.get("title") or not item.get("summary"):
        return False
    try:
        _QUEUE.put_nowait(dict(item))
        return True
    except asyncio.QueueFull:
        log.warning("Editorial rewrite queue is full; keeping publisher copy unchanged")
        return False


async def editorial_rewrite_worker(session, store, hub):
    if not enabled():
        log.info("Editorial rewrite provider not configured; publisher copy remains unchanged")
        return
    endpoint = os.getenv("EDITORIAL_REWRITE_API_URL", "https://api.openai.com/v1/chat/completions").strip()
    key = os.getenv("EDITORIAL_REWRITE_API_KEY", "").strip()
    model = os.getenv("EDITORIAL_REWRITE_MODEL", "").strip()
    semaphore = asyncio.Semaphore(1)
    timeout = float(os.getenv("EDITORIAL_REWRITE_TIMEOUT_SECONDS", "8"))
    while True:
        item = await _QUEUE.get()
        try:
            prompt = (
                "Rewrite this news report for a concise professional newsroom. Preserve every factual "
                "claim, attribution, uncertainty, number, date and named entity. Do not add context or "
                "infer facts. Keep direct quotations exactly as supplied. Return JSON with only "
                "headline and summary. Headline <= 180 characters; summary <= 900 characters.\n"
                + json.dumps({"headline": item.get("title"), "summary": item.get("summary")}, ensure_ascii=False)
            )
            async with semaphore:
                async with session.post(
                    endpoint,
                    headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
                    json={
                        "model": model,
                        "messages": [
                            {"role": "system", "content": "You are a precise copy editor. Never invent or adjudicate facts."},
                            {"role": "user", "content": prompt},
                        ],
                        "temperature": 0.1,
                        "max_tokens": 500,
                        "response_format": {"type": "json_object"},
                    },
                    timeout=timeout,
                ) as response:
                    response.raise_for_status()
                    payload = await response.json()
            content = payload["choices"][0]["message"]["content"]
            rewritten = json.loads(content)
            headline = str(rewritten.get("headline") or "").strip()
            summary = str(rewritten.get("summary") or "").strip()
            if not headline or not summary or len(headline) > 220 or len(summary) > 1200:
                raise ValueError("Provider returned empty or overlong editorial copy")
            if item.get("platform") in {"x", "bluesky"}:
                continue
            current = next((row for row in store.latest_items(2000) if row.get("id") == item.get("id")), None)
            if not current:
                continue
            current.setdefault("source_title", current.get("title"))
            current.setdefault("source_summary", current.get("summary"))
            current["title"] = headline
            current["summary"] = summary
            current["editorial_rewrite_status"] = "complete"
            current["editorial_rewrite_model"] = model
            await write_store(store, "update_item", current)
            await hub.publish("story_update", current)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("Editorial rewrite failed; original publisher copy retained: %s", str(exc)[:180])
        finally:
            _QUEUE.task_done()
