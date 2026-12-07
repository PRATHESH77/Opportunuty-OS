"""Shared resilient JSON HTTP transport with retry and standardized error translation."""
from typing import Any, Callable

import httpx

from app.core.config import settings


def post_json_with_retries(
    url: str,
    *,
    payload: dict[str, Any],
    headers: dict[str, str],
    timeout: float,
    error_cls: type[Exception],
    provider_label: str,
    auth_error_message: str,
    rate_limit_message: str | None = None,
    on_error_response: Callable[[httpx.Response], None] | None = None,
    retries: int | None = None,
) -> Any:
    """POST JSON with retry on rate limits (429), timeouts, and transient network errors."""
    attempts = max(1, (settings.MAX_AGENT_RETRIES if retries is None else retries) + 1)
    last_error: str | None = None

    for _ in range(attempts):
        try:
            with httpx.Client(timeout=timeout) as client:
                response = client.post(url, json=payload, headers=headers)
            if response.status_code == 429:
                last_error = rate_limit_message or f"{provider_label} rate limit reached (HTTP 429)."
                continue
            if response.status_code in (401, 403):
                raise error_cls(auth_error_message)
            if response.status_code >= 400:
                if on_error_response is not None:
                    on_error_response(response)
                raise error_cls(f"{provider_label} returned HTTP {response.status_code}.")
            return response.json()
        except httpx.TimeoutException:
            last_error = f"{provider_label} request timed out."
        except httpx.HTTPError as exc:
            last_error = f"{provider_label} network error: {exc.__class__.__name__}."

    raise error_cls(last_error or f"{provider_label} request failed.")
