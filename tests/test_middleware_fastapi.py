"""Smoke test that the middleware works inside a real FastAPI app."""
import pytest

pytest.importorskip("fastapi")
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from ratelimiter import RateLimitMiddleware, Rule, make_limiter  # noqa: E402


def test_works_as_fastapi_middleware():
    app = FastAPI()

    @app.get("/ping")
    def ping():
        return {"ok": True}

    # token bucket with a huge window never refills during the test, so the result is deterministic
    app.add_middleware(RateLimitMiddleware, rules=[Rule(make_limiter("token_bucket", 2, 10**6))],
                       exempt_paths=())
    client = TestClient(app)
    responses = [client.get("/ping") for _ in range(3)]
    assert [r.status_code for r in responses] == [200, 200, 429]
    assert responses[0].headers["x-ratelimit-limit"] == "2"
    assert "retry-after" in responses[2].headers
