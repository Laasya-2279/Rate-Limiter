"""Middleware tests drive the ASGI app directly (no web framework, no network, no sleeping)."""
import asyncio
import json
import threading

import pytest

from ratelimiter import (Decision, RateLimitMiddleware, Rule, TieredLimiter, by_header, by_ip,
                         make_limiter)
from ratelimiter.testing import FakeClock


async def downstream(scope, receive, send):
    await send({"type": "http.response.start", "status": 200,
                "headers": [(b"content-type", b"application/json")]})
    await send({"type": "http.response.body", "body": b'{"ok": true}'})


def call(app, method="GET", path="/", headers=None, client=("1.2.3.4", 1000)):
    scope = {"type": "http", "method": method, "path": path, "client": client,
             "headers": [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]}
    sent = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    start = sent[0]
    headers_out = {k.decode(): v.decode() for k, v in start["headers"]}
    body = json.loads(b"".join(m.get("body", b"") for m in sent[1:]))
    return start["status"], headers_out, body


def limiter(limit, window=10.0, clock=None, algorithm="fixed_window"):
    return make_limiter(algorithm, limit, window, clock=clock or FakeClock(0.0))


def build(rules, **kwargs):
    return RateLimitMiddleware(downstream, rules, **kwargs)


def test_allows_then_blocks_with_429_and_headers():
    clock = FakeClock(0.0)
    app = build([Rule(limiter(3, clock=clock))])
    for expected_remaining in (2, 1, 0):
        status, headers, body = call(app)
        assert status == 200 and body == {"ok": True}
        assert headers["x-ratelimit-limit"] == "3"
        assert headers["x-ratelimit-remaining"] == str(expected_remaining)
    status, headers, body = call(app)
    assert status == 429
    assert body["detail"] == "Rate limit exceeded"
    assert headers["retry-after"] == "10"
    assert headers["content-type"] == "application/json"
    assert headers["x-ratelimit-remaining"] == "0"


def test_allowed_again_after_the_wait():
    clock = FakeClock(0.0)
    app = build([Rule(limiter(1, clock=clock))])
    assert call(app)[0] == 200
    assert call(app)[0] == 429
    clock.advance(10.0)
    assert call(app)[0] == 200


def test_separate_limits_per_endpoint():
    clock = FakeClock(0.0)
    app = build([
        Rule(limiter(2, clock=clock), prefix="/api/v1/urls", methods={"POST"}),
        Rule(limiter(100, clock=clock), prefix="/"),
    ])
    assert [call(app, "POST", "/api/v1/urls")[0] for _ in range(3)] == [200, 200, 429]
    assert call(app, "GET", "/abc123")[0] == 200            # other rule, untouched budget
    assert call(app, "GET", "/api/v1/urls/abc123")[0] == 200  # GET does not match the POST rule


def test_exempt_paths_and_unmatched_paths_are_never_limited():
    app = build([Rule(limiter(1), prefix="/api")], exempt_paths=("/health",))
    for _ in range(5):
        assert call(app, path="/health")[0] == 200
        assert call(app, path="/other")[0] == 200


def test_each_client_ip_has_its_own_budget():
    app = build([Rule(limiter(1))])
    assert call(app, client=("1.1.1.1", 1))[0] == 200
    assert call(app, client=("1.1.1.1", 2))[0] == 429
    assert call(app, client=("2.2.2.2", 1))[0] == 200


def test_rules_do_not_share_budgets_even_with_the_same_limiter():
    shared = limiter(1)
    app = build([Rule(shared, prefix="/a"), Rule(shared, prefix="/b")])
    assert call(app, path="/a")[0] == 200
    assert call(app, path="/b")[0] == 200       # different rule name, different keys


def test_forwarded_for_is_only_trusted_from_known_proxies():
    app = build([Rule(limiter(1), key=by_ip(trusted_proxies=["10.0.0.0/8"]))])
    proxy = ("10.0.0.5", 1)
    # The real client (as seen by our proxy) is 203.0.113.9; the left part is client-supplied.
    assert call(app, client=proxy, headers={"X-Forwarded-For": "198.51.100.7, 203.0.113.9"})[0] == 200
    assert call(app, client=proxy, headers={"X-Forwarded-For": "6.6.6.6, 203.0.113.9"})[0] == 429  # spoof ignored
    assert call(app, client=proxy, headers={"X-Forwarded-For": "6.6.6.6, 203.0.113.10"})[0] == 200


