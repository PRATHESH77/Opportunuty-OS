"""Database-backed job queue with atomic locking, idempotency and crash lease recovery."""
from datetime import datetime, timedelta

from sqlalchemy import select, update

from app.engine.logger import NotificationDispatcher, utcnow_naive
from app.models import AutomationJob


class JobQueue:
    @staticmethod
    def enqueue(
        db,
        *,
        business_id: str,
        job_type: str,
        payload: dict | None = None,
        workflow_id: str | None = None,
        name: str = "",
        priority: int = 5,
        scheduled_at: datetime | None = None,
        max_attempts: int = 3,
        idempotency_key: str = "",
    ) -> tuple[AutomationJob, bool]:
        """Enqueue a job. Returns (job, created_new)."""
        if idempotency_key:
            existing = db.execute(
                select(AutomationJob).where(
                    AutomationJob.business_id == business_id,
                    AutomationJob.idempotency_key == idempotency_key[:160],
                    AutomationJob.status.in_(["queued", "retrying", "running", "completed", "awaiting_approval"]),
                )
            ).scalars().first()
            if existing:
                return existing, False

        now = utcnow_naive()
        job = AutomationJob(
            business_id=business_id,
            workflow_id=workflow_id,
            job_type=job_type[:80],
            name=(name or job_type)[:200],
            payload=dict(payload or {}),
            status="queued",
            priority=max(1, min(int(priority), 10)),
            scheduled_at=scheduled_at or now,
            attempts=0,
            max_attempts=max(1, min(int(max_attempts), 10)),
            idempotency_key=idempotency_key[:160],
        )
        db.add(job)
        db.commit()
        return job, True

    @staticmethod
    def recover_expired_leases(db, now: datetime | None = None) -> int:
        ref = now or utcnow_naive()
        expired = db.execute(
            select(AutomationJob).where(
                AutomationJob.status == "running",
                AutomationJob.locked_until.is_not(None),
                AutomationJob.locked_until < ref,
            )
        ).scalars().all()
        recovered = 0
        for job in expired:
            if (job.attempts or 0) >= (job.max_attempts or 3):
                job.status = "failed"
                job.last_error = (job.last_error or "Worker lease expired after max attempts.")[:500]
                job.completed_at = ref
            else:
                job.status = "queued"
                job.scheduled_at = ref
                job.last_error = "Recovered from expired worker lease."
            job.locked_until = None
            job.locked_by = ""
            recovered += 1
        if recovered:
            db.commit()
        return recovered

    @staticmethod
    def claim_next_job(db, worker_id: str = "worker-1", lease_seconds: int = 120) -> AutomationJob | None:
        now = utcnow_naive()
        JobQueue.recover_expired_leases(db, now=now)

        dialect = db.bind.dialect.name if db.bind else "sqlite"
        stmt = (
            select(AutomationJob)
            .where(
                AutomationJob.status.in_(["queued", "retrying"]),
                AutomationJob.scheduled_at <= now,
            )
            .order_by(AutomationJob.priority.asc(), AutomationJob.scheduled_at.asc(), AutomationJob.created_at.asc())
            .limit(1)
        )
        if dialect == "postgresql":
            stmt = stmt.with_for_update(skip_locked=True)

        candidate = db.execute(stmt).scalars().first()
        if not candidate:
            return None

        lease_until = now + timedelta(seconds=max(10, lease_seconds))
        res = db.execute(
            update(AutomationJob)
            .where(
                AutomationJob.id == candidate.id,
                AutomationJob.status.in_(["queued", "retrying"]),
            )
            .values(
                status="running",
                started_at=now,
                locked_until=lease_until,
                locked_by=worker_id[:120],
                attempts=(candidate.attempts or 0) + 1,
                current_step="Claimed by worker",
            )
        )
        db.commit()
        if res.rowcount != 1:
            return None
        db.expire_all()
        return db.get(AutomationJob, candidate.id)

    @staticmethod
    def cancel_job(db, business_id: str, job_id: str, actor_name: str = "User") -> AutomationJob:
        job = db.get(AutomationJob, job_id)
        if not job or job.business_id != business_id:
            raise ValueError("Automation job not found.")
        if job.status not in ("queued", "retrying", "awaiting_approval"):
            raise ValueError(f"Only queued, retrying or awaiting_approval jobs can be cancelled (current: {job.status}).")
        job.status = "cancelled"
        job.completed_at = utcnow_naive()
        job.locked_until = None
        job.locked_by = ""
        NotificationDispatcher.audit(
            db, business_id, "job.cancelled", "automation_job", job.id, actor_name=actor_name
        )
        db.commit()
        return job

    @staticmethod
    def retry_job(db, business_id: str, job_id: str, actor_name: str = "User") -> AutomationJob:
        job = db.get(AutomationJob, job_id)
        if not job or job.business_id != business_id:
            raise ValueError("Automation job not found.")
        if job.status not in ("failed", "cancelled"):
            raise ValueError(f"Only failed or cancelled jobs can be retried (current: {job.status}).")
        if (job.attempts or 0) >= (job.max_attempts or 3):
            job.max_attempts = (job.attempts or 0) + 1
        job.status = "queued"
        job.scheduled_at = utcnow_naive()
        job.locked_until = None
        job.locked_by = ""
        job.last_error = ""
        job.completed_at = None
        NotificationDispatcher.audit(
            db, business_id, "job.retried", "automation_job", job.id, actor_name=actor_name
        )
        db.commit()
        return job
