"""Canonical UTC timestamp utilities used across models, services, routes, and the execution engine."""
from datetime import datetime, timezone


def utcnow_naive() -> datetime:
    """Return the current UTC timestamp without tzinfo for portable SQLAlchemy DateTime columns."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def utcnow_iso() -> str:
    """Return the current UTC timestamp as an ISO-8601 string."""
    return utcnow_naive().isoformat()
