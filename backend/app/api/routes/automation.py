from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_workspace
from app.api.serialize import (
    approval_out,
    automation_job_out,
    iso,
    workflow_out,
    workflow_run_out,
)
from app.core.permissions import require_min_role
from app.database.database import get_db
from app.engine.actions import ActionRegistry, ActionValidationError, UnknownActionError
from app.engine.approvals import ApprovalError, ApprovalManager
from app.engine.executor import AutomationEngine
from app.engine.queue import JobQueue
from app.engine.scheduler import JobScheduler, compute_next_run
from app.models import ApprovalRequest, AutomationJob, Workflow, WorkflowRun
from app.schemas.workflow import (
    ApprovalDecisionIn,
    ApprovalRequestIn,
    AutomationJobIn,
    WorkflowIn,
    WorkflowUpdateIn,
)
from app.services.workflow_service import run_workflow

router = APIRouter(prefix="/automation", tags=["automation"])

EXECUTORS = ("native", "local")
WORKFLOW_STATUSES = ("draft", "active", "paused", "failed", "completed", "needs_review")

TEMPLATES = [
    {
        "name": "Daily Opportunity Discovery Pipeline",
        "description": "Read the business profile, discover new tenders via Olostep, qualify matches, flag high-fit opportunities and notify the BD owner.",
        "trigger": "schedule",
        "schedule": "Every day at 08:00",
        "timezone": "Asia/Kolkata",
        "actions": [
            {"type": "discover_tenders", "limit": 6},
            {"type": "qualify_opportunity"},
            {"type": "notify_dashboard", "title": "Daily Procurement Discovery Complete", "message": "New tender opportunities have been discovered and scored against your business profile."},
        ],
    },
    {
        "name": "B2B Lead Generation Pipeline",
        "description": "Search target industries via Crustdata, enrich matching companies, evaluate suitability and queue lead follow-up tasks.",
        "trigger": "schedule",
        "schedule": "Every day at 08:30",
        "timezone": "Asia/Kolkata",
        "actions": [
            {"type": "discover_b2b_companies", "limit": 6},
            {"type": "create_follow_up_task", "days": 2, "title": "Review newly enriched B2B buyer accounts"},
        ],
    },
    {
        "name": "Deadline & Missing Document Monitor",
        "description": "Scan active opportunities closing within 10 days, detect missing mandatory documents or certifications and create review tasks.",
        "trigger": "schedule",
        "schedule": "Every day at 09:00",
        "timezone": "Asia/Kolkata",
        "actions": [
            {"type": "scan_deadlines", "days": 10},
            {"type": "identify_missing_requirements"},
        ],
    },
    {
        "name": "Proposal Preparation Pipeline",
        "description": "Prepare a customized proposal draft when an opportunity reaches strong qualification, create a review task and request human approval.",
        "trigger": "event",
        "schedule": "When high-fit opportunity is qualified",
        "timezone": "Asia/Kolkata",
        "actions": [
            {"type": "qualify_opportunity"},
            {"type": "proposal_approval"},
        ],
    },
    {
        "name": "CRM Follow-Up Engine",
        "description": "Monitor overdue or due lead follow-ups every weekday morning, create reminder tasks and dispatch notifications.",
        "trigger": "schedule",
        "schedule": "Weekdays at 09:30",
        "timezone": "Asia/Kolkata",
        "actions": [
            {"type": "create_follow_up_task", "days": 2},
            {"type": "update_opportunity_statuses"},
        ],
    },
    {
        "name": "Weekly Business Development Report",
        "description": "Compile a factual summary of opportunities, leads, proposals, qualification gaps and upcoming deadlines every Monday.",
        "trigger": "schedule",
        "schedule": "Every week on Monday",
        "timezone": "Asia/Kolkata",
        "actions": [
            {"type": "generate_weekly_bd_report"},
        ],
    },
]


def _normalize_executor(value: str | None) -> str:
    raw = (value or "native").strip().lower()
    if raw not in EXECUTORS:
        raise HTTPException(status_code=422, detail="Executor must be 'native'.")
    return "native"


def _validate_actions(actions: list[dict] | None):
    for action in actions or []:
        kind = (action or {}).get("type", "")
        if not ActionRegistry.has_action(kind):
            raise HTTPException(
                status_code=422,
                detail=f"Unsupported workflow action '{kind}'.",
            )


