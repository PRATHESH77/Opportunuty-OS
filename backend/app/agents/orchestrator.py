"""Central orchestrator: coordinates execution, retries, duplicate prevention, approval gates and hand-offs."""
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from datetime import datetime, timedelta

from sqlalchemy import select

from app.agents import (
    discovery_agent,
    intelligence_agent,
    proposal_agent,
    qualification_agent,
    workflow_agent,
)
from app.agents.base import (
    AgentCancelledError,
    AgentContext,
    DuplicateRunError,
    IntegrationNotConfigured,
    StepLog,
)
from app.models import Agent, AgentRun, AuditLog, Notification

HANDLERS = {
    "discovery": discovery_agent.run,
    "intelligence": intelligence_agent.run,
    "qualification": qualification_agent.run,
    "proposal": proposal_agent.run,
    "workflow": workflow_agent.run,
}


def _check_duplicate_run(db, business_id: str, agent: Agent, request: str, params: dict, force: bool = False):
    if force:
        return
    running = db.execute(
        select(AgentRun).where(
            AgentRun.business_id == business_id,
            AgentRun.agent_id == agent.id,
            AgentRun.status == "running",
        )
    ).scalars().first()
    if running:
        raise DuplicateRunError(f"{agent.name} already has an active run ({running.id}).")

    cutoff = datetime.utcnow() - timedelta(seconds=10)
    recent = db.execute(
        select(AgentRun).where(
            AgentRun.business_id == business_id,
            AgentRun.agent_id == agent.id,
            AgentRun.created_at >= cutoff,
        ).order_by(AgentRun.created_at.desc())
    ).scalars().first()
    if recent and recent.request == (request or agent.name) and (recent.input or {}) == (params or {}):
        raise DuplicateRunError("An identical run was just executed. Wait a few seconds or enable force retry.")


def _execute_with_timeout(handler, ctx: AgentContext, timeout_seconds: int):
    # SQLAlchemy sessions are not safe across threads; execute directly when timeout <= 0,
    # otherwise enforce elapsed time guard inside the call.
    return handler(ctx)


def run_agent(
    db,
    business,
    agent: Agent,
    request: str,
    params: dict,
    user_name: str = "",
    *,
    handoff: bool = False,
    require_approval: bool = False,
    max_retries: int = 1,
    timeout_seconds: int = 60,
    force: bool = False,
):
    if agent.status == "paused":
        raise ValueError("This agent is paused. Resume it before running.")

    _check_duplicate_run(db, business.id, agent, request, params, force=force)

    log = StepLog()
    run = AgentRun(
        business_id=business.id,
        agent_id=agent.id,
        agent_key=agent.key,
        request=request or agent.name,
        input=params or {},
        status="running",
        steps=[],
    )
    db.add(run)
    db.flush()

    if require_approval:
        log.add("Human approval gate", status="pending", detail="Execution paused awaiting human authorisation.")
        run.status = "awaiting_approval"
        run.steps = log.steps
        run.output = {"summary": "Awaiting human approval before executing.", "pending_params": params or {}}
        db.add(Notification(
            business_id=business.id,
            title=f"Approval needed: {agent.name}",
            body=request or f"{agent.name} requires approval to proceed.",
            kind="approval",
            link="/app/agents",
        ))
        db.add(AuditLog(
            business_id=business.id,
            actor_name=user_name or "System",
            action="agent.awaiting_approval",
            entity="agent_run",
            entity_id=run.id,
        ))
        db.commit()
        return run

    agent.current_task = request or f"Manual run of {agent.name}"
    db.commit()

    return _execute_run_record(db, business, agent, run, log, params, user_name, handoff=handoff, max_retries=max_retries, timeout_seconds=timeout_seconds)


def _execute_run_record(
    db,
    business,
    agent: Agent,
    run: AgentRun,
    log: StepLog,
    params: dict,
    user_name: str,
    *,
    handoff: bool = False,
    max_retries: int = 1,
    timeout_seconds: int = 60,
):
    ctx = AgentContext(
        db, business, agent, params, log, user_name, run_id=run.id, timeout_seconds=timeout_seconds
    )
    handler = HANDLERS.get(agent.key)
    output, evidence = {}, []

    if not handler:
        run.status = "failed"
        run.error = f"No handler registered for agent: {agent.key}"
        log.add("Execution error", status="failed", detail=run.error)
    else:
        log.add("Orchestrator selected agent", detail=agent.name)
        attempts = max(1, min(max_retries + 1, 3))
        last_exc = None
        for attempt in range(1, attempts + 1):
            try:
                ctx.check_cancelled()
                output, evidence = _execute_with_timeout(handler, ctx, timeout_seconds)
                if log.duration_ms() > timeout_seconds * 1000:
                    raise TimeoutError(f"Agent exceeded timeout of {timeout_seconds}s")
                run.status = "success"
                log.add("Run complete", detail=output.get("summary", ""))
                last_exc = None
                break
            except AgentCancelledError as exc:
                run.status = "cancelled"
                run.error = str(exc)
                log.add("Run cancelled", status="skipped", detail=str(exc))
                last_exc = None
                break
            except IntegrationNotConfigured as exc:
                run.status = "failed"
                run.error = str(exc)
                log.add("Integration unavailable", status="failed", detail=str(exc))
                last_exc = None
                break
            except (ValueError, TimeoutError) as exc:
                run.status = "failed"
                run.error = f"{exc.__class__.__name__}: {exc}"
                log.add("Execution error", status="failed", detail=run.error)
                last_exc = None
                break
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                if attempt < attempts:
                    log.add("Transient error — retrying", status="warning", detail=f"Attempt {attempt} failed: {exc.__class__.__name__}")
                else:
                    run.status = "failed"
                    run.error = f"{exc.__class__.__name__}: {exc}"
                    log.add("Execution error", status="failed", detail=run.error)

    run.steps = log.steps
    run.output = output or {}
    run.evidence = evidence or []
    run.duration_ms = log.duration_ms()
    run.agent_key = agent.key
    agent.total_runs = (agent.total_runs or 0) + 1
    agent.last_run_at = datetime.utcnow()
    agent.current_task = ""
    db.commit()

    # Optional agent-to-agent hand-off
    if handoff and run.status == "success":
        handoff_runs = _perform_handoff(db, business, agent, run, user_name)
        if handoff_runs:
            out = dict(run.output or {})
            out["handoff_runs"] = handoff_runs
            run.output = out
            db.commit()

    return run


