# ADR-005: What happens when Redis is unavailable

**Status:** Accepted

**Decision:** `RedisLimiter(on_error=...)` takes one of three policies, default `"allow"`:
- `allow` (fail-open): let the request through and mark the decision `degraded=True`.
- `deny` (fail-closed): block with `retry_after` set to `degraded_retry_after` (default 1 s). The middleware
  turns this into a `503`, not a `429`, because it is not the client's fault.
- `raise`: re-raise the `RedisError` (`BackendUnavailable` when the circuit breaker is open).

A **circuit breaker** is on by default (3 consecutive failures open it; one probe is let through per 5 s
cooldown). `breaker=False` disables it.

**Why fail-open by default:** a rate limiter protects a service; it should not take the service down when the
limiter's own storage fails. Endpoints where a missing limit is dangerous (login attempts, expensive operations)
can choose `deny`.

**Measured: a hung Redis is not free without a breaker.** With Redis frozen (`CLIENT PAUSE`) every `hit()` waits
for the client's socket timeout, then returns the fallback decision:

| Socket timeout | p50 per request while Redis hangs | p99 | hits/s |
|---|---|---|---|
| 200 ms | 218 ms | 233 ms | 4.8 |
| 50 ms | 64 ms | 118 ms | 14.5 |

Fail-open therefore means "fail slow, then open". Two defences: a short socket timeout, and the breaker, which
stops paying the timeout on every request (`benchmarks/outage_latency.py` compares breaker off and on).

**Trade-offs**
- During an outage there is no protection at all under fail-open, so abuse gets through.
- Behind the breaker, the first few failures and one probe per cooldown still pay the timeout.
- `degraded=True` lets middleware skip rate-limit headers and count outages in metrics.
