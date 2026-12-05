"""Exponential backoff and retry policy for native automation jobs."""
from datetime import datetime, timedelta, timezone


class RetryManager:
    def __init__(self, base_delay_seconds: int = 15, max_delay_seconds: int = 1800):
        self.base_delay_seconds = max(1, base_delay_seconds)
        self.max_delay_seconds = max(self.base_delay_seconds, max_delay_seconds)

    def backoff_seconds(self, attempt: int) -> int:
        # attempt is 1-based (1 -> base, 2 -> 2*base, 3 -> 4*base, ...)
        exponent = max(0, attempt - 1)
        return min(self.max_delay_seconds, self.base_delay_seconds * (2 ** exponent))

    def next_retry_at(self, attempt: int, now: datetime | None = None) -> datetime:
        ref = now or datetime.now(timezone.utc).replace(tzinfo=None)
        return ref + timedelta(seconds=self.backoff_seconds(attempt))

    @staticmethod
    def should_retry(attempts: int, max_attempts: int, error: Exception | None = None) -> bool:
        if attempts >= max_attempts:
            return False
        # Configuration / validation / unknown-action / tampering errors are permanent.
        if error is not None and error.__class__.__name__ in (
            "UnknownActionError",
            "ActionValidationError",
            "ApprovalError",
            "ValueError",
        ):
            return False
        return True
