"""Low-overhead latency counters for the live intelligence pipeline."""
from collections import deque
from threading import Lock
from time import perf_counter

class LatencyMetrics:
    def __init__(self, window=2000):
        self._samples = deque(maxlen=window)
        self._counts = {}
        self._lock = Lock()

    def record(self, stage, elapsed_ms):
        value = max(0.0, float(elapsed_ms))
        with self._lock:
            self._samples.append((stage, value))
            self._counts[stage] = self._counts.get(stage, 0) + 1

    def snapshot(self):
        with self._lock:
            samples = list(self._samples)
            counts = dict(self._counts)
        result = {}
        for stage in {s for s, _ in samples}:
            values = sorted(v for s, v in samples if s == stage)
            if not values:
                continue
            result[stage] = {
                "samples": len(values),
                "total": counts.get(stage, len(values)),
                "last_ms": round(values[-1], 3),
                "p50_ms": round(values[len(values)//2], 3),
                "p95_ms": round(values[min(len(values)-1, int(len(values)*.95))], 3),
                "max_ms": round(values[-1] if len(values)==1 else max(values), 3),
            }
        return {"stages": result, "target_ms": 1000, "scope": "server-side measurements; excludes upstream publication and browser acknowledgement"}

metrics = LatencyMetrics()
