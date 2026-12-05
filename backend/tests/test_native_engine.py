from contextlib import contextmanager
from datetime import date, datetime, timedelta
from unittest.mock import patch

import httpx
import pytest
from sqlalchemy import select

from app.database.database import SessionLocal
from app.engine.actions import ActionRegistry
from app.engine.approvals import ApprovalError, ApprovalManager, compute_payload_hash
from app.engine.executor import AutomationEngine, migrate_legacy_workflows
from app.engine.logger import utcnow_naive
from app.engine.queue import JobQueue
from app.engine.retry import RetryManager
from app.engine.scheduler import JobScheduler, compute_next_run
from app.integrations.llm.client import GeminiProvider, LlmError, OpenAIProvider
from app.integrations.llm.service import generate_text
from app.models import (
    ApprovalRequest,
    AutomationJob,
    Business,
    Notification,
    Opportunity,
    Task,
    Workflow,
    WorkflowRun,
)
from app.worker import run_once


def _mock_response(status_code: int, json_data: dict):
    req = httpx.Request("POST", "https://mock.provider/test")
    return httpx.Response(status_code=status_code, json=json_data, request=req)


@contextmanager
def _mock_external_post(handler):
    orig_post = httpx.Client.post

    def wrapped(self, url, *args, **kwargs):
        if "testserver" in str(url) or str(url).startswith("/"):
            return orig_post(self, url, *args, **kwargs)
        return handler(url, *args, **kwargs)

    with patch.object(httpx.Client, "post", new=wrapped):
        yield


def _second_workspace_id(client) -> str:
    items = client.get("/api/v1/auth/workspaces").json()["items"]
    return items[1]["business"]["id"]


def test_job_creation_and_immediate_execution(client, headers, auth):
    created = client.post(
        "/api/v1/automation/jobs",
        headers=headers,
        json={
            "job_type": "action.notify_dashboard",
            "name": "Immediate Test Notice",
            "payload": {"title": "Native Engine", "message": "Immediate execution test"},
            "priority": 2,
        },
    )
    assert created.status_code == 201, created.text
    job_id = created.json()["job"]["id"]
    assert created.json()["created"] is True

    summary = run_once(worker_id="pytest-worker")
    assert summary["processed"] >= 1

    fetched = client.get(f"/api/v1/automation/jobs/{job_id}", headers=headers)
    assert fetched.status_code == 200
    assert fetched.json()["status"] == "completed"
    assert fetched.json()["locked_by"] == ""


def test_scheduled_future_job_not_claimed_until_due(client, headers, auth):
    future = (utcnow_naive() + timedelta(hours=4)).isoformat()
    res = client.post(
        "/api/v1/automation/jobs",
        headers=headers,
        json={
            "job_type": "action.notify_dashboard",
            "name": "Future Job",
            "payload": {"message": "Not due yet"},
            "scheduled_at": future,
        },
    )
    assert res.status_code == 201
    job_id = res.json()["job"]["id"]

    with SessionLocal() as db:
        claimed = JobQueue.claim_next_job(db, worker_id="w-future")
        # Even if other tests left nothing queued, the future job cannot be claimed.
        assert claimed is None or claimed.id != job_id
        job = db.get(AutomationJob, job_id)
        assert job.status == "queued"

    client.post(f"/api/v1/automation/jobs/{job_id}/cancel", headers=headers)


def test_recurring_schedule_and_timezone_next_run(client, headers, auth):
    db = SessionLocal()
    try:
        wf = Workflow(
            business_id=auth["workspace_id"],
            name="Timezone Recurring Scan",
            trigger="schedule",
            schedule="Every day at 09:00",
            timezone="Asia/Kolkata",
            actions=[{"type": "notify_dashboard", "message": "Morning brief"}],
            status="active",
            executor="native",
            next_run_at=utcnow_naive() - timedelta(minutes=2),
        )
        db.add(wf)
        db.commit()

        nxt = compute_next_run("Every day at 09:00", timezone="Asia/Kolkata")
        assert nxt is not None and nxt > utcnow_naive()

        enqueued = JobScheduler.enqueue_due_workflows(db)
        assert len(enqueued) >= 1

        refreshed = db.get(Workflow, wf.id)
        assert refreshed.next_run_at > utcnow_naive()

        # Drain so other tests stay clean
        for jid in enqueued:
            job = db.get(AutomationJob, jid)
            if job:
                AutomationEngine.process_job(db, job)
        db.delete(refreshed)
        db.commit()
    finally:
        db.close()


