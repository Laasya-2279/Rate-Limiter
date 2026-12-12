import pytest

from ratelimiter import FixedWindow
from ratelimiter.testing import FakeClock


def make(limit=3, window=10.0, start=0.0):
    clock = FakeClock(start)
    return FixedWindow(limit, window, clock=clock), clock


def test_allows_up_to_limit_then_blocks():
    lim, _ = make()
    assert [lim.hit("a").allowed for _ in range(4)] == [True, True, True, False]


def test_remaining_counts_down():
    lim, _ = make()
    assert [lim.hit("a").remaining for _ in range(3)] == [2, 1, 0]


def test_resets_in_next_window():
    lim, clock = make()
    for _ in range(3):
        lim.hit("a")
    assert not lim.hit("a").allowed
    clock.now = 10.0
    assert lim.hit("a").allowed


def test_retry_after_is_time_to_window_end():
    lim, clock = make(start=2.5)
    for _ in range(3):
        lim.hit("a")
    d = lim.hit("a")
    assert not d.allowed
    assert d.retry_after == pytest.approx(7.5)


def test_boundary_burst_allows_double_the_limit():
    """The known weakness of fixed windows (see docs/design.md)."""
    lim, clock = make(limit=100, window=10.0)
    clock.now = 9.9
    first = sum(lim.hit("a").allowed for _ in range(100))
    clock.now = 10.1
    second = sum(lim.hit("a").allowed for _ in range(100))
    assert first + second == 200  # 200 requests inside 0.2 seconds


def test_keys_are_independent():
    lim, _ = make(limit=1)
    assert lim.hit("a").allowed
    assert not lim.hit("a").allowed
    assert lim.hit("b").allowed
