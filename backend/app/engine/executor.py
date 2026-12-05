"""WorkflowExecutor and AutomationEngine for native execution."""
import time

from sqlalchemy import select

from app.engine.actions import ActionRegistry, ActionValidationError, UnknownActionError
from app.engine.approvals import ApprovalError
from app.engine.logger import ExecutionLogger, NotificationDispatcher, utcnow_naive
from app.engine.queue import JobQueue
from app.engine.retry import RetryManager
from app.engine.scheduler import compute_next_run
from app.models import AutomationJob, Business, Workflow, WorkflowRun


def migrate_legacy_workflows(db) -> int:
    """Safely migrate any legacy n8n workflows to native execution."""
    legacy = db.execute(select(Workflow).where(Workflow.executor == "n8n")).scalars().all()
    migrated = 0
    for wf in legacy:
        actions = wf.actions or []
        unsupported = [a.get("type", "") for a in actions if not ActionRegistry.has_action(a.get("type", ""))]
        wf.executor = "native"
        if unsupported:
            wf.requires_review = True
            if wf.status == "active":
                wf.status = "paused"
        migrated += 1
    if migrated:
        db.commit()
    return migrated


class WorkflowExecutor:
    @staticmethod
    def execute_workflow(
        db,
        business: Business,
        workflow: Workflow,
        *,
        trigger: str = "manual",
        user_name: str = "",
        job_id: str | None = None,
    ) -> WorkflowRun:
        if workflow.requires_review:
            raise ValueError(
                f"Workflow '{workflow.name}' contains unsupported legacy actions and is marked for review."
            )

        started = time.time()
        started_at = utcnow_naive()
        run = WorkflowRun(
            business_id=business.id,
            workflow_id=workflow.id,
            job_id=job_id,
            trigger=trigger,
            status="running",
            started_at=started_at,
            executor="native",
            log=[],
        )
        db.add(run)
        db.commit()

        ex_log = ExecutionLogger()
        ex_log.step("Start native workflow", detail=workflow.name)
        summaries: list[str] = []

        try:
            actions = workflow.actions or []
            if not actions:
                raise ActionValidationError("Workflow has no actions configured.")
            for action in actions:
                kind = (action.get("type") or "").strip()
                ex_log.step(f"Run action: {kind or 'unknown'}", status="running")
                result = ActionRegistry.execute(
                    db,
                    business,
                    kind,
                    action,
                    actor_name=workflow.assignee_name or user_name or "Native Engine",
                )
                summaries.append(f"{kind}: {result}")
                ex_log.step(f"Completed: {kind}", status="done", detail=str(result)[:260])

            run.status = "completed"
            run.result_summary = "; ".join(summaries)[:1000]
            ex_log.step("Workflow completed", detail=f"{len(actions)} action(s) executed natively")
        except (UnknownActionError, ActionValidationError, ApprovalError, Exception) as exc:  # noqa: BLE001
            db.rollback()
            run = db.get(WorkflowRun, run.id) or run
            run.status = "failed"
            run.error = str(exc)[:500]
            ex_log.step("Workflow failed", status="failed", detail=str(exc)[:300])
            try:
                db.commit()
            except Exception:  # noqa: BLE001
                db.rollback()

        finished_at = utcnow_naive()
        run.completed_at = finished_at
        run.duration_ms = int((time.time() - started) * 1000)
        run.log = ex_log.steps
        workflow.last_run_at = finished_at
        if workflow.trigger == "schedule" and workflow.schedule:
            workflow.next_run_at = compute_next_run(workflow.schedule, workflow.timezone or "Asia/Kolkata", now_utc=finished_at)
        workflow.run_count = (workflow.run_count or 0) + 1
        if run.status == "failed" and workflow.status == "active":
            workflow.status = "failed"

        NotificationDispatcher.audit(
            db,
            business_id=business.id,
            action=f"workflow.{run.status}",
            entity="workflow",
            entity_id=workflow.id,
            actor_name=user_name or "Native Engine",
            meta={"executor": "native", "run_id": run.id, "job_id": job_id},
        )
        db.commit()
        return run