def test_concurrent_job_locking_prevents_double_claim(client, auth):
    db = SessionLocal()
    try:
        job, _ = JobQueue.enqueue(
            db,
            business_id=auth["workspace_id"],
            job_type="action.notify_dashboard",
            payload={"message": "Lock test"},
            name="Atomic Lock Job",
            priority=1,
        )
        claimed_1 = JobQueue.claim_next_job(db, worker_id="worker-A", lease_seconds=60)
        assert claimed_1 is not None and claimed_1.id == job.id
        assert claimed_1.locked_by == "worker-A"
        assert claimed_1.status == "running"

        claimed_2 = JobQueue.claim_next_job(db, worker_id="worker-B", lease_seconds=60)
        assert claimed_2 is None or claimed_2.id != job.id

        # Complete cleanup
        AutomationEngine.process_job(db, claimed_1)
    finally:
        db.close()


def test_idempotency_key_prevents_duplicate_enqueue(client, headers):
    key = "unique-idempotency-key-101"
    first = client.post(
        "/api/v1/automation/jobs",
        headers=headers,
        json={"job_type": "action.notify_dashboard", "name": "Idemp 1", "idempotency_key": key},
    ).json()
    second = client.post(
        "/api/v1/automation/jobs",
        headers=headers,
        json={"job_type": "action.notify_dashboard", "name": "Idemp 2", "idempotency_key": key},
    ).json()
    assert first["created"] is True
    assert second["created"] is False
    assert first["job"]["id"] == second["job"]["id"]
    client.post(f"/api/v1/automation/jobs/{first['job']['id']}/cancel", headers=headers)


def test_retry_exponential_backoff_and_max_attempts(client, auth):
    retry_mgr = RetryManager(base_delay_seconds=10, max_delay_seconds=300)
    assert retry_mgr.backoff_seconds(1) == 10
    assert retry_mgr.backoff_seconds(2) == 20
    assert retry_mgr.backoff_seconds(3) == 40

    db = SessionLocal()
    try:
        # Use a valid action and simulate a transient failure so retry_mgr schedules backoff
        job, _ = JobQueue.enqueue(
            db,
            business_id=auth["workspace_id"],
            job_type="action.notify_dashboard",
            payload={"message": "Will transient fail"},
            name="Failing Backoff Job",
            max_attempts=2,
            priority=1,
        )
        with patch.object(ActionRegistry, "execute", side_effect=RuntimeError("Temporary downstream timeout")):
            claimed = JobQueue.claim_next_job(db, worker_id="w-retry")
            assert claimed.id == job.id
            AutomationEngine.process_job(db, claimed, retry_manager=retry_mgr)
            after_first = db.get(AutomationJob, job.id)
            assert after_first.status == "retrying"
            assert after_first.attempts == 1
            assert after_first.scheduled_at > utcnow_naive()

            # Force due for second attempt (hits max_attempts -> permanently failed)
            after_first.scheduled_at = utcnow_naive() - timedelta(seconds=1)
            db.commit()
            claimed2 = JobQueue.claim_next_job(db, worker_id="w-retry")
            assert claimed2.id == job.id
            AutomationEngine.process_job(db, claimed2, retry_manager=retry_mgr)
            after_second = db.get(AutomationJob, job.id)
            assert after_second.status == "failed"
            assert after_second.attempts == 2
            assert "Temporary downstream timeout" in after_second.last_error
    finally:
        db.close()


def test_worker_crash_recovery_requeues_expired_lease(auth):
    db = SessionLocal()
    try:
        job, _ = JobQueue.enqueue(
            db,
            business_id=auth["workspace_id"],
            job_type="action.notify_dashboard",
            payload={"message": "Crash recovery"},
            name="Crashed Worker Job",
        )
        job.status = "running"
        job.locked_by = "dead-worker-99"
        job.locked_until = utcnow_naive() - timedelta(minutes=5)
        db.commit()

        recovered = JobQueue.recover_expired_leases(db)
        assert recovered >= 1
        refreshed = db.get(AutomationJob, job.id)
        assert refreshed.status == "queued"
        assert refreshed.locked_by == ""

        AutomationEngine.process_job(db, refreshed)
    finally:
        db.close()


def test_job_cancellation(client, headers):
    created = client.post(
        "/api/v1/automation/jobs",
        headers=headers,
        json={"job_type": "action.notify_dashboard", "name": "Cancel Me"},
    ).json()
    job_id = created["job"]["id"]
    cancelled = client.post(f"/api/v1/automation/jobs/{job_id}/cancel", headers=headers)
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"


