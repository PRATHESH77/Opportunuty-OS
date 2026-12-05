"""Central Automation Action Registry with schema validation and business isolation."""
from datetime import date, datetime, timedelta
from typing import Callable

from pydantic import BaseModel, ValidationError
from sqlalchemy import select

from app.engine.approvals import ApprovalError, ApprovalManager
from app.engine.logger import NotificationDispatcher, utcnow_naive
from app.models import (
    ApprovalRequest,
    AutomationJob,
    BusinessProduct,
    BusinessService,
    Company,
    Lead,
    Opportunity,
    OpportunityMatch,
    OpportunityRequirement,
    Proposal,
    ProposalVersion,
    Task,
    WorkflowRun,
)
from app.services.b2b_discovery_service import evaluate_company_suitability, parse_crustdata_company, upsert_company_from_crustdata
from app.services.discovery_service import _ingest_procurement_links, _search_query
from app.services.integration_service import get_credentials, is_configured
from app.services.opportunity_service import run_qualification
from app.services.proposal_service import build_sections, generate_sections


class UnknownActionError(Exception):
    pass


class ActionValidationError(Exception):
    pass


# ---------------------------------------------------------------------------
# Input schemas
# ---------------------------------------------------------------------------

class DiscoveryActionIn(BaseModel):
    industry: str = ""
    product_service: str = ""
    location: str = ""
    keywords: str = ""
    limit: int = 6


class CompanyRefreshIn(BaseModel):
    company_id: str | None = None
    domain: str = ""
    name: str = ""


class OpportunityTargetIn(BaseModel):
    opportunity_id: str | None = None
    weights: dict | None = None


class ProposalActionIn(BaseModel):
    opportunity_id: str
    proposal_id: str | None = None
    use_llm: bool = True


class CreateLeadIn(BaseModel):
    name: str
    company_name: str = ""
    company_id: str | None = None
    email: str = ""
    phone: str = ""
    industry: str = ""
    location: str = ""
    source: str = "automation"
    stage: str = "new"
    notes: str = ""


class UpdateLeadStageIn(BaseModel):
    lead_id: str
    stage: str


class FollowUpTaskIn(BaseModel):
    lead_id: str | None = None
    days: int = 3
    assignee_name: str = ""


class UpdateFollowUpDateIn(BaseModel):
    lead_id: str
    next_follow_up_at: str


class DeadlineScanIn(BaseModel):
    days: int | None = None
    thresholds: list[int] = [30, 15, 7, 3, 1]
    assignee_name: str = ""


class NotifyActionIn(BaseModel):
    title: str = "Workflow notification"
    message: str = "Automation workflow update"
    kind: str = "info"
    link: str = "/app/automation"
    assignee_name: str = ""


class RequestApprovalIn(BaseModel):
    action_type: str
    title: str = ""
    reason: str = ""
    related_entity_type: str = ""
    related_entity_id: str | None = None
    proposed_payload: dict = {}
    evidence_links: list[dict] = []
    risks: list[str] = []


class ApprovalDecisionIn(BaseModel):
    approval_id: str
    comment: str = ""
    execute_now: bool = True


class EmptyActionIn(BaseModel):
    note: str = ""
    days: int = 7


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _create_unique_task(
    db,
    *,
    business_id: str,
    title: str,
    kind: str = "general",
    priority: str = "medium",
    due_date: str = "",
    description: str = "",
    lead_id: str | None = None,
    opportunity_id: str | None = None,
    proposal_id: str | None = None,
    assignee_name: str = "",
) -> Task | None:
    existing = db.execute(
        select(Task).where(
            Task.business_id == business_id,
            Task.title == title[:240],
            Task.status == "open",
        )
    ).scalars().first()
    if existing:
        return None
    task = Task(
        business_id=business_id,
        title=title[:240],
        description=description,
        kind=kind,
        priority=priority,
        due_date=due_date,
        status="open",
        lead_id=lead_id,
        opportunity_id=opportunity_id,
        proposal_id=proposal_id,
        assignee_name=assignee_name,
    )
    db.add(task)
    return task


