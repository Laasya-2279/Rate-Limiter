from __future__ import annotations

from ratelimiter.fixed_window import FixedWindow
from ratelimiter.sliding_counter import SlidingWindowCounter
from ratelimiter.sliding_log import SlidingWindowLog
from ratelimiter.token_bucket import TokenBucket

ALGORITHMS = ("fixed_window", "sliding_log", "sliding_counter", "token_bucket")


def make_limiter(algorithm: str, limit: int, window: float, *, backend: str = "memory", **kwargs):
    """Build a limiter allowing `limit` requests per `window` seconds with the named algorithm.

    backend="memory" (default): in-process. backend="redis": pass `client=<redis.Redis>` plus the
    RedisLimiter options (prefix, clock, on_error, ...).
    """
    if backend == "redis":
        from ratelimiter.redis_backend import RedisLimiter  # optional dependency, imported lazily

        client = kwargs.pop("client", None)
        if client is None:
            raise ValueError("backend='redis' needs client=<redis.Redis instance>")
        return RedisLimiter(client, algorithm, limit, window, **kwargs)
    if backend != "memory":
        raise ValueError(f"unknown backend {backend!r}; choose 'memory' or 'redis'")
    if algorithm == "fixed_window":
        return FixedWindow(limit, window, **kwargs)
    if algorithm == "sliding_log":
        return SlidingWindowLog(limit, window, **kwargs)
    if algorithm == "sliding_counter":
        return SlidingWindowCounter(limit, window, **kwargs)
    if algorithm == "token_bucket":
        return TokenBucket.from_limit(limit, window, **kwargs)
    raise ValueError(f"unknown algorithm {algorithm!r}; choose from {ALGORITHMS}")
