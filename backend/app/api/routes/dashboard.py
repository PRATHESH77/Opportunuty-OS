from collections import defaultdict
from datetime import date, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_workspace
from app.api.serialize import iso, opportunity_out
from app.database.database import get_db
from app.models import Agent, AgentRun, AuditLog, Lead, LeadInteraction, Opportunity, Proposal, Task
from app.services.analytics_service import overview
from app.services.integration_service import PROVIDERS, integration_out

router = APIRouter(tags=["dashboard"])

STAGE_ORDER = ["discovered", "under_review", "qualified", "proposal_prepared", "submitted", "won", "lost"]
LEAD_STAGES = [
    "new",
    "researched",
    "qualified",
    "contacted",
    "meeting_scheduled",
    "proposal_sent",
    "negotiation",
    "won",
    "lost",
]


def _trend(current: int, previous: int) -> int | None:
    if not previous:
        return None
    return round((current - previous) / previous * 100)


def _build_stage_counts(opps: list[Opportunity]) -> list[dict]:
    counts: dict[str, int] = defaultdict(int)
    for opp in opps:
        counts[opp.status] += 1
    return [
        {"stage": stage.replace("_", " ").title(), "key": stage, "count": counts[stage]}
        for stage in STAGE_ORDER
    ]


def _build_agent_activity(db: Session, business_id: str, agents: list[Agent]) -> list[dict]:
    all_runs = db.execute(
        select(AgentRun).where(AgentRun.business_id == business_id).order_by(AgentRun.created_at.desc())
    ).scalars().all()
    grouped: dict[str, list[AgentRun]] = defaultdict(list)
    for row in all_runs:
        if len(grouped[row.agent_id]) < 5:
            grouped[row.agent_id].append(row)

    return [
        {
            "id": agent.id,
            "name": agent.name,
            "key": agent.key,
            "status": agent.status,
            "current_task": agent.current_task,
            "last_run_at": iso(agent.last_run_at),
            "last_result": grouped[agent.id][0].status if grouped[agent.id] else None,
            "recent_runs": len(grouped[agent.id]),
        }
        for agent in agents
    ]


def _build_deadlines(opps: list[Opportunity], tasks: list[Task], proposals: list[Proposal]) -> list[dict]:
    deadlines = [
        {"type": "Tender deadline", "title": opp.title, "date": opp.deadline, "href": f"/app/opportunities/{opp.id}"}
        for opp in opps
        if opp.deadline
    ]
    deadlines.extend(
        {"type": "Task", "title": task.title, "date": task.due_date, "href": "/app/tasks"}
        for task in tasks
        if task.status == "open" and task.due_date
    )
    deadlines.extend(
        {"type": "Proposal submitted", "title": proposal.title, "date": proposal.submitted_at, "href": f"/app/proposals/{proposal.id}"}
        for proposal in proposals
        if proposal.submitted_at
    )
    return sorted(deadlines, key=lambda d: d["date"])[:8]


def _build_recent_activity(db: Session, business_id: str) -> list[dict]:
    interactions = db.execute(
        select(LeadInteraction).where(LeadInteraction.business_id == business_id)
        .order_by(LeadInteraction.created_at.desc()).limit(6)
    ).scalars().all()
    audits = db.execute(
        select(AuditLog).where(AuditLog.business_id == business_id)
        .order_by(AuditLog.created_at.desc()).limit(6)
    ).scalars().all()
    activity = [
        {"kind": "interaction", "title": i.summary, "at": iso(i.created_at), "actor": i.author_name or "Team"}
        for i in interactions
    ]
    activity.extend(
        {"kind": "audit", "title": a.action.replace(".", " ").title(), "at": iso(a.created_at), "actor": a.actor_name or "System"}
        for a in audits
    )
    return sorted(activity, key=lambda a: a["at"] or "", reverse=True)[:8]


