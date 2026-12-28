"""Sliding-window rate limit per IP. IPs live in memory only and are never stored."""
import time
from collections import deque
from threading import Lock
from typing import Deque, Dict


class RateLimiter:
    def __init__(self, limit: int, window: float = 60, clock=time.monotonic):
        self.limit, self.window, self.clock = limit, window, clock
        self.hits: Dict[str, Deque[float]] = {}
        self.lock = Lock()

    def retry_after(self, key: str) -> int:
        """Count one request. Return 0 if allowed, else the seconds to wait."""
        with self.lock:
            now = self.clock()
            for k in [k for k, q in self.hits.items() if q[-1] <= now - self.window]:
                del self.hits[k]
            hits = self.hits.setdefault(key, deque())
            while hits and hits[0] <= now - self.window:
                hits.popleft()
            if len(hits) >= self.limit:
                return int(hits[0] + self.window - now) + 1
            hits.append(now)
            return 0
