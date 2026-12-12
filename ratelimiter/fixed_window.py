from __future__ import annotations

import math
import time

from ratelimiter.base import Clock, Decision, Limiter


class FixedWindow(Limiter):
    """At most `limit` units per aligned time window.

    O(1) time and memory per key, but a client can send `limit` requests just before a window
    boundary and `limit` more just after it: up to 2x the limit in a short span.
    """

    def __init__(self, limit: int, window: float, *, clock: Clock = time.monotonic,
                 gc_interval: float | None = None):
        if limit < 1 or window <= 0:
            raise ValueError("limit must be >= 1 and window > 0")
        self.limit = limit
        self.window = window
        super().__init__(clock, window if gc_interval is None else gc_interval)

    def _hit(self, key: str, cost: int, now: float) -> Decision:
        idx = math.floor(now / self.window)
        entry = self._state.get(key)
        if entry is None or entry[0] != idx:
            entry = [idx, 0]  # [window index, units used]
            self._state[key] = entry
        until_reset = (idx + 1) * self.window - now
        if entry[1] + cost <= self.limit:
            entry[1] += cost
            return Decision(True, self.limit, self.limit - entry[1], 0.0, until_reset)
        return Decision(False, self.limit, max(self.limit - entry[1], 0), until_reset, until_reset)

    def _is_stale(self, state, now: float) -> bool:
        return state[0] < math.floor(now / self.window)
