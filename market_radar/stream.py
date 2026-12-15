"""Durable SQLite-backed SSE event fanout with bounded client queues."""
import asyncio, json, os, time, hashlib
from collections import deque
from aiohttp import web
from .latency import metrics
from .storage import write_store


def _reader_visible_packet(packet):
    data = packet.get("data") or {}
    return data.get("event_type") != "macro_release_snapshot"

class EventHub:
    def __init__(self,replay_size=1000,client_queue_size=250,store=None):
        self.clients=set(); self.recent=deque(maxlen=replay_size)
        self.client_queue_size=client_queue_size; self.sequence=0
        self.dropped_packets=0; self.client_drops={}; self.store=store
        self.persisted_at={}
        self.calendar_hashes={}
        self.latest_tickers={}
        self.ticker_history=deque(maxlen=12000)
        self.latest_liquidation_summary=None
        self.market_context_health={"state": "connecting", "symbols": {}}
        self.summary_persist_seconds=max(5,int(os.getenv("STREAM_SUMMARY_PERSIST_SECONDS","15")))
        if store:
            latest=store.stream_event_bounds()["latest"]
            # SSE cursors are process-local, not database identity values. A
            # time-based floor prevents ID reuse after an unflushed process exit.
            self.sequence=max(latest, int(time.time()*1000)) if hasattr(store,"enable_idle_mode") else latest

    def _should_persist(self,event,data,now):
        if not self.store:
            return True
        if event == "ticker":
            return False
        if event == "liquidation_summary":
            if now-self.persisted_at.get(("liquidation_summary","global"),0)<self.summary_persist_seconds:
                return False
            self.persisted_at[("liquidation_summary","global")]=now
        elif event == "calendar":
            stable={k:v for k,v in (data or {}).items() if k not in {"fetched_at"}}
            digest=hashlib.sha256(json.dumps(stable,sort_keys=True,separators=(",",":"),default=str).encode()).hexdigest()
            key=str((data or {}).get("id") or digest)
            if self.calendar_hashes.get(key)==digest:
                return False
            self.calendar_hashes[key]=digest
        return True

    async def publish(self,event,data):
        started=time.perf_counter()
        now=time.monotonic()
        if event == "ticker" and isinstance(data, dict) and data.get("symbol"):
            self.latest_tickers[str(data["symbol"])] = dict(data)
            stamp = data.get("timestamp")
            try:
                stamp = int(stamp)
                if stamp < 10**12:
                    stamp *= 1000
                price = float(data.get("price"))
                if stamp > 0 and price > 0:
                    self.ticker_history.append({
                        "symbol": str(data["symbol"]), "timestamp": stamp,
                        "price": price, "source": data.get("source") or "unknown",
                    })
            except (TypeError, ValueError, OverflowError):
                pass
        elif event == "liquidation_summary":
            self.latest_liquidation_summary = dict(data or {})
        persist=self._should_persist(event,data,now)
        event_id=(await write_store(self.store,"save_stream_event",event,data)
                  if self.store and persist else self.sequence+1 if not self.store else None)
        if event_id is not None:
            self.sequence=max(self.sequence,int(event_id))
        packet={"id":int(event_id) if event_id is not None else None,
                "event":event,"data":data,"emitted_at":time.time()}
        if event_id is not None:
            self.recent.append(packet)
        for queue in tuple(self.clients):
            try:queue.put_nowait(packet)
            except asyncio.QueueFull:
                self.dropped_packets+=1; self.client_drops[queue]=self.client_drops.get(queue,0)+1
                try:queue.get_nowait(); queue.put_nowait(packet)
                except (asyncio.QueueEmpty,asyncio.QueueFull):
                    self.clients.discard(queue); self.client_drops.pop(queue,None)
        metrics.record("event_hub_fanout",(time.perf_counter()-started)*1000)
        return int(event_id) if event_id is not None else None

    def replay_plan(self,last_id,limit=100):
        high=self.sequence; oldest=self.recent[0]["id"] if self.recent else high+1
        rows=[p for p in self.recent if p["id"]>last_id and p["id"]<=high and _reader_visible_packet(p)]; gap=None
        if last_id>0 and last_id<oldest-1:
            gap={"reason":"replay_buffer_expired","requested_after":last_id,"oldest_available":oldest,"latest_available":high}
        elif last_id == 0 and len(rows) > limit:
            gap={"reason":"initial_replay_truncated","requested_after":0,"oldest_available":oldest,"latest_available":high}
            rows=rows[-limit:]
        elif len(rows)>limit:
            gap={"reason":"replay_limit_exceeded","requested_after":last_id,"oldest_available":oldest,"latest_available":high}; rows=rows[-limit:]
        return high,rows,gap

    async def _replay(self,last_id,limit=500):
        # Reconnect replay is deliberately memory-only. A browser reconnect must
        # never wake an idle Neon compute just to rebuild a transient dashboard.
        return self.replay_plan(last_id,limit)

    async def sse(self,request):
        response=web.StreamResponse(headers={"Content-Type":"text/event-stream","Cache-Control":"no-cache, no-transform",
            "Connection":"keep-alive","X-Accel-Buffering":"no"})
        await response.prepare(request); queue=asyncio.Queue(maxsize=self.client_queue_size)
        self.clients.add(queue); self.client_drops[queue]=0
        try:
            raw=request.headers.get("Last-Event-ID") or request.query.get("after_id") or "0"
            try:last_id=max(0,int(raw))
            except (TypeError,ValueError):last_id=0
            high,replay,gap=await self._replay(last_id,500)
            if gap:await self._write(response,{"id":None,"event":"replay_gap","data":gap,"emitted_at":time.time()})
            for packet in replay:
                if not _reader_visible_packet(packet):continue
                await self._write(response,packet)
            reported=0
            while request.transport is not None and not request.transport.is_closing():
                try:packet=await asyncio.wait_for(queue.get(),timeout=15)
                except asyncio.TimeoutError:
                    await response.write(b": ping\n\n"); continue
                if packet.get("id") is not None and packet["id"]<=high:continue
                if not _reader_visible_packet(packet):continue
                dropped=self.client_drops.get(queue,0)
                if dropped>reported:
                    await self._write(response,{"id":None,"event":"replay_gap","data":{
                        "reason":"client_queue_overflow","dropped_packets":dropped-reported,
                        "latest_available":self.sequence},"emitted_at":time.time()}); reported=dropped
                await self._write(response,packet)
        except (ConnectionResetError,asyncio.CancelledError,asyncio.TimeoutError):pass
        finally:self.clients.discard(queue); self.client_drops.pop(queue,None)
        return response

    @staticmethod
    async def _write(response,packet):
        started=time.perf_counter(); payload=packet["data"]
        if isinstance(payload,dict):payload={**payload,"_radar_emitted_at":packet.get("emitted_at",time.time())}
        body=json.dumps(payload,separators=(",",":"),ensure_ascii=False)
        id_line=f"id: {packet['id']}\n" if packet.get("id") is not None else ""
        await response.write(f"{id_line}event: {packet['event']}\ndata: {body}\n\n".encode("utf-8"))
        metrics.record("sse_publish_to_write",(time.perf_counter()-started)*1000)

    def status(self):
        result={"clients":len(self.clients),"replay_buffer":len(self.recent),"replay_capacity":self.recent.maxlen,
            "dropped_packets":self.dropped_packets,"last_event_id":self.sequence,"durable_replay":False,
            "durable_write_behind":bool(self.store)}
        result["latest_tickers"] = len(self.latest_tickers)
        result["ticker_storage"] = "memory_only"
        return result
