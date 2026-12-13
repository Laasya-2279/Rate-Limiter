from ratelimiter import CircuitBreaker
from ratelimiter.testing import FakeClock

import pytest


def test_opens_after_consecutive_failures():
    breaker = CircuitBreaker(failure_threshold=3, cooldown=5, clock=FakeClock())
    for _ in range(2):
        breaker.record_failure()
        assert breaker.allow()
    breaker.record_failure()
    assert breaker.is_open and not breaker.allow()


def test_success_resets_the_failure_count():
    breaker = CircuitBreaker(failure_threshold=3, cooldown=5, clock=FakeClock())
    for _ in range(10):
        breaker.record_failure()
        breaker.record_failure()
        breaker.record_success()           # failures were not consecutive
    assert not breaker.is_open


def test_probe_after_cooldown_then_close_on_success():
    clock = FakeClock()
    breaker = CircuitBreaker(failure_threshold=1, cooldown=5, clock=clock)
    breaker.record_failure()
    clock.advance(4.9)
    assert not breaker.allow()
    clock.advance(0.2)
    assert breaker.allow()                  # the probe
    assert not breaker.allow()              # only one probe per cooldown
    breaker.record_success()
    assert breaker.allow() and not breaker.is_open


def test_failed_probe_keeps_it_open_for_another_cooldown():
    clock = FakeClock()
    breaker = CircuitBreaker(failure_threshold=1, cooldown=5, clock=clock)
    breaker.record_failure()
    clock.advance(6)
    assert breaker.allow()
    breaker.record_failure()
    clock.advance(4)
    assert not breaker.allow()
    clock.advance(1.5)
    assert breaker.allow()


def test_invalid_arguments():
    with pytest.raises(ValueError):
        CircuitBreaker(failure_threshold=0)
    with pytest.raises(ValueError):
        CircuitBreaker(cooldown=0)
