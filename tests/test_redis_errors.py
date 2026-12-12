"""Error policy and argument handling of RedisLimiter, using a fake client (no Redis server needed)."""
import pytest

pytest.importorskip("redis")
from redis.exceptions import ConnectionError as RedisConnectionError  # noqa: E402

from ratelimiter import Decision, RedisLimiter, make_limiter  # noqa: E402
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
