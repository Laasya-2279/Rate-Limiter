"""Throughput and latency of the Redis backend, per algorithm.

  docker compose up -d redis
  python benchmarks/redis_throughput.py

Uses Redis's own clock (the production mode). Keys are spread over 100 users so no single key is hot.
Results depend heavily on the machine and on Docker's network layer, so compare algorithms with each
other, not with other people's numbers.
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


def run(algorithm: str, limit: int, threads: int):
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
    all_lat = sorted(x for lst in latencies for x in lst)
    p50 = all_lat[len(all_lat) // 2] * 1000
    p99 = all_lat[int(len(all_lat) * 0.99)] * 1000
    return sum(counts) / elapsed, p50, p99


def main():
    redis.Redis.from_url(URL).ping()
    print("| Algorithm | Limit | Threads | hits/s | p50 (ms) | p99 (ms) |\n|---|---|---|---|---|---|")
    for limit in (100, 1000):
        for name in ALGORITHMS:
            for threads in (1, 8):
                rate, p50, p99 = run(name, limit, threads)
                print(f"| {name} | {limit} | {threads} | {rate:,.0f} | {p50:.2f} | {p99:.2f} |")


if __name__ == "__main__":
    main()
