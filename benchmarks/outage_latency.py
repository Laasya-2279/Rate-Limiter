"""What does a Redis hang cost per request, and what does the circuit breaker change?

  docker compose up -d redis
  python benchmarks/outage_latency.py

Redis is frozen with CLIENT PAUSE (it keeps accepting connections but answers no commands). While it is
frozen, RedisLimiter.hit() waits for the client's socket timeout and then returns the fallback decision
(degraded). Without a circuit breaker that wait is paid by every request; with one, only the first few
failures and one probe per cooldown pay it, and the rest return immediately.

The breaker here uses a 1 s cooldown so a few probes are visible within the short measurement.
"""
import logging
import os
import time
import uuid

import redis

from ratelimiter import CircuitBreaker, RedisLimiter

logging.getLogger("ratelimiter").setLevel(logging.ERROR)    # one warning per failed call would flood the output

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


def row(timeout, breaker, phase, latencies, degraded, seconds):
    lat = sorted(latencies)
    p50 = lat[len(lat) // 2] * 1000
    p99 = lat[int(len(lat) * 0.99)] * 1000
    worst = lat[-1] * 1000
    pct = 100 * degraded / len(lat)
    return (f"| {timeout * 1000:.0f} ms | {breaker} | {phase} | {len(lat) / seconds:,.0f} | "
            f"{p50:.3f} | {p99:.3f} | {worst:.1f} | {pct:.0f}% |")


def main():
    control = redis.Redis.from_url(URL, socket_timeout=5)
    control.ping()
    print("| Socket timeout | Breaker | Phase | hits/s | p50 (ms) | p99 (ms) | max (ms) | Degraded |")
    print("|---|---|---|---|---|---|---|---|")
    for timeout in (0.2, 0.05):
        for use_breaker in (False, True):
            client = redis.Redis.from_url(URL, socket_timeout=timeout, socket_connect_timeout=timeout)
            breaker = CircuitBreaker(failure_threshold=3, cooldown=1.0) if use_breaker else False
            limiter = RedisLimiter(client, "token_bucket", 1_000_000, 60.0,
                                   prefix=f"outage:{uuid.uuid4().hex}", breaker=breaker)
            label = "on" if use_breaker else "off"

            lat, deg = timed_hits(limiter, PHASE_SECONDS)
            print(row(timeout, label, "before", lat, deg, PHASE_SECONDS))

            control.execute_command("CLIENT", "PAUSE", int(PAUSE_SECONDS * 1000), "ALL")
            lat, deg = timed_hits(limiter, MEASURE_PAUSED)
            print(row(timeout, label, "during pause", lat, deg, MEASURE_PAUSED))

            time.sleep(max(0.0, PAUSE_SECONDS - MEASURE_PAUSED) + 0.5)    # let the pause expire
            lat, deg = timed_hits(limiter, PHASE_SECONDS)
            print(row(timeout, label, "after", lat, deg, PHASE_SECONDS))


if __name__ == "__main__":
    main()