def test_forwarded_for_from_an_untrusted_peer_is_ignored():
    app = build([Rule(limiter(1), key=by_ip(trusted_proxies=["10.0.0.0/8"]))])
    peer = ("8.8.8.8", 1)
    assert call(app, client=peer, headers={"X-Forwarded-For": "1.1.1.1"})[0] == 200
    assert call(app, client=peer, headers={"X-Forwarded-For": "2.2.2.2"})[0] == 429  # same peer, new claim


def test_without_trusted_proxies_forwarded_for_is_ignored():
    app = build([Rule(limiter(1))])
    assert call(app, headers={"X-Forwarded-For": "9.9.9.9"})[0] == 200
    assert call(app, headers={"X-Forwarded-For": "8.8.8.8"})[0] == 429


def test_api_key_budgets_and_fallback_to_ip():
    app = build([Rule(limiter(1), key=by_header("X-API-Key"))])
    assert call(app, headers={"X-API-Key": "alpha"})[0] == 200
    assert call(app, headers={"x-api-key": "alpha"})[0] == 429      # header names are case-insensitive
    assert call(app, headers={"X-API-Key": "beta"})[0] == 200
    assert call(app)[0] == 200                                       # no key: falls back to the IP
    assert call(app)[0] == 429


def test_tiered_limits():
    clock = FakeClock(0.0)
    tiered = TieredLimiter(
        {"free": limiter(2, clock=clock), "pro": limiter(5, clock=clock)},
        tier_of=lambda key: "pro" if "pro-" in key else "free",
        default="free",
    )
    app = build([Rule(tiered, key=by_header("X-API-Key"))])
    free = [call(app, headers={"X-API-Key": "free-1"})[0] for _ in range(3)]
    pro = [call(app, headers={"X-API-Key": "pro-1"})[0] for _ in range(6)]
    assert free == [200, 200, 429]
    assert pro == [200] * 5 + [429]


def test_cost_per_request():
    app = build([Rule(limiter(5), cost=2)])
    assert [call(app)[0] for _ in range(3)] == [200, 200, 429]      # 2 + 2 fit, a third 2 does not


class Fixed:
    def __init__(self, decision=None, error=None, blocking=False):
        self.decision, self.error, self.blocking = decision, error, blocking
        self.threads = []

    def hit(self, key, cost=1):
        self.threads.append(threading.current_thread())
        if self.error:
            raise self.error
        return self.decision


def test_degraded_allow_passes_the_request_without_rate_limit_headers():
    app = build([Rule(Fixed(Decision(True, 5, 5, 0.0, 0.0, degraded=True)))])
    status, headers, body = call(app)
    assert status == 200 and "x-ratelimit-limit" not in headers


def test_degraded_deny_is_a_503_not_a_429():
    app = build([Rule(Fixed(Decision(False, 5, 0, 1.0, 1.0, degraded=True)))])
    status, headers, body = call(app)
    assert status == 503 and headers["retry-after"] == "1"
    assert "unavailable" in body["detail"]


def test_a_failing_limiter_fails_open_by_default():
    app = build([Rule(Fixed(error=RuntimeError("boom")))])
    assert call(app)[0] == 200


def test_a_failing_limiter_can_fail_closed_or_raise():
    assert call(build([Rule(Fixed(error=RuntimeError("boom")))], on_error="deny"))[0] == 503
    with pytest.raises(RuntimeError):
        call(build([Rule(Fixed(error=RuntimeError("boom")))], on_error="raise"))


def test_blocking_limiters_run_off_the_event_loop_thread():
    blocking = Fixed(Decision(True, 5, 4, 0.0, 1.0), blocking=True)
    inline = Fixed(Decision(True, 5, 4, 0.0, 1.0), blocking=False)
    call(build([Rule(blocking)]))
    call(build([Rule(inline)]))
    assert blocking.threads[0] is not threading.main_thread()     # asyncio.run() loop runs on the main thread
    assert inline.threads[0] is threading.main_thread()


def test_non_http_scopes_pass_through():
    seen = []

    async def app(scope, receive, send):
        seen.append(scope["type"])

    middleware = RateLimitMiddleware(app, [Rule(limiter(1))])
    asyncio.run(middleware({"type": "websocket"}, None, None))
    asyncio.run(middleware({"type": "lifespan"}, None, None))
    assert seen == ["websocket", "lifespan"]


def test_invalid_configuration():
    with pytest.raises(ValueError):
        RateLimitMiddleware(downstream, [], on_error="maybe")
    with pytest.raises(ValueError):
        TieredLimiter({"free": limiter(1)}, tier_of=lambda k: "free", default="pro")
