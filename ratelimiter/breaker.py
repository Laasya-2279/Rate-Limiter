from __future__ import annotations

import logging
import threading
import time

log = logging.getLogger("ratelimiter")


class CircuitBreaker:
    """Stops calling a failing dependency for a while instead of waiting for its timeout every time.

    Closed: calls go through. After `failure_threshold` consecutive failures it opens and `allow()` returns
    False. Once `cooldown` seconds have passed, one caller is let through as a probe (half-open); a success
    closes the circuit, a failure keeps it open for another cooldown.
    """

    def __init__(self, failure_threshold: int = 3, cooldown: float = 5.0, clock=time.monotonic):
        if failure_threshold < 1 or cooldown <= 0:
            raise ValueError("failure_threshold must be >= 1 and cooldown > 0")
        self.failure_threshold = failure_threshold
        self.cooldown = cooldown
        self._clock = clock
        self._lock = threading.Lock()
        self._failures = 0
        self._opened_at: float | None = None

    @property
    def is_open(self) -> bool:
        return self._opened_at is not None

    def allow(self) -> bool:
        with self._lock:
            if self._opened_at is None:
                return True
            now = self._clock()
            if now - self._opened_at >= self.cooldown:
                self._opened_at = now      # half-open: this caller is the probe, others wait again
                return True
            return False

    def record_success(self) -> None:
        with self._lock:
            self._failures = 0
            self._opened_at = None

    def record_failure(self) -> None:
        with self._lock:
            self._failures += 1
            if self._failures >= self.failure_threshold:
                if self._opened_at is None:
                    log.warning("circuit breaker opened after %d consecutive failures", self._failures)
                self._opened_at = self._clock()