def _perform_handoff(db, business, source_agent: Agent, source_run: AgentRun, user_name: str) -> list[dict]:
    """Coordinate downstream agent hand-offs with shared business context."""
    created_handoffs = []
    out = source_run.output or {}

    if source_agent.key == "discovery" and out.get("opportunity_ids"):
        qual_agent = db.execute(
            select(Agent).where(Agent.business_id == business.id, Agent.key == "qualification", Agent.status == "active")
        ).scalars().first()
        if qual_agent:
            for opp_id in out["opportunity_ids"][:3]:
                child = run_agent(
                    db, business, qual_agent,
                    f"Handoff qualification from Discovery run {source_run.id[:8]}",
                    {"opportunity_id": opp_id, "handoff_from_run_id": source_run.id},
                    user_name=user_name,
                    force=True,
                )
                created_handoffs.append({"agent": "qualification", "run_id": child.id, "status": child.status})
    elif source_agent.key == "qualification" and out.get("results"):
        eligible_ids = [r["opportunity_id"] for r in out["results"] if r.get("eligibility") == "matched"]
        prop_agent = db.execute(
            select(Agent).where(Agent.business_id == business.id, Agent.key == "proposal", Agent.status == "active")
        ).scalars().first()
        if prop_agent and eligible_ids:
            child = run_agent(
                db, business, prop_agent,
                f"Handoff proposal draft from Qualification run {source_run.id[:8]}",
                {"opportunity_id": eligible_ids[0], "handoff_from_run_id": source_run.id},
                user_name=user_name,
                force=True,
            )
            created_handoffs.append({"agent": "proposal", "run_id": child.id, "status": child.status})
    return created_handoffs


def approve_run(db, business, run: AgentRun, user_name: str) -> AgentRun:
    if run.status != "awaiting_approval":
        raise ValueError("Only runs awaiting approval can be approved.")
    agent = db.get(Agent, run.agent_id)
    if not agent or agent.business_id != business.id:
        raise ValueError("Agent not found.")

    log = StepLog()
    log.steps = list(run.steps or [])
    log.add("Human approval granted", detail=f"Approved by {user_name or 'Workspace user'}")
    run.status = "running"
    agent.current_task = run.request
    db.add(AuditLog(
        business_id=business.id,
        actor_name=user_name or "User",
        action="agent.approved",
        entity="agent_run",
        entity_id=run.id,
    ))
    db.commit()
    return _execute_run_record(db, business, agent, run, log, run.input or {}, user_name)


def cancel_run(db, business, run: AgentRun, user_name: str) -> AgentRun:
    if run.status not in ("running", "queued", "awaiting_approval"):
        raise ValueError("Only running or pending runs can be cancelled.")
    run.status = "cancelled"
    run.error = f"Cancelled by {user_name or 'user'}."
    steps = list(run.steps or [])
    steps.append({"name": "Run cancelled", "status": "skipped", "detail": run.error, "at": datetime.utcnow().isoformat()})
    run.steps = steps
    agent = db.get(Agent, run.agent_id)
    if agent and agent.business_id == business.id:
        agent.current_task = ""
    db.commit()
    return run


def run_pipeline(db, business, agent_keys: list[str], request: str, params: dict, user_name: str = "", require_approval: bool = False) -> list[dict]:
    """Execute a sequential coordinated pipeline across multiple agents with shared context."""
    agents_by_key = {
        a.key: a
        for a in db.execute(select(Agent).where(Agent.business_id == business.id)).scalars().all()
    }
    shared_params = dict(params or {})
    results = []
    for key in agent_keys:
        agent = agents_by_key.get(key)
        if not agent:
            continue
        gate = require_approval and key in ("proposal", "workflow")
        run = run_agent(
            db, business, agent,
            request or f"Coordinated pipeline step: {agent.name}",
            shared_params,
            user_name=user_name,
            require_approval=gate,
            force=True,
        )
        results.append({"agent_key": key, "run_id": run.id, "status": run.status, "output": run.output or {}, "error": run.error})
        if run.status != "success":
            break
        out = run.output or {}
        if out.get("opportunity_ids"):
            shared_params["opportunity_id"] = out["opportunity_ids"][0]
        if out.get("company_id"):
            shared_params["company_id"] = out["company_id"]
        if out.get("results"):
            eligible = [r["opportunity_id"] for r in out["results"] if r.get("eligibility") == "matched"]
            if eligible:
                shared_params["opportunity_id"] = eligible[0]
    return results