def _run_procurement_discovery(db, business, params: DiscoveryActionIn, opp_type: str) -> dict:
    if not is_configured(db, business.id, "olostep"):
        raise RuntimeError("Olostep is not connected. Configure Olostep under Integrations to run procurement discovery.")
    from app.integrations.olostep.client import OlostepClient, OlostepError

    products = db.execute(select(BusinessProduct).where(BusinessProduct.business_id == business.id)).scalars().all()
    services = db.execute(select(BusinessService).where(BusinessService.business_id == business.id)).scalars().all()
    creds = get_credentials(db, business.id, "olostep")
    query_params = {
        "industry": params.industry or business.industry,
        "product_service": params.product_service,
        "location": params.location,
        "opportunity_type": opp_type,
        "keywords": params.keywords,
    }
    query = _search_query(business, query_params, products=products, services=services)
    client = OlostepClient(creds["api_key"])
    try:
        links = client.search(query, limit=max(1, min(params.limit, 10)))
    except OlostepError as exc:
        raise RuntimeError(str(exc)) from exc

    created, scraped_count, dedup_skipped = _ingest_procurement_links(db, business, client, links, query_params)
    high_fit = [o for o in created if (o.match_score or 0) >= 70 and o.eligibility == "matched"]
    if high_fit:
        NotificationDispatcher.dispatch(
            db,
            business_id=business.id,
            title=f"{len(high_fit)} high-fit {opp_type} opportunity(ies) discovered",
            body="; ".join(o.title[:80] for o in high_fit[:3]),
            kind="agent",
            link="/app/opportunities?eligibility=matched",
        )
    db.commit()
    return {
        "opportunity_type": opp_type,
        "query": query,
        "created_count": len(created),
        "opportunity_ids": [o.id for o in created],
        "scraped_count": scraped_count,
        "deduplicated": dedup_skipped,
        "high_fit_count": len(high_fit),
    }


# ---------------------------------------------------------------------------
# Action implementations
# ---------------------------------------------------------------------------

def _act_discover_tenders(db, business, data: DiscoveryActionIn, actor: str) -> dict:
    return _run_procurement_discovery(db, business, data, "tender")


def _act_discover_rfps(db, business, data: DiscoveryActionIn, actor: str) -> dict:
    return _run_procurement_discovery(db, business, data, "rfp")


def _act_discover_grants(db, business, data: DiscoveryActionIn, actor: str) -> dict:
    return _run_procurement_discovery(db, business, data, "grant")


def _act_discover_b2b_companies(db, business, data: DiscoveryActionIn, actor: str) -> dict:
    if not is_configured(db, business.id, "crustdata"):
        raise RuntimeError("Crustdata is not connected. Configure Crustdata under Integrations to discover B2B companies.")
    from app.integrations.crustdata.client import CrustdataClient, CrustdataError

    products = db.execute(select(BusinessProduct).where(BusinessProduct.business_id == business.id)).scalars().all()
    services = db.execute(select(BusinessService).where(BusinessService.business_id == business.id)).scalars().all()
    creds = get_credentials(db, business.id, "crustdata")
    client = CrustdataClient(creds["api_key"])
    query = " ".join(p for p in [data.product_service, data.industry or business.industry, data.keywords, data.location or business.state] if p).strip()
    try:
        raw_companies = client.search_companies(query=query, limit=max(1, min(data.limit, 10)))
    except CrustdataError as exc:
        raise RuntimeError(str(exc)) from exc

    saved = []
    for rec in raw_companies:
        parsed = parse_crustdata_company(rec)
        if parsed.get("name") or parsed.get("domain"):
            saved.append(upsert_company_from_crustdata(db, business, products, services, parsed))
    if saved:
        NotificationDispatcher.dispatch(
            db,
            business_id=business.id,
            title=f"{len(saved)} B2B target account(s) discovered",
            body=", ".join(c.name for c in saved[:3]),
            kind="info",
            link="/app/companies",
        )
    db.commit()
    return {"query": query, "company_count": len(saved), "company_ids": [c.id for c in saved]}


