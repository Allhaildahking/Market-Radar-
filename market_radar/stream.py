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
                try:
                    queue.get_nowait()
                    queue.put_nowait(packet)
                except (asyncio.QueueEmpty, asyncio.QueueFull):
                    self.clients.discard(queue)
        metrics.record("event_hub_fanout", (time.perf_counter() - started) * 1000)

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
        try:
            try:
                last_id = int(request.headers.get("Last-Event-ID", "0"))
            except ValueError:
                last_id = 0
            replay = [packet for packet in self.recent if packet["id"] > last_id]
            for packet in replay[-100:]:
                await self._write(response, packet)
            while True:
                try:
                    packet = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    heartbeat = {"id": None, "event": "heartbeat", "data": {}, "emitted_at": time.time()}
                    await self._write(response, heartbeat)
                    continue
                await self._write(response, packet)
        except (ConnectionResetError, asyncio.CancelledError, asyncio.TimeoutError):
            pass
        finally:
            self.clients.discard(queue)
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
        return {"clients": len(self.clients), "replay_buffer": len(self.recent),
                "replay_capacity": self.recent.maxlen, "dropped_packets": self.dropped_packets,
                "last_event_id": self.sequence}