def test_multistep_workflow_execution_and_invalid_action_failure(client, headers, auth):
    wf = client.post(
        "/api/v1/automation/workflows",
        headers=headers,
        json={
            "name": "Multi-step BD Pipeline",
            "executor": "native",
            "actions": [
                {"type": "qualify_opportunity"},
                {"type": "generate_weekly_bd_report"},
                {"type": "notify_dashboard", "message": "Pipeline cycle done"},
            ],
        },
    ).json()
    run = client.post(f"/api/v1/automation/workflows/{wf['id']}/run", headers=headers).json()
    assert run["status"] == "completed"
    assert len(run["log"]) >= 4
    assert run["executor"] == "native"
    client.delete(f"/api/v1/automation/workflows/{wf['id']}", headers=headers)

    # Unsupported legacy action flagged for review on migration & fails explicitly if invoked
    db = SessionLocal()
    try:
        legacy = Workflow(
            business_id=auth["workspace_id"],
            name="Legacy Webhook Flow",
            executor="n8n",
            actions=[{"type": "custom_external_erp_push"}],
            status="active",
        )
        db.add(legacy)
        db.commit()

        migrated = migrate_legacy_workflows(db)
        assert migrated >= 1
        updated = db.get(Workflow, legacy.id)
        assert updated.executor == "native"
        assert updated.requires_review is True
        assert updated.status == "paused"

        db.delete(updated)
        db.commit()
    finally:
        db.close()


def test_approval_lifecycle_and_tamper_protection(client, headers, auth):
    # Create via API, inspect, then reject one and approve+execute another
    req1 = client.post(
        "/api/v1/automation/approvals",
        headers=headers,
        json={
            "action_type": "send_external_email",
            "title": "Send commercial terms email",
            "proposed_payload": {"subject": "Commercial Proposal", "to": "buyer@example.in"},
            "risks": ["Confirm pricing validity window"],
        },
    )
    assert req1.status_code == 201, req1.text
    a1 = req1.json()
    assert a1["status"] == "pending"

    rej = client.post(
        f"/api/v1/automation/approvals/{a1['id']}/reject",
        headers=headers,
        json={"comment": "Hold until CFO reviews margin."},
    )
    assert rej.status_code == 200
    assert rej.json()["approval"]["status"] == "rejected"

    # Approval + Execution succeeds when untouched
    req2 = client.post(
        "/api/v1/automation/approvals",
        headers=headers,
        json={
            "action_type": "send_proposal_to_customer",
            "title": "Release final proposal package",
            "proposed_payload": {"channel": "portal", "version": 2},
        },
    ).json()
    app_res = client.post(
        f"/api/v1/automation/approvals/{req2['id']}/approve",
        headers=headers,
        json={"comment": "Verified pricing and signatures.", "execute_now": True},
    )
    assert app_res.status_code == 200, app_res.text
    assert app_res.json()["approval"]["status"] == "executed"

    # Tampering protection: mutating proposed_payload invalidates payload_hash
    db = SessionLocal()
    try:
        req3 = ApprovalManager.request_approval(
            db,
            business_id=auth["workspace_id"],
            action_type="submit_tender",
            title="Submit bid online",
            proposed_payload={"amount": 500000},
        )
        req3.proposed_payload = {"amount": 9000000}
        db.commit()
        with pytest.raises(ApprovalError, match="changed|integrity"):
            ApprovalManager.approve(
                db,
                business_id=auth["workspace_id"],
                approval_id=req3.id,
                reviewer_name="Admin",
            )
    finally:
        db.close()


def test_cross_business_isolation_on_jobs_and_approvals(client, headers):
    ws2_id = _second_workspace_id(client)
    ws2_headers = {"X-Workspace-Id": ws2_id}

    job_ws1 = client.post(
        "/api/v1/automation/jobs",
        headers=headers,
        json={"job_type": "action.notify_dashboard", "name": "WS1 Private Job"},
    ).json()["job"]

    # WS2 cannot view or cancel WS1's job
    assert client.get(f"/api/v1/automation/jobs/{job_ws1['id']}", headers=ws2_headers).status_code == 404
    assert client.post(f"/api/v1/automation/jobs/{job_ws1['id']}/cancel", headers=ws2_headers).status_code == 404

    app_ws1 = client.post(
        "/api/v1/automation/approvals",
        headers=headers,
        json={"action_type": "submit_tender", "title": "WS1 Private Approval", "proposed_payload": {"a": 1}},
    ).json()
    assert client.post(
        f"/api/v1/automation/approvals/{app_ws1['id']}/approve",
        headers=ws2_headers,
        json={"comment": "cross tenant attempt"},
    ).status_code == 404

    client.post(f"/api/v1/automation/jobs/{job_ws1['id']}/cancel", headers=headers)