def _act_refresh_company_intelligence(db, business, data: CompanyRefreshIn, actor: str) -> dict:
    products = db.execute(select(BusinessProduct).where(BusinessProduct.business_id == business.id)).scalars().all()
    services = db.execute(select(BusinessService).where(BusinessService.business_id == business.id)).scalars().all()

    company = None
    if data.company_id:
        company = db.get(Company, data.company_id)
        if not company or company.business_id != business.id:
            raise ActionValidationError("Company not found in this workspace.")

    if is_configured(db, business.id, "crustdata"):
        from app.integrations.crustdata.client import CrustdataClient, CrustdataError

        domain = data.domain or (company.website.replace("https://", "").replace("http://", "").split("/")[0] if company and company.website else "")
        name = data.name or (company.name if company else "")
        if not domain and not name:
            raise ActionValidationError("company_id with website, domain, or name is required.")
        client = CrustdataClient(get_credentials(db, business.id, "crustdata")["api_key"])
        try:
            records = client.enrich(domains=[domain] if domain else None, names=[name] if not domain else None)
        except CrustdataError as exc:
            raise RuntimeError(str(exc)) from exc
        if not records:
            return {"refreshed": False, "detail": "Crustdata returned no match."}
        parsed = parse_crustdata_company(records[0])
        updated = upsert_company_from_crustdata(db, business, products, services, parsed, existing_company=company)
        db.commit()
        return {"refreshed": True, "company_id": updated.id, "fit_score": updated.fit_score}

    # Without Crustdata, deterministically recompute suitability against existing stored company fields
    if not company:
        raise RuntimeError("Crustdata is not connected and no existing company_id was supplied.")
    report = evaluate_company_suitability(business, products, services, {
        "name": company.name, "industry": company.industry, "hq": company.hq,
        "website": company.website, "description": company.description, "signals": company.signals or [],
    })
    company.fit_score = report["fit_score"]
    company.intelligence_report = report
    db.commit()
    return {"refreshed": True, "company_id": company.id, "fit_score": company.fit_score, "mode": "local_suitability"}


def _qualify_targets(db, business, data: OpportunityTargetIn) -> list[tuple[Opportunity, dict]]:
    if data.opportunity_id:
        opp = db.get(Opportunity, data.opportunity_id)
        if not opp or opp.business_id != business.id:
            raise ActionValidationError("Opportunity not found in this workspace.")
        targets = [opp]
    else:
        targets = db.execute(
            select(Opportunity).where(
                Opportunity.business_id == business.id,
                Opportunity.archived.is_(False),
                Opportunity.status.in_(["discovered", "under_review", "saved"]),
            )
        ).scalars().all()
    out = []
    for opp in targets:
        res = run_qualification(db, business, opp, weights=data.weights)
        out.append((opp, res))
    return out


def _act_qualify_opportunity(db, business, data: OpportunityTargetIn, actor: str) -> dict:
    results = _qualify_targets(db, business, data)
    eligible = [o.id for o, r in results if r["eligibility"] == "matched"]
    blocked = [o.id for o, r in results if r["eligibility"] == "not_matched"]
    for opp, res in results:
        if res["eligibility"] in ("matched", "needs_verification", "not_matched"):
            _create_unique_task(
                db,
                business_id=business.id,
                title=f"Review qualification: {opp.title[:140]}",
                kind="general",
                priority="high" if res["eligibility"] == "matched" else "medium",
                due_date=opp.deadline[:10] if opp.deadline else "",
                description=res.get("recommended_next_action") or res["explanation"],
                opportunity_id=opp.id,
            )
    if results:
        NotificationDispatcher.dispatch(
            db,
            business_id=business.id,
            title=f"Qualification completed for {len(results)} opportunity(ies)",
            body=f"{len(eligible)} eligible, {len(blocked)} blocked by mandatory criteria.",
            kind="agent",
            link="/app/opportunities",
        )
    db.commit()
    return {
        "evaluated": len(results),
        "eligible_count": len(eligible),
        "blocked_count": len(blocked),
        "results": [{"opportunity_id": o.id, "score": r["overall"], "eligibility": r["eligibility"]} for o, r in results],
    }


def _act_recheck_eligibility(db, business, data: OpportunityTargetIn, actor: str) -> dict:
    return _act_qualify_opportunity(db, business, data, actor)


def _act_calculate_fit_score(db, business, data: OpportunityTargetIn, actor: str) -> dict:
    results = _qualify_targets(db, business, data)
    return {
        "scored": len(results),
        "scores": [{"opportunity_id": o.id, "overall": r["overall"], "dimensions": r["dimensions"]} for o, r in results],
    }


