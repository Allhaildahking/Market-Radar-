import asyncio,json
from collections import deque
from aiohttp import web
class EventHub:
 def __init__(self): self.clients=set(); self.recent=deque(maxlen=500)
 async def publish(self,event,data):
  packet={"event":event,"data":data}; self.recent.append(packet)
  for q in list(self.clients):
   try:q.put_nowait(packet)
   except asyncio.QueueFull:
    try:q.get_nowait();q.put_nowait(packet)
    except Exception:self.clients.discard(q)
 async def sse(self,request):
  res=web.StreamResponse(headers={"Content-Type":"text/event-stream","Cache-Control":"no-cache","Connection":"keep-alive","X-Accel-Buffering":"no"})
  await res.prepare(request); q=asyncio.Queue(maxsize=100); self.clients.add(q)
  try:
   for p in list(self.recent)[-50:]: await res.write(f"event: {p['event']}\ndata: {json.dumps(p['data'])}\n\n".encode())
   while True:
    try:p=await asyncio.wait_for(q.get(),timeout=20)
    except asyncio.TimeoutError: await res.write(b": keepalive\n\n");continue
    await res.write(f"event: {p['event']}\ndata: {json.dumps(p['data'])}\n\n".encode())
  except (ConnectionResetError,asyncio.CancelledError):pass
  finally:self.clients.discard(q)
  return res
