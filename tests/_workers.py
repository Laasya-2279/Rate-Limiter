"""Process-pool worker for the multi-process test (kept out of the test module so children stay light)."""


def hammer(args):
    url, algorithm, prefix, key, limit, window, attempts = args
    import redis

    from ratelimiter import RedisLimiter

    limiter = RedisLimiter(redis.Redis.from_url(url), algorithm, limit, window, prefix=prefix)  # Redis TIME
    return sum(limiter.hit(key).allowed for _ in range(attempts))
