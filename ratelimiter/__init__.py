from ratelimiter.base import Decision, Limiter
from ratelimiter.factory import ALGORITHMS, make_limiter
from ratelimiter.fixed_window import FixedWindow
from ratelimiter.sliding_counter import SlidingWindowCounter
from ratelimiter.sliding_log import SlidingWindowLog
from ratelimiter.token_bucket import TokenBucket

__all__ = [
    "ALGORITHMS", "Decision", "FixedWindow", "Limiter", "RedisLimiter", "SlidingWindowCounter",
    "SlidingWindowLog", "TokenBucket", "make_limiter",
]


def __getattr__(name):
    # RedisLimiter needs the optional `redis` package, so it is imported only when asked for.
    if name == "RedisLimiter":
        from ratelimiter.redis_backend import RedisLimiter

        return RedisLimiter
    raise AttributeError(f"module 'ratelimiter' has no attribute {name!r}")
