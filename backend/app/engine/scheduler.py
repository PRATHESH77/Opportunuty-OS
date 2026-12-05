"""Timezone-aware recurring job scheduler."""
import re
from datetime import datetime, timedelta, timezone as dt_timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select

from app.engine.logger import utcnow_naive
from app.engine.queue import JobQueue
from app.models import Workflow

_WEEKDAYS = {
    "mon": 0, "monday": 0,
    "tue": 1, "tuesday": 1,
    "wed": 2, "wednesday": 2,
    "thu": 3, "thursday": 3,
    "fri": 4, "friday": 4,
    "sat": 5, "saturday": 5,
    "sun": 6, "sunday": 6,
}


def get_tz(tz_name: str | None):
    name = (tz_name or "Asia/Kolkata").strip() or "UTC"
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        if name in ("Asia/Kolkata", "IST"):
            return dt_timezone(timedelta(hours=5, minutes=30))
        return dt_timezone.utc


def compute_next_run(
    schedule: str,
    tz_name: str = "Asia/Kolkata",
    now_utc: datetime | None = None,
    *,
    timezone: str | None = None,
) -> datetime | None:
    """Compute the next scheduled UTC naive datetime for human-readable or compact schedules."""
    if not schedule or not schedule.strip():
        return None
    s = schedule.strip().lower()
    tz = get_tz(timezone or tz_name)
    ref_utc = (now_utc or utcnow_naive()).replace(tzinfo=dt_timezone.utc)
    local_now = ref_utc.astimezone(tz)

    # Interval patterns: "every 15 minutes", "every_15m", "every 2 hours"
    m_min = re.search(r"(?:every[_\s]+)(\d+)\s*(?:m|min|mins|minute|minutes)\b", s)
    if m_min:
        mins = max(1, int(m_min.group(1)))
        return (ref_utc + timedelta(minutes=mins)).replace(tzinfo=None)

    m_hr = re.search(r"(?:every[_\s]+)(\d+)\s*(?:h|hr|hrs|hour|hours)\b", s)
    if m_hr:
        hrs = max(1, int(m_hr.group(1)))
        return (ref_utc + timedelta(hours=hrs)).replace(tzinfo=None)

    # Time of day extraction: "09:00", "at 09:30"
    m_time = re.search(r"\b(\d{1,2}):(\d{2})\b", s)
    hour, minute = (int(m_time.group(1)), int(m_time.group(2))) if m_time else (9, 0)
    hour = min(23, max(0, hour))
    minute = min(59, max(0, minute))

    # Weekly on specific weekday
    for day_name, wd in _WEEKDAYS.items():
        if day_name in s:
            days_ahead = (wd - local_now.weekday()) % 7
            candidate = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0) + timedelta(days=days_ahead)
            if candidate <= local_now:
                candidate += timedelta(days=7)
            return candidate.astimezone(dt_timezone.utc).replace(tzinfo=None)

    # Weekdays
    if "weekday" in s:
        candidate = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if candidate <= local_now:
            candidate += timedelta(days=1)
        while candidate.weekday() >= 5:
            candidate += timedelta(days=1)
        return candidate.astimezone(dt_timezone.utc).replace(tzinfo=None)

    # Weekly generic
    if "week" in s:
        candidate = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0) + timedelta(days=7)
        return candidate.astimezone(dt_timezone.utc).replace(tzinfo=None)

    # Daily / "every day" / "daily@09:00"
    if "day" in s or "daily" in s or "morning" in s or m_time:
        candidate = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if candidate <= local_now:
            candidate += timedelta(days=1)
        return candidate.astimezone(dt_timezone.utc).replace(tzinfo=None)

    return (ref_utc + timedelta(days=1)).replace(tzinfo=None)


class JobScheduler:
    @staticmethod
    def enqueue_due_workflows(db, now_utc: datetime | None = None) -> list[str]:
        now = now_utc or utcnow_naive()
        workflows = db.execute(
            select(Workflow).where(
                Workflow.status == "active",
                Workflow.trigger == "schedule",
                Workflow.requires_review.is_(False),
            )
        ).scalars().all()

        enqueued_ids: list[str] = []
        for wf in workflows:
            if not wf.schedule:
                continue
            due_at = wf.next_run_at
            if due_at is None:
                # Initialize next_run_at on first scheduler sweep without firing retroactively unless due
                wf.next_run_at = compute_next_run(wf.schedule, wf.timezone or "Asia/Kolkata", now_utc=now)
                continue
            if due_at > now:
                continue

            slot = due_at.strftime("%Y%m%d%H%M")
            idem_key = f"sched:{wf.id}:{slot}"
            job, created = JobQueue.enqueue(
                db,
                business_id=wf.business_id,
                workflow_id=wf.id,
                job_type="scheduled_workflow",
                name=f"Scheduled: {wf.name}",
                payload={"workflow_id": wf.id, "trigger": "schedule", "slot": slot},
                priority=4,
                scheduled_at=now,
                idempotency_key=idem_key,
            )
            wf.next_run_at = compute_next_run(wf.schedule, wf.timezone or "Asia/Kolkata", now_utc=now)
            if created:
                enqueued_ids.append(job.id)
        db.commit()
        return enqueued_ids