def _build_insights(
    opps: list[Opportunity],
    leads: list[Lead],
    proposals: list[Proposal],
    open_follow_ups: list[Task],
) -> list[str]:
    insights: list[str] = []
    if not opps:
        insights.append("Your workspace has no opportunities yet. Run a discovery search or add your first opportunity.")
    else:
        eligible = sum(1 for o in opps if o.eligibility == "matched")
        insights.append(f"{eligible} of {len(opps)} tracked opportunities are eligible against your recorded profile.")
    if leads:
        today_iso = date.today().isoformat()
        stalled = sum(
            1
            for l in leads
            if l.stage in ("contacted", "researched") and l.next_follow_up_at and l.next_follow_up_at[:10] < today_iso
        )
        if stalled:
            insights.append(f"{stalled} lead(s) are past their follow-up date — review them in Leads.")
    if open_follow_ups:
        insights.append(f"{len(open_follow_ups)} follow-up reminder(s) are open.")
    if proposals:
        drafts = sum(1 for p in proposals if p.status == "draft")
        if drafts:
            insights.append(f"{drafts} proposal draft(s) are waiting for your review.")
    return insights


@router.get("/dashboard")
def dashboard(days: int = 90, workspace=Depends(get_workspace), db: Session = Depends(get_db), user=Depends(get_current_user)):
    business, _ = workspace
    opps = db.execute(
        select(Opportunity).where(Opportunity.business_id == business.id, Opportunity.archived.is_(False))
    ).scalars().all()
    leads = db.execute(select(Lead).where(Lead.business_id == business.id)).scalars().all()
    proposals = db.execute(select(Proposal).where(Proposal.business_id == business.id)).scalars().all()
    tasks = db.execute(select(Task).where(Task.business_id == business.id)).scalars().all()
    agents = db.execute(select(Agent).where(Agent.business_id == business.id)).scalars().all()

    open_follow_ups = [t for t in tasks if t.status == "open" and t.kind in ("follow_up", "reminder")]
    cutoff_date = date.today() - timedelta(days=days)
    previous_opps = [o for o in opps if o.created_at and o.created_at.date() < cutoff_date]
    recent_opps = sorted(opps, key=lambda o: o.created_at, reverse=True)[:6]

    lead_movement: dict[str, int] = defaultdict(int)
    for lead in leads:
        lead_movement[lead.stage] += 1

    today_iso = date.today().isoformat()
    horizon_iso = (date.today() + timedelta(days=14)).isoformat()
    integration_health = [
        {
            "provider": item["provider"],
            "name": item["name"],
            "status": item["status"],
            "connected": item["connected"],
            "configured": item["configured"],
            "last_tested_at": item["last_tested_at"],
            "last_error": item["last_error"],
        }
        for item in (integration_out(db, business.id, p) for p in PROVIDERS)
    ]

    kpis = {
        "total_opportunities": len(opps),
        "qualified_opportunities": sum(1 for o in opps if o.eligibility == "matched"),
        "needs_verification": sum(1 for o in opps if o.eligibility == "needs_verification"),
        "active_leads": sum(1 for l in leads if l.stage not in ("won", "lost")),
        "proposals_created": len(proposals),
        "proposals_in_progress": sum(1 for p in proposals if p.status in ("draft", "pending_approval", "approved")),
        "pending_follow_ups": len(open_follow_ups),
        "approaching_deadlines": sum(1 for o in opps if o.deadline and today_iso <= o.deadline[:10] <= horizon_iso),
        "trends": {
            "opportunities": _trend(len(opps), len(previous_opps)),
            "leads": _trend(len(leads), sum(1 for l in leads if l.created_at.date() < cutoff_date)),
            "proposals": _trend(len(proposals), sum(1 for p in proposals if p.created_at.date() < cutoff_date)),
        },
    }

    return {
        "greeting_name": (user.full_name or "").split(" ")[0],
        "business": {"id": business.id, "name": business.name, "is_demo": business.is_demo, "plan": business.plan},
        "kpis": kpis,
        "pipeline": _build_stage_counts(opps),
        "recent_opportunities": [opportunity_out(o) for o in recent_opps],
        "lead_pipeline": [{"stage": s.replace("_", " ").title(), "key": s, "count": lead_movement[s]} for s in LEAD_STAGES],
        "agents": _build_agent_activity(db, business.id, agents),
        "deadlines": _build_deadlines(opps, tasks, proposals),
        "activity": _build_recent_activity(db, business.id),
        "insights": _build_insights(opps, leads, proposals, open_follow_ups),
        "analytics": overview(db, business.id, days=days),
        "integration_health": integration_health,
        "onboarding_complete": business.onboarding_complete,
    }