def _act_identify_missing_requirements(db, business, data: OpportunityTargetIn, actor: str) -> dict:
    if data.opportunity_id:
        opp = db.get(Opportunity, data.opportunity_id)
        if not opp or opp.business_id != business.id:
            raise ActionValidationError("Opportunity not found in this workspace.")
        opps = [opp]
    else:
        opps = db.execute(
            select(Opportunity).where(Opportunity.business_id == business.id, Opportunity.archived.is_(False))
        ).scalars().all()
    created_tasks = 0
    gaps = []
    for opp in opps:
        match = db.execute(
            select(OpportunityMatch).where(
                OpportunityMatch.opportunity_id == opp.id, OpportunityMatch.business_id == business.id
            )
        ).scalars().first()
        missing = (match.missing_information if match else []) or []
        if missing:
            gaps.append({"opportunity_id": opp.id, "title": opp.title, "missing": missing})
            task = _create_unique_task(
                db,
                business_id=business.id,
                title=f"Missing requirements for {opp.title[:130]}",
                kind="reminder",
                priority="high",
                due_date=opp.deadline[:10] if opp.deadline else "",
                description="; ".join(missing[:5]),
                opportunity_id=opp.id,
            )
            if task:
                created_tasks += 1
    db.commit()
    return {"opportunities_with_gaps": len(gaps), "tasks_created": created_tasks, "gaps": gaps[:20]}


def _act_generate_proposal_draft(db, business, data: ProposalActionIn, actor: str) -> dict:
    opp = db.get(Opportunity, data.opportunity_id)
    if not opp or opp.business_id != business.id:
        raise ActionValidationError("Opportunity not found in this workspace.")
    if data.use_llm:
        sections, placeholders, engine = generate_sections(business, opp, db=db)
    else:
        sections, placeholders = build_sections(business, opp, db=db)
        engine = "template"

    proposal = Proposal(
        business_id=business.id,
        title=f"Proposal — {opp.title[:180]}",
        opportunity_id=opp.id,
        status="draft",
        sections=sections,
        placeholders=placeholders,
        generated_by=engine,
        created_by_name=actor or "Automation Engine",
        version=1,
    )
    db.add(proposal)
    db.flush()
    db.add(ProposalVersion(
        proposal_id=proposal.id, version=1, sections=sections,
        note="Generated by native automation workflow", author_name=actor or "Automation Engine",
    ))
    _create_unique_task(
        db,
        business_id=business.id,
        title=f"Review proposal draft: {opp.title[:130]}",
        kind="approval",
        priority="high",
        due_date=opp.deadline[:10] if opp.deadline else "",
        description=f"{len(placeholders)} open placeholder(s) require verification before approval.",
        opportunity_id=opp.id,
        proposal_id=proposal.id,
    )
    NotificationDispatcher.dispatch(
        db,
        business_id=business.id,
        title=f"Proposal draft ready: {opp.title[:120]}",
        body=f"{len(sections)} sections generated ({engine}); {len(placeholders)} placeholder(s) flagged.",
        kind="approval",
        link=f"/app/proposals/{proposal.id}",
    )
    db.commit()
    return {"proposal_id": proposal.id, "engine": engine, "placeholders": len(placeholders)}


def _act_regenerate_proposal(db, business, data: ProposalActionIn, actor: str) -> dict:
    if not data.proposal_id:
        raise ActionValidationError("proposal_id is required to regenerate a proposal.")
    proposal = db.get(Proposal, data.proposal_id)
    if not proposal or proposal.business_id != business.id:
        raise ActionValidationError("Proposal not found in this workspace.")
    opp = db.get(Opportunity, proposal.opportunity_id or data.opportunity_id)
    if not opp or opp.business_id != business.id:
        raise ActionValidationError("Linked opportunity not found.")
    sections, placeholders, engine = generate_sections(business, opp, db=db)
    proposal.sections = sections
    proposal.placeholders = placeholders
    proposal.generated_by = engine
    proposal.version = (proposal.version or 1) + 1
    db.add(ProposalVersion(
        proposal_id=proposal.id, version=proposal.version, sections=sections,
        note="Regenerated by native automation", author_name=actor or "Automation Engine",
    ))
    db.commit()
    return {"proposal_id": proposal.id, "version": proposal.version, "engine": engine}


def _act_create_proposal_review_task(db, business, data: ProposalActionIn, actor: str) -> dict:
    if not data.proposal_id:
        raise ActionValidationError("proposal_id is required.")
    proposal = db.get(Proposal, data.proposal_id)
    if not proposal or proposal.business_id != business.id:
        raise ActionValidationError("Proposal not found.")
    task = _create_unique_task(
        db,
        business_id=business.id,
        title=f"Review proposal: {proposal.title[:140]}",
        kind="approval",
        priority="high",
        proposal_id=proposal.id,
        opportunity_id=proposal.opportunity_id,
    )
    db.commit()
    return {"task_created": bool(task), "proposal_id": proposal.id}


