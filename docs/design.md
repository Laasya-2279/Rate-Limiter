# Design: rate limiter

## Goals

A reusable rate-limiting library, usable on its own and as middleware in front of the URL shortener.

**Functional**
- Limit requests per key (user, API key, IP) with a configurable limit and window.
- Four interchangeable algorithms: fixed window, sliding window log, sliding window counter, token bucket.
- Different limits per endpoint and per key (week 4).
- A decision object with everything an HTTP layer needs: allowed, remaining, retry-after, reset time.
- In-memory backend (this step) and a Redis backend that is correct across several app instances (week 4).
- FastAPI middleware that returns `429` with `Retry-After` and `X-RateLimit-*` headers (week 4).

**Non-functional**
- Correct under concurrency: with N threads or processes hammering one key, never allow more than the limit.
- O(1) or small bounded work per request; memory must not grow with the number of idle keys.
- Testable without sleeping (injectable clock).
- Decide what happens when the backing store is down (fail-open or fail-closed) and measure it (week 4).

**Out of scope**: authentication, billing quotas, adaptive limits, distributed coordination beyond Redis.

## API

```python
from ratelimiter import make_limiter

limiter = make_limiter("token_bucket", limit=100, window=60)   # 100 requests per minute
decision = limiter.hit("user-42")            # or hit("user-42", cost=5)
if not decision.allowed:
    ...  # reject; decision.retry_after seconds until it would succeed
headers = decision.headers()                 # X-RateLimit-Limit / -Remaining / -Reset / Retry-After
```

`Decision` fields: `allowed`, `limit`, `remaining`, `retry_after`, `reset_after`.

## Algorithm comparison

| | Fixed window | Sliding log | Sliding counter | Token bucket |
|---|---|---|---|---|
| Accuracy | Exact per window, but up to 2x burst across a boundary | Exact | Approximate (assumes even spread) | Exact for its own model |
| Memory per key | 2 numbers | Up to `limit` timestamps | 3 numbers | 2 numbers |
| Work per hit | O(1) | O(evicted entries) | O(1) | O(1) |
| Bursts | Up to 2x at boundaries | None | Slight | Allowed up to capacity, by design |
| Good for | Cheap coarse limits | Strict limits, small limits | Large-scale approximate limits | APIs that allow bursts then a steady rate |

Measured numbers for boundary bursts, accuracy, memory and speed come from
`python benchmarks/compare_algorithms.py`.

## Roadmap

| Step | Content |
|---|---|
| 1 (done) | Interface, four in-memory algorithms, fake-clock tests incl. concurrency, comparison script, CI |
| 2 (done) | Redis backend with Lua scripts (atomic), differential tests against the in-memory reference, multi-process test, Redis server time, error policy |
| 3 (done) | ASGI middleware: per-endpoint and per-key limits, tiers, trusted-proxy client IPs, 429/503 and headers, circuit breaker, measured outage cost |
| 4 | Integrate into the URL shortener, load test abuse traffic, write up trade-offs |

## Open questions for step 3

- Fail-open or fail-closed per endpoint, and what the added latency is when Redis hangs (ADR-005).
- How to key limits (IP, API key, both) and what to do behind proxies (`X-Forwarded-For` trust).
