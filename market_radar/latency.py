"""Low-overhead stage and per-source latency measurements."""
from collections import defaultdict, deque
from datetime import datetime, timezone
from threading import Lock
import math

class LatencyMetrics:
    def __init__(self, window=2000):
        self._samples=deque(maxlen=window); self._counts={}
        self._source_samples=defaultdict(lambda:deque(maxlen=window))
        self._source_counts=defaultdict(int); self._source_last={}; self._lock=Lock()

    def record(self, stage, elapsed_ms):
        value=max(0.0,float(elapsed_ms))
        with self._lock:
            self._samples.append((str(stage),value)); self._counts[stage]=self._counts.get(stage,0)+1

    def record_source(self, source, published_at, detected_at):
        from .events import as_utc
        published=as_utc(published_at); detected=as_utc(detected_at)
        valid=bool(published and detected and published<=detected)
        lag=max(0.0,(detected-published).total_seconds()*1000) if valid else None
        key=str(source or "unknown")
        with self._lock:
            self._source_counts[key]+=1
            if lag is not None: self._source_samples[key].append(lag)
            self._source_last[key]={"timestamp":datetime.now(timezone.utc).isoformat(),
                "timestamp_valid":valid,"last_lag_ms":round(lag,3) if lag is not None else None}
        return {"timestamp_valid":valid,"source_lag_ms":lag}

    @staticmethod
    def _pct(values,p):
        if not values:return None
        ordered=sorted(values); return round(ordered[max(0,min(len(ordered)-1,math.ceil(p*len(ordered))-1))],3)

    def snapshot(self):
        with self._lock:
            samples=list(self._samples); counts=dict(self._counts)
            source_samples={k:list(v) for k,v in self._source_samples.items()}
            source_counts=dict(self._source_counts); last=dict(self._source_last)
        stages={}
        for stage in {x for x,_ in samples}:
            vals=sorted(v for x,v in samples if x==stage)
            if vals: stages[stage]={"samples":len(vals),"total":counts.get(stage,len(vals)),
                "last_ms":round(vals[-1],3),"p50_ms":self._pct(vals,.5),
                "p95_ms":self._pct(vals,.95),"p99_ms":self._pct(vals,.99),"max_ms":round(max(vals),3)}
        sources={}
        for name,vals in source_samples.items():
            sources[name]={"samples":len(vals),"total":source_counts[name],
                "p50_ms":self._pct(vals,.5),"p95_ms":self._pct(vals,.95),
                "p99_ms":self._pct(vals,.99),**last.get(name,{})}
        for name,meta in last.items():
            sources.setdefault(name,{"samples":0,"total":source_counts[name],
                "p50_ms":None,"p95_ms":None,"p99_ms":None,**meta})
        return {"stages":stages,"sources":sources,"target_ms":1000,
            "scope":"server-side measurements; excludes upstream publication and browser acknowledgement",
            "source_lag_scope":"publisher timestamp to server detection; depends on publisher timestamp accuracy and clock alignment"}

metrics=LatencyMetrics()