def _act_create_lead(db, business, data: CreateLeadIn, actor: str) -> dict:
    if data.company_id:
        comp = db.get(Company, data.company_id)
        if not comp or comp.business_id != business.id:
            raise ActionValidationError("Company not found in this workspace.")
    lead = Lead(
        business_id=business.id,
        name=data.name[:160],
        company_name=data.company_name[:200],
        company_id=data.company_id,
        email=data.email[:255],
        phone=data.phone[:40],
        industry=data.industry[:120],
        location=data.location[:160],
        source=data.source[:80],
        stage=data.stage,
        notes=data.notes,
        last_interaction_at=utcnow_naive().isoformat(),
    )
    db.add(lead)
    db.commit()
    return {"lead_id": lead.id}


def _act_update_lead_stage(db, business, data: UpdateLeadStageIn, actor: str) -> dict:
    allowed = {"new", "researched", "qualified", "contacted", "meeting_scheduled", "proposal_sent", "negotiation", "won", "lost"}
    if data.stage not in allowed:
        raise ActionValidationError(f"Invalid stage '{data.stage}'.")
    lead = db.get(Lead, data.lead_id)
    if not lead or lead.business_id != business.id:
        raise ActionValidationError("Lead not found in this workspace.")
    prev = lead.stage
    lead.stage = data.stage
    NotificationDispatcher.audit(
        db, business.id, "lead.stage_changed", "lead", lead.id, actor_name=actor, meta={"from": prev, "to": data.stage}
    )
    db.commit()
    return {"lead_id": lead.id, "from_stage": prev, "to_stage": data.stage}


def _act_create_follow_up_task(db, business, data: FollowUpTaskIn, actor: str) -> dict:
    if data.lead_id:
        lead = db.get(Lead, data.lead_id)
        if not lead or lead.business_id != business.id:
            raise ActionValidationError("Lead not found in this workspace.")
        leads = [lead]
    else:
        horizon = (date.today() + timedelta(days=data.days)).isoformat()
        leads = [
            l for l in db.execute(select(Lead).where(Lead.business_id == business.id)).scalars().all()
            if l.stage not in ("won", "lost") and l.next_follow_up_at and l.next_follow_up_at[:10] <= horizon
        ]

    created = 0
    draft_messages = []
    for lead in leads:
        task = _create_unique_task(
            db,
            business_id=business.id,
            title=f"Follow up with {lead.name} ({lead.company_name or 'lead'})",
            kind="follow_up",
            priority="medium",
            due_date=(lead.next_follow_up_at or date.today().isoformat())[:10],
            description=f"Stage: {lead.stage}. Suggested next touchpoint ready for review.",
            lead_id=lead.id,
            assignee_name=lead.owner_name or data.assignee_name,
        )
        if task:
            created += 1
            draft_messages.append({
                "lead_id": lead.id,
                "lead_name": lead.name,
                "suggested_message": (
                    f"Hi {lead.name}, following up regarding {business.name}'s {business.industry or 'solutions'} "
                    f"capabilities for {lead.company_name or 'your team'}. Would you be open to a brief call this week?"
                ),
            })
    if created:
        NotificationDispatcher.dispatch(
            db,
            business_id=business.id,
            title=f"{created} CRM follow-up task(s) queued",
            body="Suggested follow-up messages are ready for human review before any external email is sent.",
            kind="info",
            link="/app/tasks",
        )
    db.commit()
    return {"tasks_created": created, "suggested_messages": draft_messages}


def _act_update_follow_up_date(db, business, data: UpdateFollowUpDateIn, actor: str) -> dict:
    lead = db.get(Lead, data.lead_id)
    if not lead or lead.business_id != business.id:
        raise ActionValidationError("Lead not found in this workspace.")
    lead.next_follow_up_at = data.next_follow_up_at[:40]
    db.commit()
    return {"lead_id": lead.id, "next_follow_up_at": lead.next_follow_up_at}


