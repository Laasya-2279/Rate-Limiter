"""Compare the four algorithms on accuracy, memory and speed (in-memory, single thread).

  python benchmarks/compare_algorithms.py

Prints markdown tables. Timing and memory depend on the machine; the accuracy table does not.
"""
import random
import time
import tracemalloc

from ratelimiter import ALGORITHMS, make_limiter
from ratelimiter.testing import FakeClock

LIMIT = 100
WINDOW = 10.0


def boundary_burst():
    rows = []
    for name in ALGORITHMS:
        clock = FakeClock(0)
        lim = make_limiter(name, LIMIT, WINDOW, clock=clock)
        clock.now = WINDOW - 0.1
        total = sum(lim.hit("k").allowed for _ in range(LIMIT))
        clock.now = WINDOW + 0.1
        total += sum(lim.hit("k").allowed for _ in range(LIMIT))
        rows.append((name, total))
    return rows


def sustained_overload(windows=200, offered_multiple=3.0, seed=1):
    """A client offering `offered_multiple` x the limit, evenly random. Allowed / ideal."""
    rows = []
    for name in ALGORITHMS:
        rng = random.Random(seed)
        clock = FakeClock(0)
        lim = make_limiter(name, LIMIT, WINDOW, clock=clock)
        rate = offered_multiple * LIMIT / WINDOW
        allowed = 0
        end = windows * WINDOW
        while clock() < end:
            clock.advance(rng.expovariate(rate))
            allowed += lim.hit("k").allowed
        rows.append((name, allowed / (windows * LIMIT)))
    return rows


def memory_per_key(keys=10_000):
    rows = []
    for name in ALGORITHMS:
        clock = FakeClock(0)
        lim = make_limiter(name, LIMIT, WINDOW, clock=clock)
        tracemalloc.start()
        before = tracemalloc.get_traced_memory()[0]
        for i in range(keys):
            for _ in range(LIMIT):          # fill each key to its limit
                lim.hit(f"user-{i}")
        after = tracemalloc.get_traced_memory()[0]
        tracemalloc.stop()
        rows.append((name, (after - before) / keys))
    return rows


def speed(hits=200_000, keys=1000, seed=1):
    rows = []
    for name in ALGORITHMS:
        rng = random.Random(seed)
        clock = FakeClock(0)
        lim = make_limiter(name, LIMIT, WINDOW, clock=clock)
        names = [f"user-{i}" for i in range(keys)]
        picks = [rng.choice(names) for _ in range(hits)]
        start = time.perf_counter()
        for i, key in enumerate(picks):
            if i % 50 == 0:
                clock.advance(0.01)
            lim.hit(key)
        rows.append((name, hits / (time.perf_counter() - start)))
    return rows


def main():
    print(f"## Boundary burst: {LIMIT} requests at t={WINDOW - 0.1:.1f}s and {LIMIT} at t={WINDOW + 0.1:.1f}s\n")
    print("| Algorithm | Allowed in 0.2 s (limit 100 per 10 s) |\n|---|---|")
    for name, n in boundary_burst():
        print(f"| {name} | {n} |")

    print("\n## Sustained overload (client offers 3x the limit for 200 windows)\n")
    print("| Algorithm | Allowed / ideal |\n|---|---|")
    for name, ratio in sustained_overload():
        print(f"| {name} | {ratio:.3f} |")

    print("\n## Memory per key (key filled to its limit)\n")
    print("| Algorithm | Bytes per key |\n|---|---|")
    for name, b in memory_per_key():
        print(f"| {name} | {b:,.0f} |")

    print("\n## Speed (single thread, 1,000 keys, hits per second)\n")
    print("| Algorithm | hits/s |\n|---|---|")
    for name, rate in speed():
        print(f"| {name} | {rate:,.0f} |")


if __name__ == "__main__":
    main()
