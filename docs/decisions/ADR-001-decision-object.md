# ADR-001: Return a Decision object, not a boolean

**Status:** Accepted

**Decision:** `hit()` returns a frozen `Decision(allowed, limit, remaining, retry_after, reset_after)`.

**Why:** An HTTP layer needs `Retry-After` and `X-RateLimit-*` headers. Computing them outside the limiter
would duplicate each algorithm's internals. Returning them from the same locked operation also keeps the
numbers consistent with the decision.

**Trade-off:** A little more work per hit than a bare boolean (a few arithmetic operations). `retry_after`
for the sliding counter is computed by solving the weighted estimate and is covered by a property test.
