import pytest

from ratelimiter import SlidingWindowCounter
from ratelimiter.testing import FakeClock


def make(limit=100, window=10.0, start=0.0):
    clock = FakeClock(start)
    return SlidingWindowCounter(limit, window, clock=clock), clock


def test_allows_up_to_limit_then_blocks():
    lim, _ = make(limit=3)
    assert [lim.hit("a").allowed for _ in range(4)] == [True, True, True, False]


def test_boundary_burst_is_nearly_eliminated():
    lim, clock = make(limit=100, window=10.0)
    clock.now = 9.9
    first = sum(lim.hit("a").allowed for _ in range(100))
    clock.now = 10.1
    second = sum(lim.hit("a").allowed for _ in range(100))
    # previous window still weighs 99% at t=10.1, so only about one more request fits
    assert first == 100
    assert second == 1


def test_previous_window_fades_out_linearly():
    lim, clock = make(limit=100, window=10.0)
    clock.now = 5.0
    for _ in range(100):
        lim.hit("a")
    clock.now = 15.0   # halfway through the next window: previous weighs 50%
    allowed = sum(lim.hit("a").allowed for _ in range(100))
    assert allowed == 50


def test_idle_for_two_windows_forgets_everything():
    lim, clock = make(limit=5, window=10.0)
    for _ in range(5):
        lim.hit("a")
    clock.now = 25.0
    assert sum(lim.hit("a").allowed for _ in range(5)) == 5


def test_retry_after_within_current_window():
    lim, clock = make(limit=10, window=10.0)
    clock.now = 5.0
    for _ in range(10):
        lim.hit("a")           # cur=10 in window 0
    clock.now = 10.0           # window 1 starts: prev=10 (weight 1.0), cur=0
    d = lim.hit("a")
    assert not d.allowed
    # needs prev * (1 - t/10) <= 9  ->  t >= 1.0
    assert d.retry_after == pytest.approx(1.0)
