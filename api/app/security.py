"""API-layer security: authentication, rate limiting and response headers."""

from __future__ import annotations

import hashlib
import hmac
import logging
import threading
import time
from collections import defaultdict

from fastapi import HTTPException, Request, status
from fastapi.security import APIKeyHeader
from pydantic import SecretStr

logger = logging.getLogger("app.security")

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def client_id_for(api_key: str | None, request: Request) -> str:
    """Stable, non-reversible identifier for logs and rate-limit buckets.

    Raw API keys are never logged; we log a short SHA-256 prefix instead.
    """
    if api_key:
        return "key:" + hashlib.sha256(api_key.encode()).hexdigest()[:12]
    return "ip:" + (request.client.host if request.client else "unknown")


class APIKeyAuth:
    def __init__(self, keys: list[SecretStr]):
        self._keys = [k.get_secret_value().encode() for k in keys]

    @property
    def enabled(self) -> bool:
        return bool(self._keys)

    def verify(self, presented: str | None) -> bool:
        if not self.enabled:
            return True
        if not presented:
            return False
        candidate = presented.encode()
        # Constant-time comparison against every key so timing reveals nothing.
        return any([hmac.compare_digest(candidate, k) for k in self._keys])


class RateLimiter:
    """Token bucket per client. In-memory, so it is per instance.

    For multiple Cloud Run instances, back this with Redis or enforce limits at
    an API gateway; the interface would stay the same.
    """

    def __init__(self, per_minute: int):
        self.capacity = max(per_minute, 1)
        self.refill_per_s = self.capacity / 60.0
        self._buckets: dict[str, tuple[float, float]] = defaultdict(lambda: (float(self.capacity), time.monotonic()))
        self._lock = threading.Lock()

    def allow(self, client: str) -> tuple[bool, float]:
        """Return (allowed, seconds_until_next_token)."""
        with self._lock:
            tokens, last = self._buckets[client]
            now = time.monotonic()
            tokens = min(self.capacity, tokens + (now - last) * self.refill_per_s)
            if tokens >= 1:
                self._buckets[client] = (tokens - 1, now)
                return True, 0.0
            self._buckets[client] = (tokens, now)
            return False, (1 - tokens) / self.refill_per_s


def enforce(request: Request, api_key: str | None) -> str:
    """Authenticate and rate-limit one request. Returns the client id."""
    auth: APIKeyAuth = request.app.state.auth
    limiter: RateLimiter = request.app.state.rate_limiter
    client = client_id_for(api_key if auth.enabled else None, request)

    if not auth.verify(api_key):
        logger.warning("auth_failed", extra={"client": client_id_for(None, request)})
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Missing or invalid API key.",
            headers={"WWW-Authenticate": "APIKey"},
        )

    allowed, retry_after = limiter.allow(client)
    if not allowed:
        logger.warning("rate_limited", extra={"client": client})
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Rate limit exceeded.",
            headers={"Retry-After": str(int(retry_after) + 1)},
        )

    request.state.client = client
    return client


SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
}