def _act_scan_deadlines(db, business, data: DeadlineScanIn, actor: str) -> dict:
    thresholds = sorted(set(data.thresholds or [30, 15, 7, 3, 1]))
    if data.days is not None:
        thresholds = [data.days]
    today = date.today()
    opps = db.execute(
        select(Opportunity).where(Opportunity.business_id == business.id, Opportunity.archived.is_(False))
    ).scalars().all()

    created = 0
    matched_windows = []
    for opp in opps:
        if not opp.deadline:
            continue
        try:
            dl_date = date.fromisoformat(opp.deadline[:10])
        except ValueError:
            continue
        remaining = (dl_date - today).days
        if remaining < 0:
            continue
        applicable = [t for t in thresholds if remaining <= t]
        if not applicable:
            continue
        tightest = min(applicable)
        priority = "high" if tightest <= 7 else "medium"
        title = f"Tender deadline ({tightest}d window): {opp.title[:135]}"
        task = _create_unique_task(
            db,
            business_id=business.id,
            title=title,
            kind="reminder",
            priority=priority,
            due_date=opp.deadline[:10],
            description=f"Submission closes on {opp.deadline[:10]} ({remaining} day(s) left).",
            opportunity_id=opp.id,
            assignee_name=data.assignee_name,
        )
        if task:
            created += 1
            matched_windows.append({"opportunity_id": opp.id, "days_left": remaining, "window": tightest})
    if created:
        NotificationDispatcher.dispatch(
            db,
            business_id=business.id,
            title=f"{created} deadline reminder(s) created",
            body="Check Tasks and Calendar for upcoming tender submission dates.",
            kind="deadline",
            link="/app/calendar",
        )
    db.commit()
    return {"reminders_created": created, "thresholds": thresholds, "matched": matched_windows}


def _act_identify_expiring_opportunities(db, business, data: EmptyActionIn, actor: str) -> dict:
    today_iso = date.today().isoformat()
    opps = db.execute(
        select(Opportunity).where(
            Opportunity.business_id == business.id,
            Opportunity.archived.is_(False),
            Opportunity.status.in_(["discovered", "saved"]),
        )
    ).scalars().all()
    archived = 0
    for opp in opps:
        if opp.deadline and opp.deadline[:10] < today_iso:
            opp.status = "archived"
            opp.archived = True
            archived += 1
    db.commit()
    return {"archived_expired": archived}


def _act_notify(db, business, data: NotifyActionIn, actor: str) -> dict:
    note = NotificationDispatcher.dispatch(
        db,
        business_id=business.id,
        title=data.title,
        body=data.message,
        kind=data.kind,
        link=data.link,
    )
    db.commit()
    return {"notification_id": note.id if note else None}


def _act_request_human_approval(db, business, data: RequestApprovalIn, actor: str) -> dict:
    req = ApprovalManager.request_approval(
        db,
        business_id=business.id,
        action_type=data.action_type,
        title=data.title or f"Approve {data.action_type}",
        reason=data.reason,
        related_entity_type=data.related_entity_type,
        related_entity_id=data.related_entity_id,
        proposed_payload=data.proposed_payload,
        evidence_links=data.evidence_links,
        risks=data.risks,
        requested_by=actor or "Automation Engine",
    )
    return {"approval_id": req.id, "status": req.status, "payload_hash": req.payload_hash}


def _act_approve_action(db, business, data: ApprovalDecisionIn, actor: str) -> dict:
    req, exec_result = ApprovalManager.approve(
        db, business_id=business.id, approval_id=data.approval_id,
        reviewer_name=actor or "Reviewer", comment=data.comment, execute_now=data.execute_now,
    )
    return {"approval_id": req.id, "status": req.status, "execution": exec_result}


def _act_reject_action(db, business, data: ApprovalDecisionIn, actor: str) -> dict:
    req = ApprovalManager.reject(
        db, business_id=business.id, approval_id=data.approval_id,
        reviewer_name=actor or "Reviewer", comment=data.comment,
    )
    return {"approval_id": req.id, "status": req.status}


def _act_execute_approved_action(db, business, data: ApprovalDecisionIn, actor: str) -> dict:
    res = ApprovalManager.execute_approved(db, business_id=business.id, approval_id=data.approval_id, actor_name=actor)
    return {"approval_id": data.approval_id, "executed": True, "result": res}


