# rate-limiter

![CI](https://github.com/Laasya-2279/rate-limiter/actions/workflows/ci.yml/badge.svg)

A small, dependency-free rate-limiting library with four interchangeable algorithms, built to compare their
trade-offs with tests and measurements. A Redis backend and FastAPI middleware come next, and the result plugs
into the [URL shortener](https://github.com/Laasya-2279/url-shortener).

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

## Develop

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest -v
python benchmarks/compare_algorithms.py
```

Tests use an injectable fake clock (`ratelimiter.testing.FakeClock`), so none of them sleep. They include
property-style checks of `retry_after` accuracy and a multi-threaded test that the limit is never exceeded.

## Status

- [x] Interface and four in-memory algorithms
- [x] Fake-clock tests, concurrency test, comparison script, CI
- [ ] Redis backend with Lua scripts
- [ ] FastAPI middleware (per-endpoint and per-key limits, 429 and headers)
- [ ] Fail-open vs fail-closed behaviour, measured
- [ ] Integration into the URL shortener with an abuse load test

See `docs/design.md` for requirements and the algorithm comparison, and `docs/decisions/` for ADRs.
