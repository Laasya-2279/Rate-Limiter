from __future__ import annotations

from ratelimiter.base import Limiter
from ratelimiter.fixed_window import FixedWindow
from ratelimiter.sliding_counter import SlidingWindowCounter
from ratelimiter.sliding_log import SlidingWindowLog
from ratelimiter.token_bucket import TokenBucket

ALGORITHMS = ("fixed_window", "sliding_log", "sliding_counter", "token_bucket")


def make_limiter(algorithm: str, limit: int, window: float, **kwargs) -> Limiter:
    """Build a limiter allowing `limit` requests per `window` seconds with the named algorithm."""
    if algorithm == "fixed_window":
        return FixedWindow(limit, window, **kwargs)
    if algorithm == "sliding_log":
        return SlidingWindowLog(limit, window, **kwargs)
    if algorithm == "sliding_counter":
        return SlidingWindowCounter(limit, window, **kwargs)
    if algorithm == "token_bucket":
        return TokenBucket.from_limit(limit, window, **kwargs)
    raise ValueError(f"unknown algorithm {algorithm!r}; choose from {ALGORITHMS}")
