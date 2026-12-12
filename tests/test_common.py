"""Behaviour every algorithm must share."""
import random
import threading

import pytest

from ratelimiter import ALGORITHMS, Decision, make_limiter
from ratelimiter.testing import FakeClock

LIMIT = 5
WINDOW = 10.0


def build(name, start=0.0):
    clock = FakeClock(start)
    return make_limiter(name, LIMIT, WINDOW, clock=clock), clock


@pytest.mark.parametrize("name", ALGORITHMS)
def test_keys_are_independent(name):
    lim, _ = build(name)
    for _ in range(LIMIT):
        assert lim.hit("a").allowed
    assert not lim.hit("a").allowed
    assert lim.hit("b").allowed


@pytest.mark.parametrize("name", ALGORITHMS)
def test_blocked_requests_do_not_consume_budget(name):
    lim, clock = build(name)
    for _ in range(LIMIT):
        lim.hit("a")
    blocked = lim.hit("a")
    assert not blocked.allowed
    for _ in range(100):
        lim.hit("a")           # hammering while blocked must not push the retry time out
    again = lim.hit("a")
    assert again.retry_after == pytest.approx(blocked.retry_after)


@pytest.mark.parametrize("name", ALGORITHMS)
def test_cost_validation(name):
    lim, _ = build(name)
    with pytest.raises(ValueError):
        lim.hit("a", cost=0)
    with pytest.raises(ValueError):
        lim.hit("a", cost=LIMIT + 1)


@pytest.mark.parametrize("name", ALGORITHMS)
def test_decision_fields_when_allowed_and_blocked(name):
    lim, _ = build(name)
    d = lim.hit("a")
    assert d.allowed and d.limit == LIMIT and d.retry_after == 0.0
    assert 0 <= d.remaining < LIMIT
    for _ in range(LIMIT):
        d = lim.hit("a")
    assert not d.allowed and d.remaining == 0 and d.retry_after > 0 and d.reset_after > 0


@pytest.mark.parametrize("name", ALGORITHMS)
def test_retry_after_is_accurate(name):
    """Right at retry_after the request is allowed; slightly before, it is not."""
    rng = random.Random(7)
    checked = 0
    for _ in range(300):
        clock = FakeClock(rng.uniform(0, 50))
        lim = make_limiter(name, LIMIT, WINDOW, clock=clock)
        for _ in range(rng.randint(1, 30)):
            clock.advance(rng.uniform(0, 3))
            lim.hit("a", cost=rng.randint(1, 2))
        decision = lim.hit("a")
        for _ in range(60):
            if not decision.allowed:
                break
            decision = lim.hit("a")
        if decision.allowed:
            continue
        clock.advance(max(decision.retry_after - 0.01, 0.0))
        assert not lim.hit("a").allowed
        clock.advance(0.01 + 1e-6)
        assert lim.hit("a").allowed
        checked += 1
    assert checked > 100


@pytest.mark.parametrize("name", ALGORITHMS)
def test_thread_safety_total_allowed_equals_limit(name):
    clock = FakeClock(1.0)       # frozen: nothing expires or refills during the test
    lim = make_limiter(name, 100, WINDOW, clock=clock)
    counts = []

    def worker():
        counts.append(sum(lim.hit("shared").allowed for _ in range(50)))

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sum(counts) == 100


@pytest.mark.parametrize("name", ALGORITHMS)
def test_idle_keys_are_purged(name):
    lim, clock = build(name)
    for i in range(50):
        lim.hit(f"user-{i}")
    assert len(lim) == 50
    clock.advance(10 * WINDOW)
    assert lim.purge() == 50
    assert len(lim) == 0


@pytest.mark.parametrize("name", ALGORITHMS)
def test_lazy_gc_runs_during_hits(name):
    lim, clock = build(name)
    for i in range(50):
        lim.hit(f"user-{i}")
    clock.advance(10 * WINDOW)
    lim.hit("fresh")            # triggers the periodic cleanup
    assert len(lim) == 1


@pytest.mark.parametrize("name", ALGORITHMS)
def test_reset_forgets_a_key(name):
    lim, _ = build(name)
    for _ in range(LIMIT):
        lim.hit("a")
    assert not lim.hit("a").allowed
    lim.reset("a")
    assert lim.hit("a").allowed


def test_unknown_algorithm_is_rejected():
    with pytest.raises(ValueError):
        make_limiter("nope", 1, 1.0)


def test_headers():
    allowed = Decision(True, 10, 7, 0.0, 4.2)
    assert allowed.headers() == {
        "X-RateLimit-Limit": "10", "X-RateLimit-Remaining": "7", "X-RateLimit-Reset": "5",
    }
    blocked = Decision(False, 10, 0, 0.3, 9.0)
    h = blocked.headers()
    assert h["Retry-After"] == "1"          # never 0: clients would retry immediately
    assert h["X-RateLimit-Remaining"] == "0"


def test_boundary_burst_comparison():
    """200 requests aimed at a window boundary: how many get through per algorithm."""
    results = {}
    for name in ALGORITHMS:
        clock = FakeClock(0)
        lim = make_limiter(name, 100, 10.0, clock=clock)
        clock.now = 9.9
        total = sum(lim.hit("a").allowed for _ in range(100))
        clock.now = 10.1
        total += sum(lim.hit("a").allowed for _ in range(100))
        results[name] = total
    assert results == {
        "fixed_window": 200,     # the flaw
        "sliding_log": 100,      # exact
        "sliding_counter": 101,  # approximate, off by one here
        "token_bucket": 102,     # bucket was full, plus 0.2 s of refill at 10 tokens/s
    }
