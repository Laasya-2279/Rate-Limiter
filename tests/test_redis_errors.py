"""Error policy and argument handling of RedisLimiter, using a fake client (no Redis server needed)."""
import pytest

pytest.importorskip("redis")
from redis.exceptions import ConnectionError as RedisConnectionError  # noqa: E402

from ratelimiter import CircuitBreaker, Decision, RedisLimiter, make_limiter  # noqa: E402
from ratelimiter.redis_backend import BackendUnavailable  # noqa: E402
from ratelimiter.testing import FakeClock  # noqa: E402


class FakeScript:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.calls = []

    def __call__(self, keys, args):
        self.calls.append((keys, args))
        if self.error:
            raise self.error
        return self.result


class FakeClient:
    def __init__(self, script):
        self.script = script
        self.registered = []

    def register_script(self, source):
        self.registered.append(source)
        return self.script


def limiter(script, **kwargs):
    return RedisLimiter(FakeClient(script), "token_bucket", 5, 10.0, **kwargs)


def test_parses_the_script_reply():
    lim = limiter(FakeScript(result=[1, 4, b"0.000000000", b"2.500000000"]))
    assert lim.hit("a") == Decision(True, 5, 4, 0.0, 2.5)
    blocked = limiter(FakeScript(result=[0, 0, "3.250000000", "7.000000000"])).hit("a")
    assert (blocked.allowed, blocked.retry_after, blocked.reset_after) == (False, 3.25, 7.0)
    assert not blocked.degraded


def test_sends_key_and_arguments():
    script = FakeScript(result=[1, 4, "0", "0"])
    lim = limiter(script, prefix="app", clock=FakeClock(12.5))
    lim.hit("user-1", cost=2)
    keys, args = script.calls[0]
    assert keys == ["app:token_bucket:user-1"]
    assert args == [5, 10.0, 2, "12.5"]


def test_empty_time_argument_means_use_redis_time():
    script = FakeScript(result=[1, 4, "0", "0"])
    limiter(script).hit("a")
    assert script.calls[0][1][3] == ""


def test_fail_open_by_default():
    lim = limiter(FakeScript(error=RedisConnectionError("down")))
    d = lim.hit("a")
    assert d.allowed and d.degraded


def test_fail_closed():
    lim = limiter(FakeScript(error=RedisConnectionError("down")), on_error="deny", degraded_retry_after=2.0)
    d = lim.hit("a")
    assert not d.allowed and d.degraded and d.retry_after == 2.0
    assert d.headers()["Retry-After"] == "2"


def test_raise_policy():
    lim = limiter(FakeScript(error=RedisConnectionError("down")), on_error="raise")
    with pytest.raises(RedisConnectionError):
        lim.hit("a")


def test_argument_validation():
    script = FakeScript(result=[1, 0, "0", "0"])
    lim = limiter(script)
    with pytest.raises(ValueError):
        lim.hit("a", cost=0)
    with pytest.raises(ValueError):
        lim.hit("a", cost=6)
    assert script.calls == []                   # rejected before touching Redis
    with pytest.raises(ValueError):
        RedisLimiter(FakeClient(script), "nope", 5, 10.0)
    with pytest.raises(ValueError):
        RedisLimiter(FakeClient(script), "token_bucket", 5, 10.0, on_error="maybe")


def test_make_limiter_builds_redis_backend():
    lim = make_limiter("fixed_window", 5, 10.0, backend="redis", client=FakeClient(FakeScript()))
    assert isinstance(lim, RedisLimiter)
    with pytest.raises(ValueError):
        make_limiter("fixed_window", 5, 10.0, backend="redis")
    with pytest.raises(ValueError):
        make_limiter("fixed_window", 5, 10.0, backend="memcached")


def test_each_algorithm_has_a_script():
    for name in ("fixed_window", "sliding_log", "sliding_counter", "token_bucket"):
        client = FakeClient(FakeScript())
        RedisLimiter(client, name, 5, 10.0)
        assert "ARGV[1]" in client.registered[0]


# ---------------------------------------------------------------- circuit breaker

def test_breaker_stops_calling_redis_after_repeated_failures():
    script = FakeScript(error=RedisConnectionError("down"))
    lim = limiter(script)                                   # default breaker: 3 failures
    decisions = [lim.hit("a") for _ in range(50)]
    assert len(script.calls) == 3                           # the other 47 never touched Redis
    assert all(d.allowed and d.degraded for d in decisions)
    assert lim.breaker.is_open


def test_breaker_probes_and_recovers():
    clock = FakeClock()
    script = FakeScript(error=RedisConnectionError("down"))
    lim = limiter(script, breaker=CircuitBreaker(failure_threshold=2, cooldown=5, clock=clock))
    lim.hit("a")
    lim.hit("a")
    assert lim.breaker.is_open
    script.error = None
    script.result = [1, 4, "0", "0"]
    assert lim.hit("a").degraded                            # still inside the cooldown
    clock.advance(6)
    d = lim.hit("a")                                        # the probe succeeds
    assert d.allowed and not d.degraded
    assert not lim.breaker.is_open


def test_breaker_can_be_disabled():
    script = FakeScript(error=RedisConnectionError("down"))
    lim = limiter(script, breaker=False)
    for _ in range(20):
        lim.hit("a")
    assert len(script.calls) == 20 and lim.breaker is None


def test_open_breaker_with_raise_policy_raises_backend_unavailable():
    clock = FakeClock()
    script = FakeScript(error=RedisConnectionError("down"))
    lim = limiter(script, on_error="raise", breaker=CircuitBreaker(failure_threshold=1, cooldown=5, clock=clock))
    with pytest.raises(RedisConnectionError):
        lim.hit("a")
    with pytest.raises(BackendUnavailable):
        lim.hit("a")


def test_open_breaker_with_deny_policy_blocks():
    lim = limiter(FakeScript(error=RedisConnectionError("down")), on_error="deny")
    for _ in range(5):
        d = lim.hit("a")
    assert not d.allowed and d.degraded


def test_redis_limiter_is_marked_blocking():
    assert limiter(FakeScript()).blocking is True
