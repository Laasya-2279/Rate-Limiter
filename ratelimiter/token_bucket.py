from __future__ import annotations

import time

from ratelimiter.base import EPS, Clock, Decision, Limiter


class TokenBucket(Limiter):
    """Bucket of `capacity` tokens refilled continuously at `refill_rate` tokens per second.

    Allows bursts up to the capacity, then a steady rate. A new key starts with a full bucket.
    O(1) memory per key (tokens and last refill time).
    """

    def __init__(self, capacity: int, refill_rate: float, *, clock: Clock = time.monotonic,
                 gc_interval: float | None = None):
        if capacity < 1 or refill_rate <= 0:
            raise ValueError("capacity must be >= 1 and refill_rate > 0")
        self.limit = capacity
        self.capacity = capacity
        self.refill_rate = refill_rate
        full_after = capacity / refill_rate
        super().__init__(clock, full_after if gc_interval is None else gc_interval)

    @classmethod
    def from_limit(cls, limit: int, window: float, **kwargs) -> "TokenBucket":
        """`limit` requests per `window` seconds on average, with bursts up to `limit`."""
        return cls(limit, limit / window, **kwargs)

    def _hit(self, key: str, cost: int, now: float) -> Decision:
        st = self._state.get(key)
        if st is None:
            st = [float(self.capacity), now]  # [tokens, last refill time]
            self._state[key] = st
        tokens = min(self.capacity, st[0] + max(0.0, now - st[1]) * self.refill_rate)
        st[1] = now

        if tokens + EPS >= cost:
            tokens -= cost
            st[0] = tokens
            return Decision(True, self.limit, int(tokens + EPS), 0.0,
                            (self.capacity - tokens) / self.refill_rate)

        st[0] = tokens
        retry = (cost - tokens) / self.refill_rate
        return Decision(False, self.limit, int(tokens + EPS), retry,
                        (self.capacity - tokens) / self.refill_rate)

    def _is_stale(self, state, now: float) -> bool:
        refilled = state[0] + max(0.0, now - state[1]) * self.refill_rate
        return refilled + EPS >= self.capacity
