from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_workspace
from app.api.serialize import evidence_out, match_out, opportunity_out, proposal_out
from app.database.database import get_db
from app.integrations.olostep.client import OlostepClient, OlostepError
from app.models import (
    AuditLog,
    EvidenceRecord,
    Lead,
    Opportunity,
    OpportunityMatch,
    OpportunityRequirement,
    OpportunitySource,
    Proposal,
)
from app.schemas.opportunity import OpportunityCreateIn, StatusIn
from app.services.discovery_service import filter_opportunities
from app.services.extraction_service import extract_opportunity_from_source
from app.services.integration_service import get_credentials, is_configured
from app.services.opportunity_service import run_qualification

router = APIRouter(prefix="/opportunities", tags=["opportunities"])


def _parse_iso(val: str, name: str) -> date | None:
    if not val:
        return None
    try:
        return date.fromisoformat(val.strip()[:10])
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"{name} must be a valid YYYY-MM-DD date.") from exc


@router.get("")
def list_opportunities(
    search: str = "",
    keywords: str = "",
    status_filter: str = Query(default="", alias="status"),
    category: str = "",
    opportunity_type: str = "",
    industry: str = "",
    product_service: str = "",
    location: str = "",
    eligibility: str = "",
    min_score: int = 0,
    budget_min: float | None = None,
    budget_max: float | None = None,
    deadline_from: str = "",
    deadline_to: str = "",
    deadline_before: str = "",
    published_from: str = "",
    published_to: str = "",
    source: str = "",
    sort: str = "recent",
    page: int = 1,
    page_size: int = 20,
    include_archived: bool = False,
    workspace=Depends(get_workspace),
    db: Session = Depends(get_db),
):
    if budget_min is not None and budget_min < 0:
        raise HTTPException(status_code=422, detail="budget_min cannot be negative.")
    if budget_max is not None and budget_max < 0:
        raise HTTPException(status_code=422, detail="budget_max cannot be negative.")
    if budget_min is not None and budget_max is not None and budget_min > budget_max:
        raise HTTPException(status_code=422, detail="budget_min cannot exceed budget_max.")
    if min_score < 0 or min_score > 100:
        raise HTTPException(status_code=422, detail="min_score must be between 0 and 100.")
    dl_from_d = _parse_iso(deadline_from, "deadline_from")
    dl_to_d = _parse_iso(deadline_to or deadline_before, "deadline_to")
    if dl_from_d and dl_to_d and dl_from_d > dl_to_d:
        raise HTTPException(status_code=422, detail="deadline_from cannot be after deadline_to.")
    pub_from_d = _parse_iso(published_from, "published_from")
    pub_to_d = _parse_iso(published_to, "published_to")
    if pub_from_d and pub_to_d and pub_from_d > pub_to_d:
        raise HTTPException(status_code=422, detail="published_from cannot be after published_to.")

    business, _ = workspace
    stmt = select(Opportunity).where(Opportunity.business_id == business.id)
    if not include_archived:
        stmt = stmt.where(Opportunity.archived.is_(False))
    all_rows = db.execute(stmt).scalars().all()

    params = {
        "industry": industry,
        "product_service": product_service,
        "location": location,
        "opportunity_type": opportunity_type or category,
        "keywords": keywords or search,
        "status": status_filter,
        "eligibility": eligibility,
        "min_score": min_score,
        "source": source,
        "budget_min": budget_min,
        "budget_max": budget_max,
        "deadline_from": deadline_from,
        "deadline_to": deadline_to or deadline_before,
        "published_from": published_from,
        "published_to": published_to,
    }
    rows = filter_opportunities(all_rows, params)

    if sort == "deadline":
        rows = sorted(rows, key=lambda o: o.deadline or "9999")
    elif sort == "budget":
        rows = sorted(rows, key=lambda o: o.budget_max or o.budget_min or 0, reverse=True)
    elif sort == "relevance":
        rows = sorted(rows, key=lambda o: o.match_score or 0, reverse=True)
    elif sort == "published_at":
        rows = sorted(rows, key=lambda o: o.published_at or "", reverse=True)
    else:
        rows = sorted(rows, key=lambda o: o.created_at, reverse=True)

    total = len(rows)
    page = max(1, page)
    page_size = min(max(1, page_size), 100)
    start = (page - 1) * page_size
    items = rows[start:start + page_size]
    categories = sorted({o.category for o in all_rows if o.category})
    sources = sorted({o.source_name for o in all_rows if o.source_name})
    industries = sorted({o.industry for o in all_rows if o.industry})
    return {
        "items": [opportunity_out(o) for o in items],
        "total": total,
        "page": page,
        "page_size": page_size,
        "facets": {"categories": categories, "sources": sources, "industries": industries},
    }