def _act_weekly_bd_report(db, business, data: EmptyActionIn, actor: str) -> dict:
    since = utcnow_naive() - timedelta(days=7)
    today_iso = date.today().isoformat()
    horizon_iso = (date.today() + timedelta(days=14)).isoformat()

    opps = db.execute(select(Opportunity).where(Opportunity.business_id == business.id)).scalars().all()
    companies = db.execute(select(Company).where(Company.business_id == business.id)).scalars().all()
    leads = db.execute(select(Lead).where(Lead.business_id == business.id)).scalars().all()
    proposals = db.execute(select(Proposal).where(Proposal.business_id == business.id)).scalars().all()
    approvals = db.execute(select(ApprovalRequest).where(ApprovalRequest.business_id == business.id)).scalars().all()
    runs = db.execute(select(WorkflowRun).where(WorkflowRun.business_id == business.id)).scalars().all()
    jobs = db.execute(select(AutomationJob).where(AutomationJob.business_id == business.id)).scalars().all()

    new_opps = [o for o in opps if o.created_at and o.created_at >= since]
    relevant_opps = [o for o in opps if o.eligibility in ("matched", "needs_verification")]
    high_fit_opps = [o for o in opps if o.eligibility == "matched" and (o.match_score or 0) >= 75]
    rejected_opps = [o for o in opps if o.eligibility == "not_matched"]
    upcoming_deadlines = [o for o in opps if o.deadline and today_iso <= o.deadline[:10] <= horizon_iso and not o.archived]
    pending_approvals = [a for a in approvals if a.status == "pending"]
    completed_runs = [r for r in runs if r.status == "completed" and r.created_at and r.created_at >= since]
    failed_jobs = [j for j in jobs if j.status == "failed"]

    report = {
        "period": "last_7_days",
        "generated_at": utcnow_naive().isoformat(),
        "new_opportunities_discovered": len(new_opps),
        "relevant_opportunities": len(relevant_opps),
        "high_fit_opportunities": len(high_fit_opps),
        "opportunities_rejected_count": len(rejected_opps),
        "upcoming_deadlines": [{"id": o.id, "title": o.title, "deadline": o.deadline} for o in upcoming_deadlines[:10]],
        "b2b_companies_discovered": len([c for c in companies if c.created_at and c.created_at >= since]),
        "leads_created": len([l for l in leads if l.created_at and l.created_at >= since]),
        "proposals_drafted": len([p for p in proposals if p.created_at and p.created_at >= since]),
        "pending_approvals": len(pending_approvals),
        "completed_workflow_runs": len(completed_runs),
        "failed_jobs": len(failed_jobs),
        "recommended_next_actions": [
            f"Review {len(pending_approvals)} pending approval(s)" if pending_approvals else "No pending approvals",
            f"Track {len(upcoming_deadlines)} upcoming tender deadline(s)" if upcoming_deadlines else "No deadlines in the next 14 days",
            f"Inspect {len(failed_jobs)} failed automation job(s)" if failed_jobs else "All automation jobs healthy",
        ],
    }
    NotificationDispatcher.dispatch(
        db,
        business_id=business.id,
        title="Weekly Business Development Report ready",
        body=(
            f"New opportunities: {report['new_opportunities_discovered']}, High-fit: {report['high_fit_opportunities']}, "
            f"Pending approvals: {report['pending_approvals']}, Failed jobs: {report['failed_jobs']}."
        ),
        kind="info",
        link="/app/analytics",
    )
    db.commit()
    return report


def _act_proposal_approval_check(db, business, data: EmptyActionIn, actor: str) -> dict:
    pending = db.execute(
        select(Proposal).where(
            Proposal.business_id == business.id,
            Proposal.status.in_(["draft", "pending_approval"]),
        )
    ).scalars().all()
    if pending:
        NotificationDispatcher.dispatch(
            db,
            business_id=business.id,
            title="Proposals awaiting human approval",
            body=f"{len(pending)} proposal(s) require human review before submission.",
            kind="approval",
            link="/app/proposals",
        )
        db.commit()
    return {"pending_proposals": len(pending)}


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

class ActionSpec:
    def __init__(self, schema: type[BaseModel], handler: Callable):
        self.schema = schema
        self.handler = handler


