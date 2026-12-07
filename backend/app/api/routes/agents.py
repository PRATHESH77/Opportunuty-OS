from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.base import DuplicateRunError
from app.agents.orchestrator import approve_run, cancel_run, run_agent, run_pipeline
from app.api.deps import get_current_user, get_workspace, get_workspace_resource
from app.api.serialize import agent_out, agent_run_out
from app.core.permissions import require_min_role
from app.database.database import get_db
from app.models import Agent, AgentRun
from app.schemas.agent import AgentPipelineIn, AgentRunIn

router = APIRouter(prefix="/agents", tags=["agents"])


def _compute_run_stats(runs: list[AgentRun]) -> dict:
    if not runs:
        return {"success_rate": None, "avg_duration_ms": None, "last_status": None}
    successes = sum(1 for r in runs if r.status == "success")
    return {
        "success_rate": round(successes / len(runs) * 100),
        "avg_duration_ms": round(sum(r.duration_ms or 0 for r in runs) / len(runs)),
        "last_status": runs[0].status,
    }


def _stats_by_agent(db: Session, business_id: str) -> dict[str, dict]:
    runs = db.execute(
        select(AgentRun).where(AgentRun.business_id == business_id).order_by(AgentRun.created_at.desc())
    ).scalars().all()
    grouped: dict[str, list[AgentRun]] = defaultdict(list)
    for row in runs:
        grouped[row.agent_id].append(row)
    return {agent_id: _compute_run_stats(agent_runs) for agent_id, agent_runs in grouped.items()}


def _stats(db: Session, agent_id: str) -> dict:
    runs = db.execute(
        select(AgentRun).where(AgentRun.agent_id == agent_id).order_by(AgentRun.created_at.desc())
    ).scalars().all()
    return _compute_run_stats(runs)


@router.get("")
def list_agents(workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    agents = db.execute(select(Agent).where(Agent.business_id == business.id)).scalars().all()
    stats_map = _stats_by_agent(db, business.id)
    empty = {"success_rate": None, "avg_duration_ms": None, "last_status": None}
    return {"items": [agent_out(a, stats_map.get(a.id, empty)) for a in agents]}


@router.get("/runs")
def all_runs(limit: int = 30, workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    rows = db.execute(
        select(AgentRun).where(AgentRun.business_id == business.id)
        .order_by(AgentRun.created_at.desc()).limit(min(limit, 100))
    ).scalars().all()
    return {"items": [agent_run_out(r) for r in rows]}


@router.get("/runs/{run_id}")
def get_run(run_id: str, workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    run = get_workspace_resource(db, AgentRun, run_id, business.id, "Agent run")
    return agent_run_out(run)


@router.get("/{agent_id}")
def get_agent(agent_id: str, workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    agent = get_workspace_resource(db, Agent, agent_id, business.id, "Agent")
    runs = db.execute(
        select(AgentRun).where(AgentRun.agent_id == agent.id).order_by(AgentRun.created_at.desc()).limit(20)
    ).scalars().all()
    return {**agent_out(agent, _compute_run_stats(runs)), "runs": [agent_run_out(r) for r in runs]}


@router.post("/{agent_id}/run")
def run(agent_id: str, payload: AgentRunIn, workspace=Depends(get_workspace), db: Session = Depends(get_db), user=Depends(get_current_user)):
    business, _ = workspace
    agent = get_workspace_resource(db, Agent, agent_id, business.id, "Agent")
    try:
        result = run_agent(
            db, business, agent, payload.request, payload.params, user.full_name,
            handoff=payload.handoff,
            require_approval=payload.require_approval,
            max_retries=payload.max_retries,
            timeout_seconds=payload.timeout_seconds,
            force=payload.force,
        )
    except DuplicateRunError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return agent_run_out(result)


@router.post("/pipeline")
def trigger_pipeline(payload: AgentPipelineIn, workspace=Depends(get_workspace), db: Session = Depends(get_db), user=Depends(get_current_user)):
    business, _ = workspace
    steps = run_pipeline(
        db, business, payload.agent_keys, payload.request, payload.params,
        user_name=user.full_name, require_approval=payload.require_approval,
    )
    return {"steps": steps}


@router.post("/runs/{run_id}/approve")
def approve_agent_run(run_id: str, workspace=Depends(get_workspace), db: Session = Depends(get_db), user=Depends(get_current_user)):
    business, role = workspace
    require_min_role(role, "manager")
    run_obj = get_workspace_resource(db, AgentRun, run_id, business.id, "Agent run")
    try:
        updated = approve_run(db, business, run_obj, user.full_name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return agent_run_out(updated)


@router.post("/runs/{run_id}/cancel")
def cancel_agent_run(run_id: str, workspace=Depends(get_workspace), db: Session = Depends(get_db), user=Depends(get_current_user)):
    business, _ = workspace
    run_obj = get_workspace_resource(db, AgentRun, run_id, business.id, "Agent run")
    try:
        updated = cancel_run(db, business, run_obj, user.full_name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return agent_run_out(updated)


@router.post("/runs/{run_id}/retry")
def retry_agent_run(run_id: str, workspace=Depends(get_workspace), db: Session = Depends(get_db), user=Depends(get_current_user)):
    business, _ = workspace
    run_obj = get_workspace_resource(db, AgentRun, run_id, business.id, "Agent run")
    agent = db.get(Agent, run_obj.agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found.")
    try:
        retried = run_agent(db, business, agent, run_obj.request, run_obj.input or {}, user.full_name, force=True)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return agent_run_out(retried)


@router.post("/{agent_id}/pause")
def pause(agent_id: str, workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    agent = get_workspace_resource(db, Agent, agent_id, business.id, "Agent")
    agent.status = "paused"
    db.commit()
    return agent_out(agent, _stats(db, agent.id))


@router.post("/{agent_id}/resume")
def resume(agent_id: str, workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    agent = get_workspace_resource(db, Agent, agent_id, business.id, "Agent")
    agent.status = "active"
    db.commit()
    return agent_out(agent, _stats(db, agent.id))
