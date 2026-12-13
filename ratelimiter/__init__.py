from ratelimiter.base import Decision, Limiter
from ratelimiter.breaker import CircuitBreaker
from ratelimiter.factory import ALGORITHMS, make_limiter
from ratelimiter.fixed_window import FixedWindow
from ratelimiter.middleware import RateLimitMiddleware, Rule, TieredLimiter, by_header, by_ip
from ratelimiter.sliding_counter import SlidingWindowCounter
from ratelimiter.sliding_log import SlidingWindowLog
from ratelimiter.token_bucket import TokenBucket

__all__ = [
    "ALGORITHMS", "CircuitBreaker", "Decision", "FixedWindow", "Limiter", "RateLimitMiddleware", "RedisLimiter",
    "Rule", "SlidingWindowCounter", "SlidingWindowLog", "TieredLimiter", "TokenBucket", "by_header", "by_ip",
    "make_limiter",
]


def __getattr__(name):
    # RedisLimiter needs the optional `redis` package, so it is imported only when asked for.
    if name == "RedisLimiter":
        from ratelimiter.redis_backend import RedisLimiter

        return RedisLimiter
    raise AttributeError(f"module 'ratelimiter' has no attribute {name!r}")
