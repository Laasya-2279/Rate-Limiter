# ADR-002: Only allowed requests consume budget; cost above the limit is an error

**Status:** Accepted

**Decision:** A blocked request changes no state. `cost` counts as several units, and a cost larger than the
limit raises `ValueError`.

**Why:** If blocked requests were counted, a client hammering a blocked endpoint would push its own retry time
further out, which makes `Retry-After` wrong and punishes well-behaved retry loops. A request that can never fit
would otherwise return a `retry_after` that is a lie.

**Trade-off:** A client that keeps retrying while blocked is not penalised extra. Abuse protection for that case
(for example temporary bans) is a separate feature.
