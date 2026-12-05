"""Native workflow execution service delegating to the autonomous execution engine.

Never sends external emails, submits tenders, or makes commercial commitments
without explicit human authorisation through the Approval Centre.
"""
from datetime import datetime

from sqlalchemy.orm import Session

from app.engine.executor import AutomationEngine, WorkflowExecutor
from app.engine.scheduler import compute_next_run
from app.models import AutomationJob, Business, Workflow, WorkflowRun


def _compute_next_run(schedule: str, timezone: str = "Asia/Kolkata") -> datetime | None:
    return compute_next_run(schedule, timezone=timezone)


def run_workflow(
    db: Session,
    business: Business,
    workflow: Workflow,
    trigger: str = "manual",
    user_name: str = "",
) -> WorkflowRun:
    """Execute a workflow immediately using the native autonomous execution engine."""
    return WorkflowExecutor.execute_workflow(
        db,
        business,
        workflow,
        trigger=trigger,
        user_name=user_name,
    )


def enqueue_workflow(
    db: Session,
    business: Business,
    workflow: Workflow,
    *,
    trigger: str = "manual",
    user_name: str = "",
    priority: int = 5,
    scheduled_at: datetime | None = None,
    idempotency_key: str = "",
) -> tuple[AutomationJob, bool]:
    """Queue a workflow for asynchronous execution by the native worker."""
    return AutomationEngine.enqueue_workflow(
        db,
        business,
        workflow,
        trigger=trigger,
        user_name=user_name,
        priority=priority,
        scheduled_at=scheduled_at,
        idempotency_key=idempotency_key,
    )