@router.post("", status_code=201)
def create_opportunity(payload: OpportunityCreateIn, workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    opp = Opportunity(business_id=business.id, status="discovered", **payload.model_dump())
    db.add(opp)
    db.flush()
    db.add(OpportunitySource(
        opportunity_id=opp.id, provider="manual", url=opp.source_url,
        title=opp.title, retrieved_at=datetime.utcnow().isoformat(),
    ))
    db.add(AuditLog(business_id=business.id, action="opportunity.created", entity="opportunity", entity_id=opp.id))
    db.commit()
    return opportunity_out(opp)


@router.get("/{opportunity_id}")
def get_opportunity(opportunity_id: str, workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    opp = db.get(Opportunity, opportunity_id)
    if not opp or opp.business_id != business.id:
        raise HTTPException(status_code=404, detail="Opportunity not found.")
    requirements = db.execute(
        select(OpportunityRequirement).where(OpportunityRequirement.opportunity_id == opp.id)
    ).scalars().all()
    match = db.execute(
        select(OpportunityMatch).where(
            OpportunityMatch.opportunity_id == opp.id, OpportunityMatch.business_id == business.id
        )
    ).scalars().first()
    evidence = db.execute(
        select(EvidenceRecord).where(
            EvidenceRecord.business_id == business.id, EvidenceRecord.opportunity_id == opp.id
        ).order_by(EvidenceRecord.created_at.desc())
    ).scalars().all()
    sources = db.execute(
        select(OpportunitySource).where(OpportunitySource.opportunity_id == opp.id)
    ).scalars().all()
    proposals = db.execute(
        select(Proposal).where(Proposal.business_id == business.id, Proposal.opportunity_id == opp.id)
    ).scalars().all()
    activity = db.execute(
        select(AuditLog).where(AuditLog.business_id == business.id, AuditLog.entity_id == opp.id)
        .order_by(AuditLog.created_at.desc()).limit(20)
    ).scalars().all()
    return {
        **opportunity_out(opp, requirements=requirements, detail=True),
        "match": match_out(match),
        "evidence": [evidence_out(e) for e in evidence],
        "sources": [
            {"id": s.id, "provider": s.provider, "url": s.url, "title": s.title,
             "published_at": s.published_at, "retrieved_at": s.retrieved_at}
            for s in sources
        ],
        "proposals": [proposal_out(p) for p in proposals],
        "activity": [
            {"id": a.id, "action": a.action, "at": a.created_at.isoformat(), "actor": a.actor_name or "System"}
            for a in activity
        ],
    }


@router.post("/{opportunity_id}/qualify")
def qualify(opportunity_id: str, payload: dict | None = None, workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    opp = db.get(Opportunity, opportunity_id)
    if not opp or opp.business_id != business.id:
        raise HTTPException(status_code=404, detail="Opportunity not found.")
    weights = (payload or {}).get("weights") if isinstance(payload, dict) else None
    result = run_qualification(db, business, opp, weights=weights)
    db.add(AuditLog(
        business_id=business.id, action="opportunity.qualified", entity="opportunity", entity_id=opp.id,
        meta={"score": result["overall"], "eligibility": result["eligibility"]},
    ))
    db.commit()
    return {
        "match": {
            "id": result["id"],
            "overall": result["overall"],
            "product_score": result["product_score"],
            "location_score": result["location_score"],
            "eligibility_score": result["eligibility_score"],
            "capability_score": result["capability_score"],
            "deadline_score": result["deadline_score"],
            "eligibility": result["eligibility"],
            "explanation": result["explanation"],
            "matched_requirements": result["matched_requirements"],
            "failed_requirements": result["failed_requirements"],
            "missing_documents": result["missing_documents"],
            "missing_information": result["missing_information"],
            "recommendations": result["recommendations"],
            "recommended_next_action": result["recommended_next_action"],
            "dimensions": result["dimensions"],
            "checks": result["checks"],
            "engine": result["engine"],
        },
        "opportunity": opportunity_out(opp),
    }


@router.post("/{opportunity_id}/save")
def save_opportunity(opportunity_id: str, workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    opp = db.get(Opportunity, opportunity_id)
    if not opp or opp.business_id != business.id:
        raise HTTPException(status_code=404, detail="Opportunity not found.")
    opp.status = "saved" if opp.status == "discovered" else opp.status
    db.commit()
    return opportunity_out(opp)


@router.patch("/{opportunity_id}/status")
def update_status(opportunity_id: str, payload: StatusIn, workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    opp = db.get(Opportunity, opportunity_id)
    if not opp or opp.business_id != business.id:
        raise HTTPException(status_code=404, detail="Opportunity not found.")
    allowed = {"discovered", "saved", "under_review", "qualified", "proposal_prepared", "submitted", "won", "lost", "archived"}
    if payload.status not in allowed:
        raise HTTPException(status_code=422, detail=f"Status must be one of: {', '.join(sorted(allowed))}")
    opp.status = payload.status
    if payload.status == "archived":
        opp.archived = True
    db.add(AuditLog(business_id=business.id, action=f"opportunity.status.{payload.status}",
                    entity="opportunity", entity_id=opp.id))
    db.commit()
    return opportunity_out(opp)


@router.post("/{opportunity_id}/requirements", status_code=201)
def add_requirement(opportunity_id: str, payload: dict, workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    opp = db.get(Opportunity, opportunity_id)
    if not opp or opp.business_id != business.id:
        raise HTTPException(status_code=404, detail="Opportunity not found.")
    if not payload.get("label"):
        raise HTTPException(status_code=422, detail="A requirement label is required.")
    req = OpportunityRequirement(
        opportunity_id=opp.id,
        label=payload["label"],
        value=payload.get("value", ""),
        kind=payload.get("kind", "capability"),
        mandatory=bool(payload.get("mandatory", False)),
        category=payload.get("category", ""),
    )
    db.add(req)
    db.commit()
    return {"id": req.id, "label": req.label, "value": req.value, "kind": req.kind,
            "mandatory": req.mandatory, "category": req.category}


@router.post("/{opportunity_id}/convert-to-lead")
def convert_to_lead(opportunity_id: str, workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    opp = db.get(Opportunity, opportunity_id)
    if not opp or opp.business_id != business.id:
        raise HTTPException(status_code=404, detail="Opportunity not found.")
    lead = Lead(
        business_id=business.id,
        name=opp.organization or "Buyer contact",
        company_name=opp.organization,
        industry=opp.industry,
        location=opp.location,
        source=opp.source_name or "opportunity",
        stage="researched",
        notes=f"Created from opportunity: {opp.title}",
    )
    db.add(lead)
    db.commit()
    return {"id": lead.id, "detail": "Lead created from opportunity."}


EVIDENCE_STATUSES = {"verified", "extracted", "needs_review", "missing", "conflicting", "sample"}


@router.post("/{opportunity_id}/evidence", status_code=201)
def add_evidence(
    opportunity_id: str,
    payload: dict,
    workspace=Depends(get_workspace),
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    business, _ = workspace
    opp = db.get(Opportunity, opportunity_id)
    if not opp or opp.business_id != business.id:
        raise HTTPException(status_code=404, detail="Opportunity not found.")
    field = (payload.get("field") or "").strip()
    if not field:
        raise HTTPException(status_code=422, detail="Field name is required.")
    status = (payload.get("status") or "verified").strip()
    if status not in EVIDENCE_STATUSES:
        raise HTTPException(status_code=422, detail=f"Status must be one of: {', '.join(sorted(EVIDENCE_STATUSES))}")
    now = datetime.utcnow().isoformat()
    record = EvidenceRecord(
        business_id=business.id,
        opportunity_id=opp.id,
        field=field[:120],
        value=str(payload.get("value") or "")[:2000],
        source_url=str(payload.get("source_url") or opp.source_url or "")[:700],
        quote=str(payload.get("quote") or "")[:1000],
        retrieved_at=now,
        last_checked_at=now,
        status=status,
        provider=str(payload.get("provider") or "manual")[:60],
        confidence=1.0 if status == "verified" else None,
        is_ai_interpreted=bool(payload.get("is_ai_interpreted", False)),
        history=[{"at": now, "actor": user.full_name or "User", "to_status": status, "to_value": str(payload.get("value") or ""), "note": "Recorded manually"}],
    )
    db.add(record)
    db.add(AuditLog(business_id=business.id, actor_name=user.full_name, action="evidence.created", entity="opportunity", entity_id=opp.id, meta={"field": field, "status": status}))
    db.commit()
    return evidence_out(record)


@router.patch("/{opportunity_id}/evidence/{evidence_id}")
def update_evidence(
    opportunity_id: str,
    evidence_id: str,
    payload: dict,
    workspace=Depends(get_workspace),
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    business, _ = workspace
    opp = db.get(Opportunity, opportunity_id)
    if not opp or opp.business_id != business.id:
        raise HTTPException(status_code=404, detail="Opportunity not found.")
    record = db.get(EvidenceRecord, evidence_id)
    if not record or record.business_id != business.id or record.opportunity_id != opp.id:
        raise HTTPException(status_code=404, detail="Evidence record not found.")

    now = datetime.utcnow().isoformat()
    next_status = payload.get("status", record.status)
    if next_status not in EVIDENCE_STATUSES:
        raise HTTPException(status_code=422, detail=f"Status must be one of: {', '.join(sorted(EVIDENCE_STATUSES))}")

    next_value = payload["value"] if "value" in payload and payload["value"] is not None else record.value
    note = str(payload.get("note") or "").strip()

    history = list(record.history or [])
    history.append({
        "at": now,
        "actor": user.full_name or "User",
        "from_status": record.status,
        "to_status": next_status,
        "from_value": record.value,
        "to_value": str(next_value),
        "note": note or f"Status updated to {next_status}",
    })
    record.status = next_status
    record.value = str(next_value)
    record.last_checked_at = now
    record.history = history
    if next_status == "verified":
        opp.last_verified_at = now

    db.add(AuditLog(
        business_id=business.id,
        actor_name=user.full_name,
        action=f"evidence.{next_status}",
        entity="opportunity",
        entity_id=opp.id,
        meta={"field": record.field, "evidence_id": record.id},
    ))
    db.commit()
    return evidence_out(record)


@router.post("/{opportunity_id}/recheck-source")
def recheck_source(
    opportunity_id: str,
    workspace=Depends(get_workspace),
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    business, _ = workspace
    opp = db.get(Opportunity, opportunity_id)
    if not opp or opp.business_id != business.id:
        raise HTTPException(status_code=404, detail="Opportunity not found.")
    if not opp.source_url or "sample.opportunityos.dev" in opp.source_url:
        raise HTTPException(status_code=400, detail="Source recheck is only available for live external source URLs.")
    if not is_configured(db, business.id, "olostep"):
        raise HTTPException(status_code=503, detail="Olostep is not connected. Configure an Olostep API key to recheck live sources.")

    creds = get_credentials(db, business.id, "olostep")
    try:
        scrape_res = OlostepClient(creds["api_key"]).scrape(opp.source_url, formats=["markdown", "text"])
    except OlostepError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    result = scrape_res.get("result") or scrape_res
    raw_text = (result.get("markdown_content") or result.get("text_content") or "").strip()
    extracted = extract_opportunity_from_source(
        raw_text=raw_text,
        source_url=opp.source_url,
        fallback_title=opp.title,
        fallback_description=opp.description,
        default_industry=opp.industry,
        default_location=opp.location,
        provider="olostep",
        scrape_error="" if raw_text else "Source returned empty content.",
        db=db,
        business_id=business.id,
    )
    now = extracted["retrieved_at"]
    existing_records = db.execute(
        select(EvidenceRecord).where(EvidenceRecord.business_id == business.id, EvidenceRecord.opportunity_id == opp.id)
    ).scalars().all()
    by_field = {e.field: e for e in existing_records}

    updated_count = 0
    conflicts = 0
    for ev in extracted["evidence"]:
        cur = by_field.get(ev["field"])
        if cur:
            history = list(cur.history or [])
            if cur.value and ev["value"] and cur.value.strip().lower() != ev["value"].strip().lower() and ev["status"] != "missing":
                conflicts += 1
                history.append({
                    "at": now,
                    "actor": user.full_name or "Source recheck",
                    "from_status": cur.status,
                    "to_status": "conflicting",
                    "from_value": cur.value,
                    "to_value": ev["value"],
                    "note": f"Recheck found a different value: {ev['value'][:120]}",
                })
                cur.status = "conflicting"
                cur.quote = f"Previous: {cur.value[:200]} | Recheck: {ev['quote'][:300]}"
            else:
                history.append({
                    "at": now,
                    "actor": user.full_name or "Source recheck",
                    "from_status": cur.status,
                    "to_status": cur.status,
                    "note": "Source rechecked — value unchanged",
                })
            cur.last_checked_at = now
            cur.history = history
            updated_count += 1
        else:
            db.add(EvidenceRecord(
                business_id=business.id,
                opportunity_id=opp.id,
                field=ev["field"],
                value=ev["value"],
                source_url=ev["source_url"],
                quote=ev["quote"],
                retrieved_at=now,
                last_checked_at=now,
                status=ev["status"],
                provider="olostep",
                confidence=ev["confidence"],
                is_ai_interpreted=ev["is_ai_interpreted"],
                history=[{"at": now, "actor": user.full_name or "Source recheck", "to_status": ev["status"], "note": "Discovered on recheck"}],
            ))
            updated_count += 1

    opp.last_verified_at = now
    db.add(AuditLog(
        business_id=business.id,
        actor_name=user.full_name,
        action="opportunity.source_rechecked",
        entity="opportunity",
        entity_id=opp.id,
        meta={"updated": updated_count, "conflicts": conflicts},
    ))
    db.commit()
    return {"checked_at": now, "updated": updated_count, "conflicts": conflicts}
