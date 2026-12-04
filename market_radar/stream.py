"""Bounded, low-overhead event fanout for browser SSE clients."""
import asyncio
import json
import time
from collections import deque
from aiohttp import web
from .latency import metrics


class EventHub:
    def __init__(self, replay_size=1000, client_queue_size=250):
        self.clients = set()
        self.recent = deque(maxlen=replay_size)
        self.client_queue_size = client_queue_size
        self.sequence = 0
        self.dropped_packets = 0
        self.client_drops = {}

    async def publish(self, event, data):
        started = time.perf_counter()
        self.sequence += 1
        packet = {"id": self.sequence, "event": event, "data": data, "emitted_at": time.time()}
        self.recent.append(packet)
        for queue in tuple(self.clients):
            try:
                queue.put_nowait(packet)
            except asyncio.QueueFull:
                self.dropped_packets += 1
                self.client_drops[queue] = self.client_drops.get(queue, 0) + 1
                try:
                    queue.get_nowait()
                    queue.put_nowait(packet)
                except (asyncio.QueueEmpty, asyncio.QueueFull):
                    self.clients.discard(queue)
                    self.client_drops.pop(queue, None)
        metrics.record("event_hub_fanout", (time.perf_counter() - started) * 1000)

    def replay_plan(self, last_id, limit=100):
        """Return replay packets and an explicit recovery signal when history has a gap."""
        high_water = self.sequence
        oldest = self.recent[0]["id"] if self.recent else high_water + 1
        available = [
            packet for packet in self.recent
            if packet["id"] > last_id and packet["id"] <= high_water
        ]
        gap = None
        if last_id > 0 and last_id < oldest - 1:
            gap = {
                "reason": "replay_buffer_expired",
                "requested_after": last_id,
                "oldest_available": oldest,
                "latest_available": high_water,
            }
        elif last_id == 0 and high_water > limit:
            gap = {
                "reason": "initial_replay_truncated",
                "requested_after": 0,
                "oldest_available": oldest,
                "latest_available": high_water,
            }
        if len(available) > limit:
            if gap is None:
                gap = {
                    "reason": "replay_limit_exceeded",
                    "requested_after": last_id,
                    "oldest_available": oldest,
                    "latest_available": high_water,
                }
            available = available[-limit:]
        return high_water, available, gap

    async def sse(self, request):
        response = web.StreamResponse(headers={
            "Content-Type": "text/event-stream",
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        })
        await response.prepare(request)
        queue = asyncio.Queue(maxsize=self.client_queue_size)
        self.clients.add(queue)
        self.client_drops[queue] = 0
        try:
            try:
                last_id = max(0, int(request.headers.get("Last-Event-ID", "0")))
            except (TypeError, ValueError):
                last_id = 0

            high_water, replay, gap = self.replay_plan(last_id)
            if gap:
                await self._write(response, {
                    "id": None, "event": "replay_gap", "data": gap,
                    "emitted_at": time.time(),
                })
            for packet in replay:
                await self._write(response, packet)

            reported_drops = 0
            while True:
                try:
                    packet = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    heartbeat = {"id": None, "event": "heartbeat", "data": {}, "emitted_at": time.time()}
                    await self._write(response, heartbeat)
                    continue

                # Events published while replay was being written are already in the
                # replay snapshot; skip their queued copies to avoid duplicate delivery.
                if packet["id"] <= high_water:
                    continue

                dropped = self.client_drops.get(queue, 0)
                if dropped > reported_drops:
                    await self._write(response, {
                        "id": None, "event": "replay_gap",
                        "data": {
                            "reason": "client_queue_overflow",
                            "dropped_packets": dropped - reported_drops,
                            "latest_available": self.sequence,
                        },
                        "emitted_at": time.time(),
                    })
                    reported_drops = dropped
                await self._write(response, packet)
        except (ConnectionResetError, asyncio.CancelledError, asyncio.TimeoutError):
            pass
        finally:
            self.clients.discard(queue)
            self.client_drops.pop(queue, None)
        return response

    @staticmethod
    async def _write(response, packet):
        started = time.perf_counter()
        payload = packet["data"]
        if isinstance(payload, dict):
            payload = {**payload, "_radar_emitted_at": packet["emitted_at"]}
        body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
        id_line = f"id: {packet['id']}\n" if packet.get("id") is not None else ""
        frame = f"{id_line}event: {packet['event']}\ndata: {body}\n\n"
        await response.write(frame.encode("utf-8"))
        metrics.record("sse_publish_to_write", (time.perf_counter() - started) * 1000)

    def status(self):
        return {
            "clients": len(self.clients), "replay_buffer": len(self.recent),
            "replay_capacity": self.recent.maxlen, "dropped_packets": self.dropped_packets,
            "last_event_id": self.sequence,
        }