def test_gemini_provider_and_error_handling_and_openai_fallback(client, headers, auth):
    # Configure Gemini integration
    cfg = client.post(
        "/api/v1/integrations/gemini/configure",
        headers=headers,
        json={
            "credentials": {
                "api_key": "AIza-mock-gemini-key",
                "model": "gemini-2.5-flash",
                "base_url": "https://generativelanguage.googleapis.com/v1beta",
            },
            "config": {},
        },
    )
    assert cfg.status_code == 200
    assert cfg.json()["connected"] is False

    # Invalid key (401/403)
    with _mock_external_post(lambda *a, **kw: _mock_response(403, {"error": {"message": "API key invalid"}})):
        bad = client.post("/api/v1/integrations/gemini/test", headers=headers).json()
        assert bad["ok"] is False
        assert "rejected the api key" in bad["message"].lower()

    # Quota limit (429)
    gemini = GeminiProvider(api_key="AIza-mock-gemini-key", model="gemini-2.5-flash")
    with _mock_external_post(lambda *a, **kw: _mock_response(429, {"error": {"message": "Quota exceeded"}})):
        with pytest.raises(LlmError, match="rate|quota"):
            gemini.generate("sys", "Draft proposal summary")

    # Unsupported model (404)
    with _mock_external_post(lambda *a, **kw: _mock_response(404, {"error": {"message": "Model not found"}})):
        with pytest.raises(LlmError, match="model"):
            gemini.generate("sys", "Draft proposal summary")

    # Successful Gemini test + generation via x-goog-api-key
    captured = {}

    def ok_gemini(url, *args, **kwargs):
        captured["url"] = str(url)
        captured["headers"] = kwargs.get("headers") or {}
        return _mock_response(
            200,
            {"candidates": [{"content": {"parts": [{"text": "Gemini concise proposal output"}]}}]},
        )

    with _mock_external_post(ok_gemini):
        good = client.post("/api/v1/integrations/gemini/test", headers=headers).json()
        assert good["ok"] is True
        assert good["integration"]["connected"] is True
        assert captured["headers"].get("x-goog-api-key") == "AIza-mock-gemini-key"
        assert ":generateContent" in captured["url"]

    # OpenAI compatibility check
    openai = OpenAIProvider(api_key="sk-mock", model="gpt-4o-mini")
    with _mock_external_post(
        lambda *a, **kw: _mock_response(200, {"choices": [{"message": {"content": "OpenAI response"}}]})
    ):
        assert openai.generate("sys", "hello") == "OpenAI response"

    # Cleanup Gemini and verify graceful None fallback when no LLM is connected
    client.delete("/api/v1/integrations/gemini", headers=headers)
    with SessionLocal() as db:
        assert generate_text("sys", "usr", db=db, business_id=auth["workspace_id"]) is None


def test_deadline_reminder_dedup_and_notifications(auth):
    db = SessionLocal()
    try:
        opp = Opportunity(
            business_id=auth["workspace_id"],
            title="Deduplication Test Tender 9012",
            organization="Test Utility Board",
            category="tender",
            deadline=(date.today() + timedelta(days=4)).isoformat(),
            status="saved",
        )
        db.add(opp)
        db.commit()

        business = db.get(Business, auth["workspace_id"])
        r1 = ActionRegistry.execute(db, business, "scan_deadlines", {"days": 10}, actor_name="Test")
        r2 = ActionRegistry.execute(db, business, "scan_deadlines", {"days": 10}, actor_name="Test")
        assert r1["reminders_created"] >= 1
        assert r2["reminders_created"] == 0  # Deduplicated

        expected_title = f"Tender deadline (10d window): {opp.title[:135]}"
        tasks = db.execute(
            select(Task).where(Task.business_id == auth["workspace_id"], Task.title == expected_title)
        ).scalars().all()
        assert len(tasks) == 1

        notifs = db.execute(
            select(Notification).where(
                Notification.business_id == auth["workspace_id"],
                Notification.title.contains("deadline"),
            )
        ).scalars().all()
        assert len(notifs) >= 1

        db.delete(tasks[0])
        db.delete(opp)
        db.commit()
    finally:
        db.close()
