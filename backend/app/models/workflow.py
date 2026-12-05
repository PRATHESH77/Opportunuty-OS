from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, Integer, JSON, String, Text

from app.database.base import Base, TimestampMixin, UUIDMixin, WorkspaceMixin


class Workflow(Base, UUIDMixin, WorkspaceMixin, TimestampMixin):
    __tablename__ = "workflows"

    name = Column(String(200), nullable=False)
    description = Column(Text, default="")
    trigger = Column(String(60), default="manual")
    conditions = Column(JSON, default=list)
    actions = Column(JSON, default=list)
    schedule = Column(String(120), default="")
    timezone = Column(String(80), default="Asia/Kolkata")
    status = Column(String(30), default="draft", index=True)
    executor = Column(String(30), default="native")
    requires_review = Column(Boolean, default=False, nullable=False)
    assignee_name = Column(String(160), default="")
    next_run_at = Column(DateTime, nullable=True)
    last_run_at = Column(DateTime, nullable=True)
    run_count = Column(Integer, default=0)


class WorkflowRun(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "workflow_runs"

    business_id = Column(String(36), nullable=False, index=True)
    workflow_id = Column(String(36), nullable=False, index=True)
    job_id = Column(String(36), nullable=True, index=True)
    trigger = Column(String(60), default="manual")
    status = Column(String(30), default="running", index=True)
    started_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    duration_ms = Column(Integer, default=0)
    result_summary = Column(Text, default="")
    error = Column(Text, default="")
    log = Column(JSON, default=list)
    executor = Column(String(30), default="native")
    execution_id = Column(String(120), default="")


class AutomationJob(Base, UUIDMixin, WorkspaceMixin, TimestampMixin):
    __tablename__ = "automation_jobs"

    workflow_id = Column(String(36), nullable=True, index=True)
    job_type = Column(String(80), nullable=False, index=True)
    name = Column(String(200), default="")
    payload = Column(JSON, default=dict)
    status = Column(String(30), default="queued", index=True)
    priority = Column(Integer, default=5, index=True)
    scheduled_at = Column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), nullable=False, index=True)
    started_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    attempts = Column(Integer, default=0)
    max_attempts = Column(Integer, default=3)
    last_error = Column(Text, default="")
    current_step = Column(String(160), default="")
    result = Column(JSON, default=dict)
    idempotency_key = Column(String(160), default="", index=True)
    locked_until = Column(DateTime, nullable=True, index=True)
    locked_by = Column(String(120), default="")


class ApprovalRequest(Base, UUIDMixin, WorkspaceMixin, TimestampMixin):
    __tablename__ = "approval_requests"

    action_type = Column(String(80), nullable=False, index=True)
    title = Column(String(240), default="")
    reason = Column(Text, default="")
    related_entity_type = Column(String(60), default="")
    related_entity_id = Column(String(36), nullable=True, index=True)
    proposed_payload = Column(JSON, default=dict)
    payload_hash = Column(String(64), nullable=False)
    evidence_links = Column(JSON, default=list)
    risks = Column(JSON, default=list)
    status = Column(String(30), default="pending", index=True)
    requested_by = Column(String(160), default="")
    reviewed_by = Column(String(160), default="")
    review_comment = Column(Text, default="")
    requested_at = Column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), nullable=False)
    reviewed_at = Column(DateTime, nullable=True)
    executed_at = Column(DateTime, nullable=True)
    expires_at = Column(DateTime, nullable=True)
