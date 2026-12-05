from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.intelligence_agent import run as run_intelligence
from app.agents.base import AgentContext, IntegrationNotConfigured, StepLog
from app.api.deps import get_workspace
from app.api.serialize import company_out, evidence_out, iso, lead_out, opportunity_out
from app.database.database import get_db
from app.models import (
    Agent,
    AuditLog,
    BusinessProduct,
    BusinessService,
    Company,
    EvidenceRecord,
    Lead,
    Opportunity,
)
from app.schemas.company import CompanyIn, CompanyUpdateIn
from app.services.b2b_discovery_service import evaluate_company_suitability
from app.services.integration_service import is_configured

router = APIRouter(prefix="/companies", tags=["companies"])


@router.get("")
def list_companies(
    search: str = "",
    industry: str = "",
    location: str = "",
    workspace=Depends(get_workspace),
    db: Session = Depends(get_db),
):
    business, _ = workspace
    stmt = select(Company).where(Company.business_id == business.id)
    if industry:
        stmt = stmt.where(Company.industry == industry)
    if search:
        like = f"%{search}%"
        stmt = stmt.where(Company.name.ilike(like) | Company.description.ilike(like))
    rows = sorted(db.execute(stmt).scalars().all(), key=lambda c: c.created_at, reverse=True)
    if location:
        rows = [c for c in rows if location.lower() in (c.hq or "").lower()]
    return {
        "items": [company_out(c) for c in rows],
        "total": len(rows),
        "industries": sorted({c.industry for c in rows if c.industry}),
        "crustdata_connected": is_configured(db, business.id, "crustdata"),
    }


@router.post("", status_code=201)
def create_company(payload: CompanyIn, workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    company = Company(
        business_id=business.id,
        data_confidence="user_provided",
        **payload.model_dump(),
    )
    db.add(company)
    db.commit()
    return company_out(company)


@router.get("/{company_id}")
def get_company(company_id: str, workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    company = db.get(Company, company_id)
    if not company or company.business_id != business.id:
        raise HTTPException(status_code=404, detail="Company not found.")
    leads = db.execute(select(Lead).where(Lead.business_id == business.id, Lead.company_id == company.id)).scalars().all()
    if not leads and company.name:
        leads = db.execute(
            select(Lead).where(Lead.business_id == business.id, Lead.company_name == company.name)
        ).scalars().all()
    opps = db.execute(
        select(Opportunity).where(Opportunity.business_id == business.id, Opportunity.organization == company.name)
    ).scalars().all()
    evidence = db.execute(
        select(EvidenceRecord).where(
            EvidenceRecord.business_id == business.id,
            EvidenceRecord.company_id == company.id,
        ).order_by(EvidenceRecord.created_at.desc())
    ).scalars().all()
    return {
        **company_out(company),
        "leads": [lead_out(l) for l in leads],
        "opportunities": [opportunity_out(o) for o in opps],
        "evidence": [evidence_out(e) for e in evidence],
        "crustdata_connected": is_configured(db, business.id, "crustdata"),
    }


@router.put("/{company_id}")
def update_company(company_id: str, payload: CompanyUpdateIn, workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    company = db.get(Company, company_id)
    if not company or company.business_id != business.id:
        raise HTTPException(status_code=404, detail="Company not found.")
    for key, value in payload.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(company, key, value)
    db.commit()
    return company_out(company)


@router.post("/{company_id}/enrich")
def enrich_company(company_id: str, workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    company = db.get(Company, company_id)
    if not company or company.business_id != business.id:
        raise HTTPException(status_code=404, detail="Company not found.")
    agent = db.execute(
        select(Agent).where(Agent.business_id == business.id, Agent.key == "intelligence")
    ).scalars().first()
    if not agent:
        raise HTTPException(status_code=503, detail="Intelligence agent is not provisioned for this workspace.")
    ctx = AgentContext(db, business, agent, {"company_id": company.id}, StepLog())
    try:
        run_intelligence(ctx)
    except IntegrationNotConfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.refresh(company)
    return company_out(company)


@router.post("/{company_id}/report")
def generate_company_report(company_id: str, workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    company = db.get(Company, company_id)
    if not company or company.business_id != business.id:
        raise HTTPException(status_code=404, detail="Company not found.")
    products = db.execute(select(BusinessProduct).where(BusinessProduct.business_id == business.id)).scalars().all()
    services = db.execute(select(BusinessService).where(BusinessService.business_id == business.id)).scalars().all()
    report = evaluate_company_suitability(business, products, services, {
        "name": company.name,
        "industry": company.industry,
        "hq": company.hq,
        "website": company.website,
        "description": company.description,
        "signals": company.signals or [],
    })
    company.fit_score = report["fit_score"]
    company.intelligence_report = report
    db.add(AuditLog(business_id=business.id, action="company.report_generated", entity="company", entity_id=company.id))
    db.commit()
    return company_out(company)


@router.post("/{company_id}/convert-to-lead", status_code=201)
def convert_company_to_lead(company_id: str, workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    company = db.get(Company, company_id)
    if not company or company.business_id != business.id:
        raise HTTPException(status_code=404, detail="Company not found.")
    existing = db.execute(
        select(Lead).where(Lead.business_id == business.id, Lead.company_id == company.id)
    ).scalars().first()
    if existing:
        return {"id": existing.id, "detail": "A lead already exists for this company.", "duplicate": True}

    fit_summary = (company.intelligence_report or {}).get("summary", "")
    lead = Lead(
        business_id=business.id,
        name=company.name,
        company_name=company.name,
        company_id=company.id,
        website=company.website,
        industry=company.industry,
        location=company.hq,
        source=company.source or "b2b_discovery",
        score=company.fit_score if company.fit_score is not None else 50,
        stage="researched",
        notes=fit_summary or company.description or f"Converted from company record: {company.name}",
    )
    db.add(lead)
    db.flush()
    db.add(AuditLog(business_id=business.id, action="company.converted_to_lead", entity="lead", entity_id=lead.id))
    db.commit()
    return {"id": lead.id, "detail": "Lead created from company.", "duplicate": False}


@router.delete("/{company_id}")
def delete_company(company_id: str, workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    company = db.get(Company, company_id)
    if not company or company.business_id != business.id:
        raise HTTPException(status_code=404, detail="Company not found.")
    db.delete(company)
    db.commit()
    return {"detail": "Company deleted."}
