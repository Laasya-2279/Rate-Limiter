# rate-limiter

![CI](https://github.com/Laasya-2279/rate-limiter/actions/workflows/ci.yml/badge.svg)

A small rate-limiting library with four interchangeable algorithms and two backends (in-memory and Redis),
built to compare trade-offs with tests and measurements. The core has no dependencies. FastAPI middleware comes
next, and the result plugs into the [URL shortener](https://github.com/Laasya-2279/url-shortener).

| Algorithm | Idea |
|---|---|
| `fixed_window` | Count per aligned window. Cheap, but allows up to 2x bursts at window boundaries |
| `sliding_log` | Remember every request time. Exact, but memory grows with the limit |
| `sliding_counter` | Weight the previous window's count. O(1) memory, approximate |
| `token_bucket` | Refill tokens at a steady rate. Allows bursts up to the capacity |

## Use

```python
from ratelimiter import make_limiter

limiter = make_limiter("sliding_counter", limit=100, window=60)   # 100 requests per minute

decision = limiter.hit("api-key-123")        # hit("api-key-123", cost=5) for expensive calls
if decision.allowed:
    ...
else:
    print(f"retry in {decision.retry_after:.1f}s")
print(decision.headers())                    # X-RateLimit-* and Retry-After
```

## Redis backend

Every decision is one atomic Lua script, so the limit holds across many processes and servers. In production
the script reads Redis's own clock, so servers never disagree about time.

```python
import redis
from ratelimiter import make_limiter

limiter = make_limiter("token_bucket", limit=100, window=60, backend="redis",
                       client=redis.Redis(host="localhost"), on_error="allow")   # fail-open
decision = limiter.hit("api-key-123")
if decision.degraded:
    ...  # Redis failed and this is the fallback decision
```

`on_error` is `"allow"` (default, fail-open), `"deny"` (fail-closed) or `"raise"`. See ADR-004 and ADR-005.

## Protect a web app

```python
from ratelimiter import RateLimitMiddleware, Rule, by_header, by_ip, make_limiter

app.add_middleware(RateLimitMiddleware, rules=[
    Rule(make_limiter("sliding_counter", 10, 60), prefix="/items", methods={"POST"},
         key=by_ip(trusted_proxies=["10.0.0.0/8"])),          # strict, per client IP
    Rule(make_limiter("token_bucket", 100, 60), prefix="/", key=by_header("X-API-Key")),
], exempt_paths=("/health",))
```

Pure ASGI, so it works with FastAPI, Starlette or any ASGI app. Blocked requests get `429` with `Retry-After` and
`X-RateLimit-*` headers; if the limiter fails closed the response is `503`. See `examples/fastapi_app.py` and ADR-006.

## Develop

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
docker compose up -d redis        # Redis tests are skipped when no server is reachable
pytest -v
python benchmarks/compare_algorithms.py
python benchmarks/redis_throughput.py
python benchmarks/outage_latency.py
```

Tests use an injectable fake clock (`ratelimiter.testing.FakeClock`), so none of them sleep. They include
property-style checks of `retry_after` accuracy and a multi-threaded test that the limit is never exceeded.

## Status

- [x] Interface and four in-memory algorithms
- [x] Fake-clock tests, concurrency test, comparison script, CI
- [x] Redis backend with Lua scripts, differential tests against the in-memory reference, multi-process test
- [x] ASGI middleware (per-endpoint and per-key limits, tiers, trusted proxies, 429/503 and headers)
- [x] Circuit breaker; fail-open vs fail-closed behaviour and the cost of a Redis hang, measured
- [ ] Integration into the URL shortener with an abuse load test

See `docs/design.md` for requirements and the algorithm comparison, and `docs/decisions/` for ADRs.
