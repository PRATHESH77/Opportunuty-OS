from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class WorkflowIn(BaseModel):
    name: str
    description: str = ""
    trigger: str = "manual"
    conditions: list[dict] = []
    actions: list[dict] = []
    schedule: str = ""
    timezone: str = "Asia/Kolkata"
    status: str = "draft"
    executor: str = "native"
    assignee_name: str = ""


class WorkflowUpdateIn(BaseModel):
    name: str | None = None
    description: str | None = None
    trigger: str | None = None
    conditions: list[dict] | None = None
    actions: list[dict] | None = None
    schedule: str | None = None
    timezone: str | None = None
    status: str | None = None
    executor: str | None = None
    assignee_name: str | None = None


class AutomationJobIn(BaseModel):
    job_type: str
    name: str = ""
    workflow_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    priority: int = Field(default=5, ge=1, le=10)
    scheduled_at: datetime | None = None
    max_attempts: int = Field(default=3, ge=1, le=10)
    idempotency_key: str = ""


class ApprovalRequestIn(BaseModel):
    action_type: str
    title: str
    reason: str = ""
    related_entity_type: str = ""
    related_entity_id: str | None = None
    proposed_payload: dict[str, Any] = Field(default_factory=dict)
    evidence_links: list[dict[str, Any]] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    expires_hours: int = Field(default=72, ge=1, le=720)


class ApprovalDecisionIn(BaseModel):
    comment: str = ""
    execute_now: bool = True
