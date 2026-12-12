import random

import pytest

from ratelimiter import SlidingWindowLog
from ratelimiter.testing import FakeClock


def make(limit=3, window=10.0, start=0.0):
    clock = FakeClock(start)
    return SlidingWindowLog(limit, window, clock=clock), clock


def test_allows_up_to_limit_then_blocks():
    lim, _ = make()
    assert [lim.hit("a").allowed for _ in range(4)] == [True, True, True, False]


def test_old_requests_slide_out():
    lim, clock = make(limit=2)
    lim.hit("a")            # t=0
    clock.advance(6)
    lim.hit("a")            # t=6
    assert not lim.hit("a").allowed
    clock.now = 10.0        # the t=0 request has just left the window
    assert lim.hit("a").allowed
    assert not lim.hit("a").allowed


def test_retry_after_points_at_oldest_entry():
    lim, clock = make(limit=2)
    lim.hit("a")            # t=0
    clock.advance(4)
    lim.hit("a")            # t=4
    d = lim.hit("a")
    assert d.retry_after == pytest.approx(6.0)   # t=0 entry expires at t=10


def test_cost_needs_enough_expiries():
    lim, clock = make(limit=4)
    lim.hit("a", cost=1)    # t=0
    clock.advance(1)
    lim.hit("a", cost=1)    # t=1
    clock.advance(1)
    lim.hit("a", cost=2)    # t=2, now full
    d = lim.hit("a", cost=3)
    # needs 3 free units: the entries at t=0, 1 and 2 (cost 1+1+2) must all expire -> t=12
    assert d.retry_after == pytest.approx(10.0)


def test_no_boundary_burst():
    lim, clock = make(limit=100, window=10.0)
    clock.now = 9.9
    first = sum(lim.hit("a").allowed for _ in range(100))
    clock.now = 10.1
    second = sum(lim.hit("a").allowed for _ in range(100))
    assert first + second == 100


def test_never_exceeds_limit_in_any_window():
    rng = random.Random(1)
    clock = FakeClock(0)
    lim = SlidingWindowLog(5, 10.0, clock=clock)
    allowed = []
    for _ in range(1500):
        clock.advance(rng.expovariate(1.0))
        if lim.hit("a").allowed:
            allowed.append(clock())
    assert len(allowed) > 100
    for t in allowed:
        assert sum(1 for x in allowed if t - 10.0 < x <= t) <= 5