class ActionRegistry:
    _ACTIONS: dict[str, ActionSpec] = {
        # Discovery
        "discover_tenders": ActionSpec(DiscoveryActionIn, _act_discover_tenders),
        "discover_rfps": ActionSpec(DiscoveryActionIn, _act_discover_rfps),
        "discover_grants": ActionSpec(DiscoveryActionIn, _act_discover_grants),
        "discover_b2b_companies": ActionSpec(DiscoveryActionIn, _act_discover_b2b_companies),
        "refresh_company_intelligence": ActionSpec(CompanyRefreshIn, _act_refresh_company_intelligence),
        # Qualification
        "qualify_opportunity": ActionSpec(OpportunityTargetIn, _act_qualify_opportunity),
        "recheck_eligibility": ActionSpec(OpportunityTargetIn, _act_recheck_eligibility),
        "calculate_fit_score": ActionSpec(OpportunityTargetIn, _act_calculate_fit_score),
        "identify_missing_requirements": ActionSpec(OpportunityTargetIn, _act_identify_missing_requirements),
        # Proposal
        "generate_proposal_draft": ActionSpec(ProposalActionIn, _act_generate_proposal_draft),
        "regenerate_proposal": ActionSpec(ProposalActionIn, _act_regenerate_proposal),
        "create_proposal_review_task": ActionSpec(ProposalActionIn, _act_create_proposal_review_task),
        # CRM
        "create_lead": ActionSpec(CreateLeadIn, _act_create_lead),
        "update_lead_stage": ActionSpec(UpdateLeadStageIn, _act_update_lead_stage),
        "create_follow_up_task": ActionSpec(FollowUpTaskIn, _act_create_follow_up_task),
        "update_follow_up_date": ActionSpec(UpdateFollowUpDateIn, _act_update_follow_up_date),
        # Deadlines
        "scan_deadlines": ActionSpec(DeadlineScanIn, _act_scan_deadlines),
        "create_deadline_reminders": ActionSpec(DeadlineScanIn, _act_scan_deadlines),
        "identify_expiring_opportunities": ActionSpec(EmptyActionIn, _act_identify_expiring_opportunities),
        # Notifications
        "notify_dashboard": ActionSpec(NotifyActionIn, _act_notify),
        "create_in_app_notification": ActionSpec(NotifyActionIn, _act_notify),
        "notify_assigned_user": ActionSpec(NotifyActionIn, _act_notify),
        # Approvals
        "request_human_approval": ActionSpec(RequestApprovalIn, _act_request_human_approval),
        "approve_action": ActionSpec(ApprovalDecisionIn, _act_approve_action),
        "reject_action": ActionSpec(ApprovalDecisionIn, _act_reject_action),
        "execute_approved_action": ActionSpec(ApprovalDecisionIn, _act_execute_approved_action),
        # Reporting & backward-compatible local workflow action names
        "generate_weekly_bd_report": ActionSpec(EmptyActionIn, _act_weekly_bd_report),
        "qualify_opportunities": ActionSpec(OpportunityTargetIn, _act_qualify_opportunity),
        "follow_up_leads": ActionSpec(FollowUpTaskIn, _act_create_follow_up_task),
        "scan_missing_documents": ActionSpec(OpportunityTargetIn, _act_identify_missing_requirements),
        "proposal_approval": ActionSpec(EmptyActionIn, _act_proposal_approval_check),
        "update_opportunity_statuses": ActionSpec(EmptyActionIn, _act_identify_expiring_opportunities),
        "discover": ActionSpec(DiscoveryActionIn, _act_discover_tenders),
        "discover_procurement": ActionSpec(DiscoveryActionIn, _act_discover_tenders),
        "discover_b2b": ActionSpec(DiscoveryActionIn, _act_discover_b2b_companies),
        "notify": ActionSpec(NotifyActionIn, _act_notify),
    }

    @classmethod
    def supported_actions(cls) -> list[str]:
        return sorted(cls._ACTIONS.keys())

    @classmethod
    def has_action(cls, action_type: str) -> bool:
        return action_type in cls._ACTIONS

    @classmethod
    def execute(cls, db, business, action_type: str, params: dict | None = None, actor_name: str = "Automation Engine") -> dict:
        if not action_type or action_type not in cls._ACTIONS:
            raise UnknownActionError(f"Unsupported automation action: '{action_type}'.")
        spec = cls._ACTIONS[action_type]
        clean_params = {k: v for k, v in (params or {}).items() if k != "type" and not str(k).startswith("_")}
        try:
            validated = spec.schema.model_validate(clean_params)
        except ValidationError as exc:
            raise ActionValidationError(f"Invalid parameters for '{action_type}': {exc.errors()[0]['msg']}") from exc
        return spec.handler(db, business, validated, actor_name)
