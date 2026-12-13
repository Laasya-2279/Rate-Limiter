"""Common types: the Decision a limiter returns and the thread-safe Limiter base class."""
from __future__ import annotations

import math
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Callable

Clock = Callable[[], float]

# Tolerance for floating point comparisons (token refill, weighted window estimates).
EPS = 1e-9


@dataclass(frozen=True)
class Decision:
    """Result of one `hit()`.

    allowed      whether the request may proceed
    limit        the configured limit (bucket capacity for a token bucket)
    remaining    whole units still available after this decision (never negative)
    retry_after  seconds until a request of the same cost would be allowed (0 when allowed)
    reset_after  seconds until the key's usage has fully reset
    degraded     True when the backing store failed and this decision is the configured fallback
                 (remaining/retry_after/reset_after are then not meaningful)
    """

    allowed: bool
    limit: int
    remaining: int
    retry_after: float
    reset_after: float
    degraded: bool = False

    def headers(self) -> dict[str, str]:
        """HTTP headers for this decision. Retry-After is only present when blocked."""
        headers = {
            "X-RateLimit-Limit": str(self.limit),
            "X-RateLimit-Remaining": str(max(self.remaining, 0)),
            "X-RateLimit-Reset": str(math.ceil(self.reset_after)),
        }
        if not self.allowed:
            headers["Retry-After"] = str(max(1, math.ceil(self.retry_after)))
        return headers


class Limiter(ABC):
    """Thread-safe, keyed rate limiter.

    Rules shared by every algorithm (see ADR-002):
    - Only allowed requests consume budget; a blocked request changes nothing.
    - `cost` lets one request count as several units. A cost above the limit can never
      succeed, so it raises ValueError instead of returning a misleading retry_after.
    - Idle keys are purged lazily, at most once per `gc_interval` seconds, so memory does not
      grow with the number of keys ever seen.
    """

    limit: int
    blocking = False  # True for limiters that do network I/O in hit(); middleware then offloads the call

    def __init__(self, clock: Clock = time.monotonic, gc_interval: float = 60.0):
        self._clock = clock
        self._lock = threading.Lock()
        self._state: dict[str, Any] = {}
        self._gc_interval = gc_interval
        self._last_gc = clock()

    def hit(self, key: str, cost: int = 1) -> Decision:
        if cost < 1:
            raise ValueError("cost must be at least 1")
        if cost > self.limit:
            raise ValueError(f"cost {cost} exceeds the limit {self.limit}; it could never be allowed")
        with self._lock:
            now = self._clock()
            if now - self._last_gc >= self._gc_interval:
                self._gc(now)
            return self._hit(key, cost, now)

    def reset(self, key: str) -> None:
        with self._lock:
            self._state.pop(key, None)

    def purge(self) -> int:
        """Drop idle keys now. Returns how many were removed."""
        with self._lock:
            return self._gc(self._clock())

    def __len__(self) -> int:
        with self._lock:
            return len(self._state)

    def _gc(self, now: float) -> int:
        stale = [k for k, st in self._state.items() if self._is_stale(st, now)]
        for k in stale:
            del self._state[k]
        self._last_gc = now
        return len(stale)

    @abstractmethod
    def _hit(self, key: str, cost: int, now: float) -> Decision: ...

    @abstractmethod
    def _is_stale(self, state: Any, now: float) -> bool:
        """True if forgetting this key's state would not change any future decision."""
