"""What does a Redis hang cost per request, and does CLIENT PAUSE really hang the client?

  docker compose up -d redis
  python benchmarks/outage_latency.py

Redis is frozen with CLIENT PAUSE (it keeps accepting connections but answers no commands). While it is
frozen, RedisLimiter.hit() should wait for the client's socket timeout and then return the fallback decision
(degraded). The table shows, per socket timeout and per phase, how long a request is held up.

If the "during pause" rows show sub-millisecond latency and 0% degraded, the pause did not block commands
on this setup and a "hang" cannot be simulated this way.
"""
import os
import time
import uuid

import redis

from ratelimiter import RedisLimiter

URL = os.environ.get("REDIS_URL", "redis://localhost:6379/15")
PAUSE_SECONDS = 6.0        # how long Redis stays frozen
MEASURE_PAUSED = 4.0       # how much of that time we measure
PHASE_SECONDS = 2.0


def timed_hits(limiter, seconds):
    latencies, degraded = [], 0
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        t0 = time.perf_counter()
        decision = limiter.hit("k")
        latencies.append(time.perf_counter() - t0)
        degraded += decision.degraded
    return latencies, degraded


def row(label, latencies, degraded, seconds):
    lat = sorted(latencies)
    p50 = lat[len(lat) // 2] * 1000
    p99 = lat[int(len(lat) * 0.99)] * 1000
    pct = 100 * degraded / len(lat)
    return f"| {label} | {len(lat) / seconds:,.1f} | {p50:.2f} | {p99:.2f} | {pct:.0f}% |"


def main():
    control = redis.Redis.from_url(URL, socket_timeout=5)
    control.ping()
    print("| Socket timeout | Phase | hits/s | p50 (ms) | p99 (ms) | Degraded |\n|---|---|---|---|---|---|")
    for timeout in (0.2, 0.05):
        client = redis.Redis.from_url(URL, socket_timeout=timeout, socket_connect_timeout=timeout)
        limiter = RedisLimiter(client, "token_bucket", 1_000_000, 60.0, prefix=f"outage:{uuid.uuid4().hex}")

        lat, deg = timed_hits(limiter, PHASE_SECONDS)
        print(row(f"{timeout * 1000:.0f} ms | before", lat, deg, PHASE_SECONDS))

        control.execute_command("CLIENT", "PAUSE", int(PAUSE_SECONDS * 1000), "ALL")
        lat, deg = timed_hits(limiter, MEASURE_PAUSED)
        print(row(f"{timeout * 1000:.0f} ms | during pause", lat, deg, MEASURE_PAUSED))

        time.sleep(max(0.0, PAUSE_SECONDS - MEASURE_PAUSED) + 0.5)    # let the pause expire
        lat, deg = timed_hits(limiter, PHASE_SECONDS)
        print(row(f"{timeout * 1000:.0f} ms | after", lat, deg, PHASE_SECONDS))


if __name__ == "__main__":
    main()
