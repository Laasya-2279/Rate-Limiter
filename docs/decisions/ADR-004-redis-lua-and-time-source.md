# ADR-004: Atomic Lua scripts and Redis as the time source

**Status:** Accepted

**Problem:** With several app processes, "read the counter, decide, write it back" from the client is a race: two
processes can both read 99 of 100 and both allow a request.

**Decision:**
- Each algorithm is one Lua script executed with `EVALSHA`. Redis runs a script atomically, so a decision is a
  single round trip with no race.
- Production mode passes no time and the script calls `TIME` on the Redis server, so all app servers share one
  clock. Tests pass an explicit time so they can use a fake clock without sleeping.
- The scripts mirror the in-memory algorithms line by line, and a differential test runs the same random traffic
  through both and requires identical decisions.
- Every key gets a TTL when it is written (window length, plus a second of margin), so idle keys disappear on their
  own and there is nothing to purge.

**Trade-offs**
- Scripts block Redis while they run. Fixed window, token bucket and sliding counter are O(1); the sliding log is
  O(limit) per hit, which is why it suits small limits only.
- `TIME` inside a script needs Redis 5+ (effects replication); the tests and CI use Redis 7.
- State in Redis is one key per limiter key. Redis Cluster would need hash tags to keep related keys together;
  not needed here.
- Timestamps in the sliding log are doubles, so epoch times keep microsecond precision (about 2e-7 s resolution).