class AutomationEngine:
    @staticmethod
    def enqueue_workflow(
        db,
        business: Business,
        workflow: Workflow,
        *,
        trigger: str = "manual",
        user_name: str = "",
        priority: int = 5,
        scheduled_at=None,
        idempotency_key: str = "",
    ) -> tuple[AutomationJob, bool]:
        return JobQueue.enqueue(
            db,
            business_id=business.id,
            workflow_id=workflow.id,
            job_type="workflow_run",
            name=workflow.name,
            payload={"workflow_id": workflow.id, "trigger": trigger, "user_name": user_name},
            priority=priority,
            scheduled_at=scheduled_at,
            idempotency_key=idempotency_key,
        )

    @staticmethod
    def enqueue_action(
        db,
        *,
        business_id: str,
        action_type: str,
        params: dict | None = None,
        name: str = "",
        priority: int = 5,
        scheduled_at=None,
        max_attempts: int = 3,
        idempotency_key: str = "",
    ) -> tuple[AutomationJob, bool]:
        return JobQueue.enqueue(
            db,
            business_id=business_id,
            job_type="action",
            name=name or action_type,
            payload={"action_type": action_type, "params": params or {}},
            priority=priority,
            scheduled_at=scheduled_at,
            max_attempts=max_attempts,
            idempotency_key=idempotency_key,
        )

    @staticmethod
    def process_job(db, job: AutomationJob, retry_manager: RetryManager | None = None) -> AutomationJob:
        rm = retry_manager or RetryManager()
        business = db.get(Business, job.business_id)
        if not business:
            job.status = "failed"
            job.last_error = "Workspace business not found."
            job.completed_at = utcnow_naive()
            job.locked_until = None
            job.locked_by = ""
            db.commit()
            return job

        try:
            payload = job.payload or {}
            if job.job_type in ("workflow_run", "workflow.run", "scheduled_workflow"):
                wf_id = job.workflow_id or payload.get("workflow_id")
                wf = db.get(Workflow, wf_id) if wf_id else None
                if not wf or wf.business_id != business.id:
                    raise ValueError("Workflow not found in this workspace.")
                job.current_step = f"Executing workflow: {wf.name}"
                db.commit()
                run = WorkflowExecutor.execute_workflow(
                    db,
                    business,
                    wf,
                    trigger=payload.get("trigger", "schedule" if job.job_type == "scheduled_workflow" else "manual"),
                    user_name=payload.get("user_name", "Worker"),
                    job_id=job.id,
                )
                if run.status != "completed":
                    raise RuntimeError(run.error or "Workflow execution failed.")
                job.result = {"workflow_run_id": run.id, "summary": run.result_summary}
            elif job.job_type == "action" or job.job_type.startswith("action."):
                if job.job_type == "action":
                    action_type = payload.get("action_type", "")
                    action_params = payload.get("params") or {}
                else:
                    action_type = job.job_type.removeprefix("action.")
                    action_params = payload.get("params") if isinstance(payload.get("params"), dict) else payload
                job.current_step = f"Executing action: {action_type}"
                db.commit()
                res = ActionRegistry.execute(
                    db, business, action_type, action_params, actor_name="Worker"
                )
                job.result = res
            else:
                raise UnknownActionError(f"Unknown job_type '{job.job_type}'.")

            job.status = "completed"
            job.current_step = "Completed"
            job.completed_at = utcnow_naive()
            job.locked_until = None
            job.locked_by = ""
            job.last_error = ""
            db.commit()
            return job
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            job = db.get(AutomationJob, job.id) or job
            job.last_error = str(exc)[:500]
            job.locked_until = None
            job.locked_by = ""
            if rm.should_retry(job.attempts or 1, job.max_attempts or 3, exc):
                next_at = rm.next_retry_at(job.attempts or 1)
                job.status = "retrying"
                job.scheduled_at = next_at
                job.current_step = f"Scheduled retry #{(job.attempts or 1) + 1} at {next_at.isoformat()}"
            else:
                job.status = "failed"
                job.current_step = "Failed"
                job.completed_at = utcnow_naive()
                NotificationDispatcher.dispatch(
                    db,
                    business_id=job.business_id,
                    title=f"Automation job failed: {job.name[:120]}",
                    body=job.last_error,
                    kind="error",
                    link="/app/automation",
                )
            db.commit()
            return job
