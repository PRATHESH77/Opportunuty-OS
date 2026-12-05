"""Lightweight sliding-window in-memory rate limiter for auth and public endpoints."""
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, status

from app.core.config import settings

_BUCKETS: dict[str, deque[float]] = defaultdict(deque)


def reset_rate_limits() -> None:
    _BUCKETS.clear()


def rate_limit(limit: int = 20, window_seconds: int = 60, scope: str = "default"):
    def _dependency(request: Request) -> None:
        if settings.ENV.lower() == "test" and not request.headers.get("X-Enforce-Rate-Limit"):
            return
        client_ip = request.client.host if request.client else "unknown"
        key = f"{scope}:{client_ip}"
        now = time.monotonic()
        bucket = _BUCKETS[key]
        while bucket and bucket[0] <= now - window_seconds:
            bucket.popleft()
        if len(bucket) >= limit:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please wait a moment and try again.",
                headers={"Retry-After": str(window_seconds)},
            )
        bucket.append(now)

    return _dependency
