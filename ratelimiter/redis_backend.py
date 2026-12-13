"""Redis-backed limiter: the same four algorithms, correct across processes and servers."""
from __future__ import annotations

import logging

from redis.exceptions import RedisError

from ratelimiter import redis_scripts
from ratelimiter.base import Clock, Decision
from ratelimiter.breaker import CircuitBreaker

log = logging.getLogger("ratelimiter")

ON_ERROR_CHOICES = ("allow", "deny", "raise")


class BackendUnavailable(RuntimeError):
    """Raised with on_error="raise" when the circuit breaker is open and Redis is not even tried."""


class RedisLimiter:
    """Same interface as the in-memory limiters, with every decision made atomically in Redis.

    clock         None (default): Redis's own clock is used, so all app servers agree on time.
                  A callable: its value is sent with each call (used by tests with a fake clock).
    on_error      What to do when Redis fails, times out or the breaker is open:
                    "allow" (default, fail-open): let the request through, Decision.degraded=True
                    "deny"  (fail-closed): block it with retry_after=`degraded_retry_after`
                    "raise": re-raise the RedisError (BackendUnavailable if the breaker is open)
    breaker       True (default): a CircuitBreaker with 3 failures / 5 s cooldown. Pass your own
                  CircuitBreaker to tune it, or False to call Redis every time. Without a breaker every
                  request waits for the client's socket timeout while Redis hangs (ADR-005).
    Idle keys expire by themselves through Redis TTLs, so there is nothing to purge.
    """

    blocking = True  # hit() does network I/O; the ASGI middleware runs it in a worker thread

    def __init__(self, client, algorithm: str, limit: int, window: float, *, prefix: str = "rl",
                 clock: Clock | None = None, on_error: str = "allow",
                 degraded_retry_after: float = 1.0, breaker: CircuitBreaker | bool = True):
        if algorithm not in redis_scripts.SCRIPTS:
            raise ValueError(f"unknown algorithm {algorithm!r}; choose from {sorted(redis_scripts.SCRIPTS)}")
        if limit < 1 or window <= 0:
            raise ValueError("limit must be >= 1 and window > 0")
        if on_error not in ON_ERROR_CHOICES:
            raise ValueError(f"on_error must be one of {ON_ERROR_CHOICES}")
        self.client = client
        self.algorithm = algorithm
        self.limit = limit
        self.window = window
        self.prefix = prefix
        self._clock = clock
        self._on_error = on_error
        self._degraded_retry_after = degraded_retry_after
        self._breaker: CircuitBreaker | None = CircuitBreaker() if breaker is True else (breaker or None)
        self._script = client.register_script(redis_scripts.SCRIPTS[algorithm])

    @property
    def breaker(self) -> CircuitBreaker | None:
        return self._breaker

    def hit(self, key: str, cost: int = 1) -> Decision:
        if cost < 1:
            raise ValueError("cost must be at least 1")
        if cost > self.limit:
            raise ValueError(f"cost {cost} exceeds the limit {self.limit}; it could never be allowed")
        if self._breaker is not None and not self._breaker.allow():
            return self._degraded(BackendUnavailable("circuit breaker is open"), log_it=False)
        now_arg = "" if self._clock is None else repr(float(self._clock()))
        try:
            allowed, remaining, retry_after, reset_after = self._script(
                keys=[self._key(key)], args=[self.limit, self.window, cost, now_arg]
            )
        except RedisError as exc:
            if self._breaker is not None:
                self._breaker.record_failure()
            return self._degraded(exc)
        if self._breaker is not None:
            self._breaker.record_success()
        return Decision(bool(int(allowed)), self.limit, int(remaining), float(retry_after), float(reset_after))

    def reset(self, key: str) -> None:
        self.client.delete(self._key(key))

    def purge(self) -> int:
        return 0  # Redis expires idle keys itself

    def __len__(self) -> int:
        return sum(1 for _ in self.client.scan_iter(match=self._key("*"), count=1000))

    def _key(self, key: str) -> str:
        return f"{self.prefix}:{self.algorithm}:{key}"

    def _degraded(self, exc: Exception, log_it: bool = True) -> Decision:
        if self._on_error == "raise":
            raise exc
        if log_it:
            log.warning("rate limiter backend error (%s): %s", self._on_error, exc)
        if self._on_error == "allow":
            return Decision(True, self.limit, self.limit, 0.0, 0.0, degraded=True)
        return Decision(False, self.limit, 0, self._degraded_retry_after, self._degraded_retry_after,
                        degraded=True)
