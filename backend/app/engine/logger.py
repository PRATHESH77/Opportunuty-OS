"""Execution step logger and internal notification dispatcher."""
from datetime import datetime, timezone

from sqlalchemy import select

from app.models import AuditLog, Notification


def utcnow_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class ExecutionLogger:
    def __init__(self, initial_steps: list[dict] | None = None):
        self.steps: list[dict] = list(initial_steps or [])

    def step(self, name: str, status: str = "done", detail: str = "", **extra) -> dict:
        entry = {
            "name": name,
            "status": status,
            "detail": detail[:500] if detail else "",
            "at": utcnow_naive().isoformat(),
            **extra,
        }
        self.steps.append(entry)
        return entry


class NotificationDispatcher:
    @staticmethod
    def dispatch(
        db,
        business_id: str,
        title: str,
        body: str,
        kind: str = "info",
        link: str = "/app/automation",
        user_id: str | None = None,
        dedupe_unread: bool = False,
    ) -> Notification | None:
        if dedupe_unread:
            existing = db.execute(
                select(Notification).where(
                    Notification.business_id == business_id,
                    Notification.title == title[:200],
                    Notification.read.is_(False),
                )
            ).scalars().first()
            if existing:
                return None

        note = Notification(
            business_id=business_id,
            user_id=user_id,
            title=title[:200],
            body=body[:2000],
            kind=kind[:40],
            read=False,
            link=link[:300],
        )
        db.add(note)
        return note

    @staticmethod
    def audit(
        db,
        business_id: str,
        action: str,
        entity: str,
        entity_id: str = "",
        actor_name: str = "System",
        user_id: str | None = None,
        meta: dict | None = None,
    ) -> AuditLog:
        entry = AuditLog(
            business_id=business_id,
            user_id=user_id,
            actor_name=actor_name[:160],
            action=action[:120],
            entity=entity[:80],
            entity_id=entity_id[:36],
            meta=meta or {},
        )
        db.add(entry)
        return entry
