import pytest

from ratelimiter import TokenBucket
from ratelimiter.testing import FakeClock


def make(capacity=5, rate=1.0, start=0.0):
    clock = FakeClock(start)
    return TokenBucket(capacity, rate, clock=clock), clock


def test_starts_full_and_allows_a_burst():
    lim, _ = make(capacity=5)
    assert sum(lim.hit("a").allowed for _ in range(10)) == 5


def test_refills_at_the_configured_rate():
    lim, clock = make(capacity=5, rate=2.0)
    for _ in range(5):
        lim.hit("a")
    assert not lim.hit("a").allowed
    clock.advance(1.0)          # 2 tokens
    assert lim.hit("a").allowed
    assert lim.hit("a").allowed
    assert not lim.hit("a").allowed


def test_never_holds_more_than_capacity():
    lim, clock = make(capacity=3, rate=1.0)
    clock.advance(1000)
    assert sum(lim.hit("a").allowed for _ in range(10)) == 3


def test_retry_after_is_time_to_next_token():
    lim, clock = make(capacity=2, rate=0.5)   # one token every 2 seconds
    lim.hit("a")
    lim.hit("a")
    clock.advance(0.5)
    d = lim.hit("a")
    assert not d.allowed
    assert d.retry_after == pytest.approx(1.5)


def test_cost_needs_enough_tokens():
    lim, clock = make(capacity=10, rate=1.0)
    assert lim.hit("a", cost=8).allowed
    d = lim.hit("a", cost=5)
    assert not d.allowed
    assert d.retry_after == pytest.approx(3.0)   # has 2, needs 5, refills 1/s


def test_from_limit_means_limit_per_window_on_average():
    clock = FakeClock(0)
    lim = TokenBucket.from_limit(60, 60.0, clock=clock)   # one token per second
    assert lim.refill_rate == pytest.approx(1.0)
    assert lim.capacity == 60
