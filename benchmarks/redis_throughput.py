"""Throughput and latency of the Redis backend, per algorithm.

  docker compose up -d redis
  python benchmarks/redis_throughput.py

Uses Redis's own clock (the production mode). Two experiments:

1. Spread: 100 users, hits spread evenly, so no key gets large. Measures the round trip.
2. Hot key: one key is filled to its limit, then blocked hits are measured. This is the worst case for
   the sliding log, which keeps one entry per request and scans them all on every hit, and it also shows
   how much memory each algorithm keeps per key.

Results depend on the machine and on Docker's network layer, so compare algorithms with each other.
"""
import os
import random
import threading
import time
import uuid

import redis

from ratelimiter import ALGORITHMS, RedisLimiter

URL = os.environ.get("REDIS_URL", "redis://localhost:6379/15")
SECONDS = 3.0
KEYS = [f"user-{i}" for i in range(100)]


def spread(algorithm: str, limit: int, threads: int):
    client = redis.Redis.from_url(URL)
    limiter = RedisLimiter(client, algorithm, limit, 60.0, prefix=f"bench:{uuid.uuid4().hex}")
    counts = [0] * threads
    latencies: list[list[float]] = [[] for _ in range(threads)]
    stop = time.perf_counter() + SECONDS

    def worker(i: int):
        rng = random.Random(i)
        mine = latencies[i]
        while time.perf_counter() < stop:
            key = rng.choice(KEYS)
            t0 = time.perf_counter()
            limiter.hit(key)
            mine.append(time.perf_counter() - t0)
            counts[i] += 1

    pool = [threading.Thread(target=worker, args=(i,)) for i in range(threads)]
    start = time.perf_counter()
    for t in pool:
        t.start()
    for t in pool:
        t.join()
    elapsed = time.perf_counter() - start
    lat = sorted(x for lst in latencies for x in lst)
    return sum(counts) / elapsed, lat[len(lat) // 2] * 1000, lat[int(len(lat) * 0.99)] * 1000


def hot_key(algorithm: str, limit: int):
    client = redis.Redis.from_url(URL)
    limiter = RedisLimiter(client, algorithm, limit, 10**6, prefix=f"bench:{uuid.uuid4().hex}")
    for _ in range(limit):                      # fill the key to its limit
        limiter.hit("hot")
    memory = client.memory_usage(limiter._key("hot"))
    lat = []
    stop = time.perf_counter() + SECONDS
    while time.perf_counter() < stop:
        t0 = time.perf_counter()
        decision = limiter.hit("hot")           # blocked: the algorithm still has to look at its state
        lat.append(time.perf_counter() - t0)
        assert not decision.allowed
    lat.sort()
    return memory, len(lat) / SECONDS, lat[len(lat) // 2] * 1000, lat[int(len(lat) * 0.99)] * 1000


def main():
    redis.Redis.from_url(URL).ping()
    print("## Spread over 100 keys\n")
    print("| Algorithm | Limit | Threads | hits/s | p50 (ms) | p99 (ms) |\n|---|---|---|---|---|---|")
    for limit in (100, 1000):
        for name in ALGORITHMS:
            for threads in (1, 8):
                rate, p50, p99 = spread(name, limit, threads)
                print(f"| {name} | {limit} | {threads} | {rate:,.0f} | {p50:.2f} | {p99:.2f} |")

    print("\n## One hot key filled to its limit (single thread, blocked hits)\n")
    print("| Algorithm | Limit | Redis memory for the key (bytes) | hits/s | p50 (ms) | p99 (ms) |\n|---|---|---|---|---|---|")
    for limit in (100, 1000, 10000):
        for name in ALGORITHMS:
            memory, rate, p50, p99 = hot_key(name, limit)
            print(f"| {name} | {limit} | {memory:,} | {rate:,.0f} | {p50:.2f} | {p99:.2f} |")


if __name__ == "__main__":
    main()
