"""Abuse limits for an endpoint that costs ~4 LLM calls and 2 SQL queries per request (T-010).

Two different limits, because they protect different things:
  * RateLimiter  - requests per minute per client: stops one client from monopolising the service;
  * BusyGate     - simultaneous queries overall: bounds the work in flight (the local GPU
                   serialises model calls anyway, so a long queue only adds latency).
In-memory and per-process: correct for one server process, NOT for several (a real
deployment would use a shared store such as Redis, or the API gateway's limiter).
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable


class RateLimiter:
    def __init__(self, limit_per_minute: int, window_s: float = 60.0, clock: Callable[[], float] = time.monotonic):
        self.limit, self.window, self.clock = limit_per_minute, window_s, clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def check(self, client: str) -> float | None:
        """None if allowed (and counted); otherwise seconds until the client may retry."""
        if self.limit <= 0:
            return None
        now = self.clock()
        with self._lock:
            q = self._hits.setdefault(client, deque())
            while q and now - q[0] >= self.window:
                q.popleft()
            if len(q) >= self.limit:
                return max(self.window - (now - q[0]), 1.0)
            q.append(now)
            # Forget clients with no recent hits so the dict can't grow without bound.
            if len(self._hits) > 10_000:
                for k in [k for k, v in self._hits.items() if not v or now - v[-1] >= self.window]:
                    del self._hits[k]
            return None


class BusyGate:
    def __init__(self, max_concurrent: int):
        self._sem = threading.BoundedSemaphore(max(max_concurrent, 1))

    def try_enter(self) -> bool:
        return self._sem.acquire(blocking=False)

    def leave(self) -> None:
        self._sem.release()