def _automation_summary(db: Session, business_id: str) -> dict:
    workflows = db.execute(
        select(Workflow).where(Workflow.business_id == business_id)
    ).scalars().all()
    jobs = db.execute(
        select(AutomationJob).where(AutomationJob.business_id == business_id)
    ).scalars().all()
    approvals = db.execute(
        select(ApprovalRequest).where(
            ApprovalRequest.business_id == business_id,
            ApprovalRequest.status == "pending",
        )
    ).scalars().all()
    scheduled_times = [w.next_run_at for w in workflows if w.status == "active" and w.next_run_at]
    next_run = min(scheduled_times) if scheduled_times else None
    return {
        "active_workflows": len([w for w in workflows if w.status == "active"]),
        "total_workflows": len(workflows),
        "queued_jobs": len([j for j in jobs if j.status in ("queued", "retrying")]),
        "running_jobs": len([j for j in jobs if j.status == "running"]),
        "completed_jobs": len([j for j in jobs if j.status == "completed"]),
        "failed_jobs": len([j for j in jobs if j.status == "failed"]),
        "pending_approvals": len(approvals),
        "next_scheduled_run": iso(next_run),
    }


@router.get("/actions")
def list_supported_actions(workspace=Depends(get_workspace)):
    return {"items": ActionRegistry.supported_actions()}


