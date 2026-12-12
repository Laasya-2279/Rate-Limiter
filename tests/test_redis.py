"""Redis backend tests. They need a Redis server and are skipped when none is reachable.

  docker compose up -d redis        # then: pytest
  REDIS_URL=redis://localhost:6379/15 is used by default (database 15 is wiped by these tests)
"""
import multiprocessing
import os
import random
import threading
import uuid

import pytest

redis = pytest.importorskip("redis")

from ratelimiter import ALGORITHMS, RedisLimiter, make_limiter  # noqa: E402
from ratelimiter.testing import FakeClock  # noqa: E402
from tests._workers import hammer  # noqa: E402

URL = os.environ.get("REDIS_URL", "redis://localhost:6379/15")


def _connect():
    try:
        client = redis.Redis.from_url(URL, socket_timeout=2, socket_connect_timeout=2)
        client.ping()
        return client
    except redis.exceptions.RedisError:
        return None


CLIENT = _connect()
pytestmark = pytest.mark.skipif(CLIENT is None, reason=f"no Redis server reachable at {URL}")

LIMIT = 5
WINDOW = 10.0


def fresh(name, limit=LIMIT, window=WINDOW, clock=None, **kwargs):
    return RedisLimiter(CLIENT, name, limit, window, prefix=f"t:{uuid.uuid4().hex}", clock=clock, **kwargs)


@pytest.mark.parametrize("name", ALGORITHMS)
@pytest.mark.parametrize("config", [(5, 10.0), (20, 7.5), (1, 3.0)])
def test_matches_in_memory_reference(name, config):
    """Same random traffic, same fake clock: Redis decisions must equal the in-memory ones."""
    limit, window = config
    rng = random.Random(f"{name}-{config}")
    for _ in range(40):
        clock = FakeClock(rng.uniform(0, 50))
        memory = make_limiter(name, limit, window, clock=clock)
        remote = fresh(name, limit, window, clock=clock)
        for _ in range(rng.randint(5, 40)):
            clock.advance(rng.choice([0.0, rng.uniform(0, 1), rng.uniform(0, window * 0.7)]))
            cost = rng.randint(1, min(3, limit))
            a = memory.hit("k", cost=cost)
            b = remote.hit("k", cost=cost)
            assert (b.allowed, b.remaining) == (a.allowed, a.remaining), (name, config, cost)
            assert b.retry_after == pytest.approx(a.retry_after, abs=1e-6)
            assert b.reset_after == pytest.approx(a.reset_after, abs=1e-6)


@pytest.mark.parametrize("name", ALGORITHMS)
def test_blocked_requests_do_not_consume_budget(name):
    clock = FakeClock(1.0)
    lim = fresh(name, clock=clock)
    for _ in range(LIMIT):
        assert lim.hit("a").allowed
    blocked = lim.hit("a")
    assert not blocked.allowed
    for _ in range(50):
        lim.hit("a")
    assert lim.hit("a").retry_after == pytest.approx(blocked.retry_after)


@pytest.mark.parametrize("name", ALGORITHMS)
def test_keys_are_independent(name):
    lim = fresh(name, clock=FakeClock(1.0))
    for _ in range(LIMIT):
        lim.hit("a")
    assert not lim.hit("a").allowed
    assert lim.hit("b").allowed


@pytest.mark.parametrize("name", ALGORITHMS)
def test_retry_after_is_accurate(name):
    rng = random.Random(11)
    checked = 0
    for _ in range(60):
        clock = FakeClock(rng.uniform(0, 50))
        lim = fresh(name, clock=clock)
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
    assert checked > 20


@pytest.mark.parametrize("name", ALGORITHMS)
def test_threads_never_exceed_the_limit(name):
    lim = fresh(name, limit=100, clock=FakeClock(1.0))   # frozen clock: nothing expires or refills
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
def test_separate_processes_never_exceed_the_limit(name):
    """The point of the Redis backend: 4 processes, each with its own connection, one shared budget.

    A huge window keeps every algorithm frozen in time; time comes from Redis (TIME), not the clients.
    """
    prefix = f"t:{uuid.uuid4().hex}"
    jobs = [(URL, name, prefix, "shared", 100, 10**9, 60)] * 4
    with multiprocessing.get_context("spawn").Pool(4) as pool:
        counts = pool.map(hammer, jobs)
    assert sum(counts) == 100, counts


@pytest.mark.parametrize("name", ALGORITHMS)
def test_state_expires_by_ttl(name):
    lim = fresh(name, clock=FakeClock(1.0))
    lim.hit("a")
    keys = list(CLIENT.scan_iter(match=lim._key("*")))
    assert len(keys) == 1
    assert 0 < CLIENT.pttl(keys[0]) <= int(WINDOW * 2 * 1000) + 2000


@pytest.mark.parametrize("name", ALGORITHMS)
def test_reset_and_len(name):
    lim = fresh(name, clock=FakeClock(1.0))
    for _ in range(LIMIT):
        lim.hit("a")
    lim.hit("b")
    assert len(lim) == 2
    lim.reset("a")
    assert len(lim) == 1
    assert lim.hit("a").allowed


@pytest.mark.parametrize("name", ALGORITHMS)
def test_uses_redis_time_when_no_clock_is_given(name):
    lim = fresh(name, limit=3, window=10**9)      # clock=None -> Redis TIME; huge window = frozen in time
    assert [lim.hit("a").allowed for _ in range(4)] == [True, True, True, False]
