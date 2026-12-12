from __future__ import annotations

import time
from collections import deque

from ratelimiter.base import Clock, Decision, Limiter


class SlidingWindowLog(Limiter):
    """Exact sliding window: never more than `limit` units in any `window` seconds.

    Keeps one (timestamp, cost) entry per allowed request, so memory per key grows with the
    limit (up to `limit` entries) and every hit may evict old entries.
    """

    def __init__(self, limit: int, window: float, *, clock: Clock = time.monotonic,
                 gc_interval: float | None = None):
        if limit < 1 or window <= 0:
            raise ValueError("limit must be >= 1 and window > 0")
        self.limit = limit
        self.window = window
        super().__init__(clock, window if gc_interval is None else gc_interval)

    def _hit(self, key: str, cost: int, now: float) -> Decision:
        st = self._state.get(key)
        if st is None:
            st = [deque(), 0]  # [(timestamp, cost) entries, total cost inside the window]
            self._state[key] = st
        entries, total = st
        cutoff = now - self.window
        while entries and entries[0][0] <= cutoff:
            total -= entries.popleft()[1]
        st[1] = total

        if total + cost <= self.limit:
            entries.append((now, cost))
            st[1] = total + cost
            reset = entries[-1][0] + self.window - now
            return Decision(True, self.limit, self.limit - st[1], 0.0, reset)

        # Blocked: find the entry whose expiry frees enough room.
        needed = total + cost - self.limit
        freed = 0
        retry = 0.0
        for ts, c in entries:
            freed += c
            if freed >= needed:
                retry = ts + self.window - now
                break
        reset = entries[-1][0] + self.window - now
        return Decision(False, self.limit, max(self.limit - total, 0), retry, reset)

    def _is_stale(self, state, now: float) -> bool:
        entries = state[0]
        return not entries or entries[-1][0] <= now - self.window