@router.get("/summary")
def automation_summary(workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    return _automation_summary(db, business.id)


@router.get("/workflows")
def list_workflows(workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    rows = db.execute(
        select(Workflow).where(Workflow.business_id == business.id).order_by(Workflow.created_at.desc())
    ).scalars().all()
    return {
        "items": [workflow_out(w) for w in rows],
        "templates": TEMPLATES,
        "actions": ActionRegistry.supported_actions(),
        "summary": _automation_summary(db, business.id),
    }


@router.post("/workflows", status_code=201)
def create_workflow(payload: WorkflowIn, workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    _normalize_executor(payload.executor)
    if payload.status not in WORKFLOW_STATUSES:
        raise HTTPException(status_code=422, detail="Invalid workflow status.")
    _validate_actions(payload.actions)

    data = payload.model_dump()
    data["executor"] = "native"
    workflow = Workflow(business_id=business.id, **data)
    if workflow.trigger == "schedule" and workflow.schedule:
        workflow.next_run_at = compute_next_run(workflow.schedule, timezone=workflow.timezone)
    db.add(workflow)
    db.commit()
    return workflow_out(workflow)


def _apply_workflow_update(
    db: Session,
    business_id: str,
    workflow_id: str,
    payload: WorkflowUpdateIn,
) -> dict:
    workflow = db.get(Workflow, workflow_id)
    if not workflow or workflow.business_id != business_id:
        raise HTTPException(status_code=404, detail="Workflow not found.")
    data = payload.model_dump(exclude_unset=True)
    if data.get("status") and data["status"] not in WORKFLOW_STATUSES:
        raise HTTPException(status_code=422, detail="Invalid workflow status.")
    if "executor" in data and data["executor"] is not None:
        data["executor"] = _normalize_executor(data["executor"])
    if "actions" in data and data["actions"] is not None:
        _validate_actions(data["actions"])

    for key, value in data.items():
        if value is not None:
            setattr(workflow, key, value)

    if workflow.trigger == "schedule" and workflow.schedule:
        workflow.next_run_at = compute_next_run(workflow.schedule, timezone=workflow.timezone)
    elif workflow.trigger != "schedule":
        workflow.next_run_at = None

    db.commit()
    return workflow_out(workflow)


@router.put("/workflows/{workflow_id}")
def update_workflow(workflow_id: str, payload: WorkflowUpdateIn, workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    return _apply_workflow_update(db, business.id, workflow_id, payload)


@router.patch("/workflows/{workflow_id}")
def patch_workflow(workflow_id: str, payload: WorkflowUpdateIn, workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    return _apply_workflow_update(db, business.id, workflow_id, payload)


@router.delete("/workflows/{workflow_id}")
def delete_workflow(workflow_id: str, workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    workflow = db.get(Workflow, workflow_id)
    if not workflow or workflow.business_id != business.id:
        raise HTTPException(status_code=404, detail="Workflow not found.")
    db.delete(workflow)
    db.commit()
    return {"detail": "Workflow deleted."}


@router.post("/workflows/{workflow_id}/run")
def trigger_workflow(
    workflow_id: str,
    enqueue: bool = False,
    workspace=Depends(get_workspace),
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    business, _ = workspace
    workflow = db.get(Workflow, workflow_id)
    if not workflow or workflow.business_id != business.id:
        raise HTTPException(status_code=404, detail="Workflow not found.")
    if workflow.status == "paused":
        raise HTTPException(status_code=400, detail="Resume this workflow before running it.")
    if enqueue:
        job, created = AutomationEngine.enqueue_workflow(
            db,
            business,
            workflow,
            trigger="manual",
            user_name=user.full_name,
        )
        return {"queued": True, "created": created, "job": automation_job_out(job)}
    run = run_workflow(db, business, workflow, trigger="manual", user_name=user.full_name)
    return workflow_run_out(run)


@router.post("/runs/{run_id}/retry")
def retry_workflow_run(run_id: str, workspace=Depends(get_workspace), db: Session = Depends(get_db), user=Depends(get_current_user)):
    business, _ = workspace
    prev = db.get(WorkflowRun, run_id)
    if not prev or prev.business_id != business.id:
        raise HTTPException(status_code=404, detail="Workflow run not found.")
    workflow = db.get(Workflow, prev.workflow_id)
    if not workflow or workflow.business_id != business.id:
        raise HTTPException(status_code=404, detail="Associated workflow no longer exists.")
    run = run_workflow(db, business, workflow, trigger="retry", user_name=user.full_name)
    return workflow_run_out(run)


def _serialized_executions(db: Session, business_id: str, limit: int = 40) -> list[dict]:
    rows = db.execute(
        select(WorkflowRun)
        .where(WorkflowRun.business_id == business_id)
        .order_by(WorkflowRun.created_at.desc())
        .limit(min(limit, 100))
    ).scalars().all()
    workflows = {
        w.id: w.name
        for w in db.execute(select(Workflow).where(Workflow.business_id == business_id)).scalars().all()
    }
    items = []
    for r in rows:
        item = workflow_run_out(r)
        item["workflow_name"] = workflows.get(r.workflow_id, "Workflow")
        items.append(item)
    return items


@router.get("/runs")
def list_runs(limit: int = 40, workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    return {"items": _serialized_executions(db, business.id, limit=limit)}


@router.get("/executions")
def list_executions(limit: int = 40, workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    return {"items": _serialized_executions(db, business.id, limit=limit)}


@router.get("/executions/{execution_id}")
def get_execution(execution_id: str, workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    run = db.get(WorkflowRun, execution_id)
    if not run or run.business_id != business.id:
        raise HTTPException(status_code=404, detail="Workflow execution not found.")
    wf = db.get(Workflow, run.workflow_id) if run.workflow_id else None
    item = workflow_run_out(run)
    item["workflow_name"] = wf.name if wf else "Workflow"
    return item


# ---------------------------------------------------------------------------
# Background Job Queue endpoints
# ---------------------------------------------------------------------------

@router.get("/jobs")
def list_jobs(
    status_filter: str = "",
    limit: int = 50,
    workspace=Depends(get_workspace),
    db: Session = Depends(get_db),
):
    business, _ = workspace
    stmt = select(AutomationJob).where(AutomationJob.business_id == business.id)
    if status_filter:
        stmt = stmt.where(AutomationJob.status == status_filter)
    rows = db.execute(
        stmt.order_by(AutomationJob.created_at.desc()).limit(min(limit, 100))
    ).scalars().all()
    return {
        "items": [automation_job_out(j) for j in rows],
        "summary": _automation_summary(db, business.id),
    }


@router.post("/jobs", status_code=201)
def create_job(
    payload: AutomationJobIn,
    workspace=Depends(get_workspace),
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    business, _ = workspace
    if payload.job_type == "workflow.run":
        if not payload.workflow_id:
            raise HTTPException(status_code=422, detail="workflow_id is required for workflow.run jobs.")
        wf = db.get(Workflow, payload.workflow_id)
        if not wf or wf.business_id != business.id:
            raise HTTPException(status_code=404, detail="Workflow not found.")
        job, created = AutomationEngine.enqueue_workflow(
            db,
            business,
            wf,
            trigger="manual",
            user_name=user.full_name,
            priority=payload.priority,
            scheduled_at=payload.scheduled_at,
            idempotency_key=payload.idempotency_key,
        )
        return {"job": automation_job_out(job), "created": created}

    action_name = payload.job_type.removeprefix("action.")
    if not ActionRegistry.has_action(action_name):
        raise HTTPException(status_code=422, detail=f"Unsupported job action '{payload.job_type}'.")
    job, created = AutomationEngine.enqueue_action(
        db,
        business_id=business.id,
        action_type=action_name,
        params=payload.payload,
        name=payload.name or action_name,
        priority=payload.priority,
        scheduled_at=payload.scheduled_at,
        max_attempts=payload.max_attempts,
        idempotency_key=payload.idempotency_key,
    )
    return {"job": automation_job_out(job), "created": created}


@router.get("/jobs/{job_id}")
def get_job(job_id: str, workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    job = db.get(AutomationJob, job_id)
    if not job or job.business_id != business.id:
        raise HTTPException(status_code=404, detail="Automation job not found.")
    return automation_job_out(job)


@router.post("/jobs/{job_id}/cancel")
def cancel_job(
    job_id: str,
    workspace=Depends(get_workspace),
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    business, _ = workspace
    try:
        job = JobQueue.cancel_job(db, business.id, job_id, actor_name=user.full_name)
    except ValueError as exc:
        msg = str(exc)
        raise HTTPException(status_code=404 if "not found" in msg.lower() else 400, detail=msg) from exc
    return automation_job_out(job)


@router.post("/jobs/{job_id}/retry")
def retry_job(
    job_id: str,
    workspace=Depends(get_workspace),
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    business, _ = workspace
    try:
        job = JobQueue.retry_job(db, business.id, job_id, actor_name=user.full_name)
    except ValueError as exc:
        msg = str(exc)
        raise HTTPException(status_code=404 if "not found" in msg.lower() else 400, detail=msg) from exc
    return automation_job_out(job)


# ---------------------------------------------------------------------------
# Approval Centre endpoints
# ---------------------------------------------------------------------------

@router.get("/approvals")
def list_approvals(
    status_filter: str = "",
    limit: int = 50,
    workspace=Depends(get_workspace),
    db: Session = Depends(get_db),
):
    business, _ = workspace
    stmt = select(ApprovalRequest).where(ApprovalRequest.business_id == business.id)
    if status_filter:
        stmt = stmt.where(ApprovalRequest.status == status_filter)
    rows = db.execute(
        stmt.order_by(ApprovalRequest.requested_at.desc()).limit(min(limit, 100))
    ).scalars().all()
    counts = {
        s: len([r for r in rows if r.status == s])
        for s in ("pending", "approved", "executed", "rejected", "expired")
    }
    return {
        "items": [approval_out(r) for r in rows],
        "counts": counts,
    }


@router.post("/approvals", status_code=201)
def create_approval_request(
    payload: ApprovalRequestIn,
    workspace=Depends(get_workspace),
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    business, _ = workspace
    req = ApprovalManager.request_approval(
        db,
        business_id=business.id,
        action_type=payload.action_type,
        title=payload.title,
        reason=payload.reason,
        related_entity_type=payload.related_entity_type,
        related_entity_id=payload.related_entity_id,
        proposed_payload=payload.proposed_payload,
        evidence_links=payload.evidence_links,
        risks=payload.risks,
        requested_by=user.full_name,
        expires_hours=payload.expires_hours,
    )
    return approval_out(req)


@router.post("/approvals/{approval_id}/approve")
def approve_request(
    approval_id: str,
    payload: ApprovalDecisionIn,
    workspace=Depends(get_workspace),
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    business, role = workspace
    require_min_role(role, "manager")
    try:
        req, result = ApprovalManager.approve(
            db,
            business_id=business.id,
            approval_id=approval_id,
            reviewer_name=user.full_name,
            comment=payload.comment,
            execute_now=payload.execute_now,
        )
    except ApprovalError as exc:
        msg = str(exc)
        raise HTTPException(status_code=404 if "not found" in msg.lower() else 400, detail=msg) from exc
    return {"approval": approval_out(req), "execution_result": result}


@router.post("/approvals/{approval_id}/reject")
def reject_request(
    approval_id: str,
    payload: ApprovalDecisionIn,
    workspace=Depends(get_workspace),
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    business, role = workspace
    require_min_role(role, "manager")
    try:
        req = ApprovalManager.reject(
            db,
            business_id=business.id,
            approval_id=approval_id,
            reviewer_name=user.full_name,
            comment=payload.comment,
        )
    except ApprovalError as exc:
        msg = str(exc)
        raise HTTPException(status_code=404 if "not found" in msg.lower() else 400, detail=msg) from exc
    return {"approval": approval_out(req)}


@router.post("/scheduler/tick")
def run_scheduler_tick(workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, role = workspace
    require_min_role(role, "manager")
    recovered = JobQueue.recover_expired_leases(db)
    enqueued_ids = JobScheduler.enqueue_due_workflows(db)
    return {"recovered_leases": recovered, "enqueued_jobs": enqueued_ids}
