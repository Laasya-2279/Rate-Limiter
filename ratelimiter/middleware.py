"""Pure ASGI rate-limit middleware: works with FastAPI, Starlette or any ASGI app, no extra dependencies.

    app.add_middleware(RateLimitMiddleware, rules=[
        Rule(limiter=post_limiter, prefix="/api/v1/urls", methods={"POST"}),
        Rule(limiter=default_limiter, prefix="/"),
    ])

The first rule that matches a request decides. Rules that should not share a budget get different names
(automatic by default), so two rules never count against each other.
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import math
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Sequence

from ratelimiter.base import Decision

log = logging.getLogger("ratelimiter")


# ---------------------------------------------------------------- request info and keys

@dataclass(frozen=True)
class RequestInfo:
    method: str
    path: str
    headers: dict[str, str]          # lower-cased names; repeated headers are joined with ", "
    client_host: str | None

    @classmethod
    def from_scope(cls, scope: dict) -> "RequestInfo":
        headers: dict[str, str] = {}
        for raw_name, raw_value in scope.get("headers", []):
            name = raw_name.decode("latin-1").lower()
            value = raw_value.decode("latin-1")
            headers[name] = f"{headers[name]}, {value}" if name in headers else value
        client = scope.get("client")
        return cls(scope.get("method", "GET").upper(), scope.get("path", "/"), headers,
                   client[0] if client else None)


KeyFunc = Callable[[RequestInfo], str]


def _parse_networks(trusted: Iterable[str]):
    return tuple(ipaddress.ip_network(t, strict=False) for t in trusted)


def _is_trusted(host: str | None, networks) -> bool:
    if not host or not networks:
        return False
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return any(address in net for net in networks)


def client_ip(info: RequestInfo, trusted_networks=()) -> str | None:
    """The caller's IP. X-Forwarded-For is only believed when the direct peer is a trusted proxy, and then
    the address is taken from the right: the first hop that is not one of our own proxies. Anything to the
    left of it was written by the client and could be forged."""
    peer = info.client_host
    forwarded = info.headers.get("x-forwarded-for")
    if not forwarded or not _is_trusted(peer, trusted_networks):
        return peer
    hops = [h.strip() for h in forwarded.split(",") if h.strip()]
    for hop in reversed(hops):
        if not _is_trusted(hop, trusted_networks):
            return hop
    return hops[0] if hops else peer


def by_ip(trusted_proxies: Iterable[str] = ()) -> KeyFunc:
    """Key by client IP. List your reverse proxies or load balancers in `trusted_proxies`
    (addresses or CIDR ranges); with none listed, X-Forwarded-For is ignored."""
    networks = _parse_networks(trusted_proxies)

    def key(info: RequestInfo) -> str:
        return "ip:" + (client_ip(info, networks) or "unknown")

    return key


def by_header(name: str, fallback: KeyFunc | None = None) -> KeyFunc:
    """Key by a header such as X-API-Key, falling back to the client IP when it is missing.

    Anyone can invent header values, so only rely on this for keys you validate elsewhere, or pair it
    with a per-IP rule."""
    lowered = name.lower()
    fallback_key = fallback or by_ip()

    def key(info: RequestInfo) -> str:
        value = info.headers.get(lowered)
        return f"{lowered}:{value}" if value else fallback_key(info)

    return key


# ---------------------------------------------------------------- limits per tier

class TieredLimiter:
    """Different limiters for different kinds of caller, e.g. free vs paid API keys.

    `tier_of(key)` maps the request key (as produced by the rule's key function) to a tier name.
    """

    def __init__(self, limiters: dict[str, Any], tier_of: Callable[[str], str], default: str):
        if default not in limiters:
            raise ValueError("default tier must be one of the limiters")
        self.limiters = dict(limiters)
        self.tier_of = tier_of
        self.default = default
        self.blocking = any(getattr(lim, "blocking", False) for lim in self.limiters.values())

    def hit(self, key: str, cost: int = 1) -> Decision:
        limiter = self.limiters.get(self.tier_of(key), self.limiters[self.default])
        return limiter.hit(key, cost)


# ---------------------------------------------------------------- rules and middleware

@dataclass
class Rule:
    """limiter  any object with hit(key, cost) -> Decision (memory, Redis or TieredLimiter)
    prefix   matches paths starting with this string ("/" matches everything)
    methods  HTTP methods this rule applies to (None = all)
    key      how to identify the caller (default: client IP)
    cost     units one request costs
    name     namespace for the budget (default: its position in the rules list)
    """

    limiter: Any
    prefix: str = "/"
    methods: Iterable[str] | None = None
    key: KeyFunc | None = None
    cost: int = 1
    name: str = ""

    def __post_init__(self):
        self.methods = None if self.methods is None else frozenset(m.upper() for m in self.methods)
        self.key = self.key or by_ip()

    def matches(self, info: RequestInfo) -> bool:
        if self.methods is not None and info.method not in self.methods:
            return False
        return info.path.startswith(self.prefix)


class RateLimitMiddleware:
    """on_error decides what happens if the limiter itself raises: "allow" (default, fail-open),
    "deny" (503) or "raise". It is separate from the limiter's own backend policy: it is the last line of
    defence so a limiter bug cannot take the app down."""

    def __init__(self, app, rules: Sequence[Rule], *, exempt_paths: Iterable[str] = ("/health",),
                 on_error: str = "allow", include_headers: bool = True):
        if on_error not in ("allow", "deny", "raise"):
            raise ValueError("on_error must be 'allow', 'deny' or 'raise'")
        self.app = app
        self.rules = list(rules)
        for i, rule in enumerate(self.rules):
            if not rule.name:
                rule.name = f"rule{i}"
        self.exempt_paths = frozenset(exempt_paths)
        self.on_error = on_error
        self.include_headers = include_headers

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        info = RequestInfo.from_scope(scope)
        rule = None if info.path in self.exempt_paths else next((r for r in self.rules if r.matches(info)), None)
        if rule is None:
            await self.app(scope, receive, send)
            return

        key = f"{rule.name}:{rule.key(info)}"
        try:
            decision = await _hit(rule.limiter, key, rule.cost)
        except Exception as exc:
            if self.on_error == "raise":
                raise
            log.exception("rate limiter failed (%s)", self.on_error)
            decision = Decision(self.on_error == "allow", 0, 0, 1.0, 1.0, degraded=True)

        if not decision.allowed:
            await _reject(send, decision)
            return

        extra = decision.headers() if (self.include_headers and not decision.degraded) else {}
        if not extra:
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                message = dict(message)
                headers = list(message.get("headers", []))
                headers.extend((k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in extra.items())
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_headers)


async def _hit(limiter, key: str, cost: int) -> Decision:
    if getattr(limiter, "blocking", False):
        # Network I/O must not run on the event loop, or one slow Redis call stalls every request.
        return await asyncio.get_running_loop().run_in_executor(None, limiter.hit, key, cost)
    return limiter.hit(key, cost)


async def _reject(send, decision: Decision) -> None:
    if decision.degraded:
        status, payload = 503, {"detail": "Rate limiting is temporarily unavailable"}
        headers = {"Retry-After": str(max(1, math.ceil(decision.retry_after)))}
    else:
        status = 429
        payload = {"detail": "Rate limit exceeded", "retry_after": max(1, math.ceil(decision.retry_after))}
        headers = decision.headers()
    body = json.dumps(payload).encode()
    raw = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
    raw.extend((k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in headers.items())
    await send({"type": "http.response.start", "status": status, "headers": raw})
    await send({"type": "http.response.body", "body": body})
