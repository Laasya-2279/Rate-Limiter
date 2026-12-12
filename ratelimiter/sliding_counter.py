from __future__ import annotations

import math
import time

from ratelimiter.base import EPS, Clock, Decision, Limiter


def _retry_after(prev: float, cur: float, elapsed: float, window: float, limit: int, cost: int) -> float:
    """Earliest time (assuming no further hits) at which `cost` more units would be allowed."""
    left_in_window = window - elapsed

    # Phase 1: rest of the current window. The previous window's weight keeps shrinking.
    slack = limit - cost - cur
    if slack >= 0 and prev > 0:
        t = max(0.0, window * (1 - slack / prev) - elapsed)
        if t <= left_in_window:
            return t

    # Phase 2: next window. The current count becomes the "previous" one and fades out.
    if cur == 0:
        return left_in_window
    slack2 = limit - cost  # >= 0 because cost <= limit
    return left_in_window + max(0.0, window * (1 - slack2 / cur))


class SlidingWindowCounter(Limiter):
    """Approximate sliding window using two counters.

    The estimate is `previous_count * (1 - elapsed/window) + current_count`, which assumes the
    previous window's requests were spread evenly. O(1) memory per key (three numbers) and much
    smaller boundary bursts than a fixed window, at the price of being approximate.
    """

    def __init__(self, limit: int, window: float, *, clock: Clock = time.monotonic,
                 gc_interval: float | None = None):
        if limit < 1 or window <= 0:
            raise ValueError("limit must be >= 1 and window > 0")
        self.limit = limit
        self.window = window
        super().__init__(clock, window if gc_interval is None else gc_interval)

    def _hit(self, key: str, cost: int, now: float) -> Decision:
        w = self.window
        idx = math.floor(now / w)
        st = self._state.get(key)
        if st is None:
            st = [idx, 0, 0]  # [window index, current count, previous count]
            self._state[key] = st
        elif st[0] != idx:
            st[2] = st[1] if st[0] == idx - 1 else 0
            st[1] = 0
            st[0] = idx

        elapsed = now - idx * w
        prev, cur = st[2], st[1]
        estimate = prev * (1 - elapsed / w) + cur

        if estimate + cost <= self.limit + EPS:
            st[1] += cost
            remaining = max(0, math.floor(self.limit - (estimate + cost) + EPS))
            return Decision(True, self.limit, remaining, 0.0, self._reset_after(prev, st[1], elapsed))

        remaining = max(0, math.floor(self.limit - estimate + EPS))
        retry = _retry_after(prev, cur, elapsed, w, self.limit, cost)
        return Decision(False, self.limit, remaining, retry, self._reset_after(prev, cur, elapsed))

    def _reset_after(self, prev: float, cur: float, elapsed: float) -> float:
        w = self.window
        if cur > 0:
            return (w - elapsed) + w
        if prev > 0:
            return w - elapsed
        return 0.0

    def _is_stale(self, state, now: float) -> bool:
        return state[0] < math.floor(now / self.window) - 1
