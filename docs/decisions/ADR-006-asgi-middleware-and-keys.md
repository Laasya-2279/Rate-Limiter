# ADR-006: Pure ASGI middleware, first-match rules, trust-aware client IPs

**Status:** Accepted

**Decision**
- The middleware is plain ASGI (no Starlette or FastAPI imports), so it works with any ASGI framework and can be
  tested by calling it directly.
- Rules are checked in order and the **first match wins**. Each rule has its own name, which prefixes the key, so
  two rules never share a budget by accident.
- Limiters that do network I/O (`blocking = True`, such as `RedisLimiter`) are called through
  `run_in_executor`, so a slow Redis call cannot stall the event loop. In-memory limiters are called inline.
- The client IP is the direct peer, unless the peer is a listed trusted proxy; then `X-Forwarded-For` is read from the
  right, taking the first hop that is not itself a trusted proxy. Everything left of that is client-supplied and
  ignored.
- Per-tier limits (free vs paid keys) use `TieredLimiter`, which picks a limiter from the request key.
- A limiter that raises is handled by the middleware's own `on_error` (default fail-open), so a limiter bug cannot
  turn into a 500 on every request.

**Trade-offs**
- First match wins means one request cannot be counted against both an IP rule and a key rule; use
  `by_header(..., fallback=by_ip())` or choose the stricter rule first.
- `by_header` keys are client-chosen: a caller can rotate fake API keys to dodge limits unless the keys are validated
  elsewhere.
- The thread pool hop costs some latency per request for Redis-backed limiters; an async Redis client would avoid
  it and is the natural next improvement.
