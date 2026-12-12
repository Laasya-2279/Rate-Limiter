# ADR-003: Aligned windows and lazy cleanup of idle keys

**Status:** Accepted

**Decision:**
- Fixed and counter windows are aligned to multiples of the window length, not to each key's first request.
- Idle keys are purged lazily inside `hit()` at most once per `gc_interval` (default: one window, or the time
  to refill a bucket), plus an explicit `purge()`.

**Why:** Aligned windows need no per-key start time and make Redis keys easy to expire. Lazy cleanup avoids a
background thread and keeps memory proportional to *active* keys.

**Trade-offs:** Aligned fixed windows allow the boundary burst (measured, see the comparison script). A purge
pass is O(number of keys) while holding the lock; with millions of keys it should move to sharded locks or a
background sweeper.
