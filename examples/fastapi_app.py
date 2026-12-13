"""Example: protect a FastAPI app with per-endpoint and per-key limits backed by Redis.

  docker compose up -d redis
  pip install -e ".[dev]" uvicorn
  uvicorn examples.fastapi_app:app
"""
import redis
from fastapi import FastAPI

from ratelimiter import RateLimitMiddleware, Rule, TieredLimiter, by_header, by_ip, make_limiter

# Short timeouts matter: while Redis hangs, a request waits this long before the limiter gives up.
client = redis.Redis(host="localhost", socket_timeout=0.05, socket_connect_timeout=0.05)


def limiter(algorithm, limit, window, name):
    return make_limiter(algorithm, limit, window, backend="redis", client=client,
                        prefix=f"example:{name}", on_error="allow")   # fail-open; circuit breaker is on by default


api_key_limits = TieredLimiter(
    {"free": limiter("token_bucket", 60, 60, "free"), "pro": limiter("token_bucket", 600, 60, "pro")},
    tier_of=lambda key: "pro" if key.startswith("rule1:x-api-key:pro-") else "free",
    default="free",
)

app = FastAPI()
app.add_middleware(
    RateLimitMiddleware,
    rules=[
        # creating things is expensive: strict, per client IP (trust the load balancer's X-Forwarded-For)
        Rule(limiter("sliding_counter", 10, 60, "create"), prefix="/items", methods={"POST"},
             key=by_ip(trusted_proxies=["10.0.0.0/8"])),
        # everything else: per API key with tiers, falling back to the IP when no key is sent
        Rule(api_key_limits, prefix="/", key=by_header("X-API-Key")),
    ],
    exempt_paths=("/health",),
)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/items")
def list_items():
    return []


@app.post("/items")
def create_item():
    return {"created": True}
