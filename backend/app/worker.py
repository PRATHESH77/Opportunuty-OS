"""Standalone background worker for OpportunityOS Native Autonomous Execution Engine.

Run locally or as a separate deployment service sharing DATABASE_URL:
    python -m app.worker
"""
import argparse
import logging
import signal
import socket
import time

from app.core.config import settings
from app.core.logging import configure_logging
from app.database import models_loader  # noqa: F401
from app.database.base import Base
from app.database.database import SessionLocal, engine
from app.engine.executor import AutomationEngine, migrate_legacy_workflows
from app.engine.queue import JobQueue
from app.engine.scheduler import JobScheduler

configure_logging()
logger = logging.getLogger("opportunityos.worker")

_SHUTDOWN = False


def _handle_signal(signum, _frame):
    global _SHUTDOWN
    logger.info("Worker received signal %s; shutting down gracefully...", signum)
    _SHUTDOWN = True


def run_once(worker_id: str = "worker-1") -> dict:
    db = SessionLocal()
    try:
        scheduled = JobScheduler.enqueue_due_workflows(db)
        processed = 0
        while not _SHUTDOWN:
            job = JobQueue.claim_next_job(db, worker_id=worker_id)
            if not job:
                break
            AutomationEngine.process_job(db, job)
            processed += 1
        return {"scheduled": len(scheduled), "processed": processed}
    finally:
        db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="OpportunityOS Native Autonomous Execution Worker")
    parser.add_argument("--poll-interval", type=float, default=float(getattr(settings, "WORKER_POLL_INTERVAL", 5.0)))
    parser.add_argument("--once", action="store_true", help="Process currently due schedules and jobs, then exit.")
    parser.add_argument("--worker-id", default=f"{socket.gethostname()}-worker")
    args = parser.parse_args()

    signal.signal(signal.SIGINT, _handle_signal)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_signal)

    if settings.is_sqlite and settings.ENV.lower() != "production":
        Base.metadata.create_all(bind=engine)

    db = SessionLocal()
    try:
        migrated = migrate_legacy_workflows(db)
        if migrated:
            logger.info("Migrated %d legacy workflow(s) to native execution", migrated)
    finally:
        db.close()

    if args.once:
        summary = run_once(worker_id=args.worker_id)
        logger.info("Worker single-pass summary: %s", summary)
        return

    logger.info("Worker %s started (poll interval=%.1fs)", args.worker_id, args.poll_interval)
    while not _SHUTDOWN:
        try:
            summary = run_once(worker_id=args.worker_id)
            if summary["scheduled"] or summary["processed"]:
                logger.info("Cycle completed: %s", summary)
        except Exception:  # noqa: BLE001
            logger.exception("Worker cycle error")
        for _ in range(max(1, int(args.poll_interval * 2))):
            if _SHUTDOWN:
                break
            time.sleep(0.5)
    logger.info("Worker %s stopped cleanly.", args.worker_id)


if __name__ == "__main__":
    main()
