# ADR-005: What happens when Redis is unavailable

**Status:** Accepted (measured in step 3)

**Decision:** `RedisLimiter(on_error=...)` takes one of three policies, default `"allow"`:
- `allow` (fail-open): let the request through and mark the decision `degraded=True`.
- `deny` (fail-closed): block with `retry_after` set to `degraded_retry_after` (default 1 s).
- `raise`: re-raise the `RedisError` and let the caller decide.

**Why fail-open by default:** a rate limiter protects a service; it should not take the service down when the
limiter's own storage fails. Endpoints where a missing limit is dangerous (login attempts, expensive operations)
can choose `deny`.

**Trade-offs**
- During an outage there is no protection at all under fail-open, so abuse gets through.
- Every failing call still waits for the Redis client's timeout. A circuit breaker (as in the URL shortener) or a
  very short timeout is needed to keep the added latency small; this is what step 3 measures.
- `degraded=True` lets middleware skip rate-limit headers and count outages in metrics.
