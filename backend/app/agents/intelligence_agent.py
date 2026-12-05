"""Business intelligence agent: Crustdata company discovery & enrichment."""
from sqlalchemy import select

from app.agents.base import AgentContext, IntegrationNotConfigured
from app.integrations.crustdata.client import CrustdataClient, CrustdataError
from app.models import BusinessProduct, BusinessService, Company
from app.services.b2b_discovery_service import parse_crustdata_company, upsert_company_from_crustdata
from app.services.integration_service import get_credentials, is_configured


def run(ctx: AgentContext):
    db, business = ctx.db, ctx.business
    if not is_configured(db, business.id, "crustdata"):
        raise IntegrationNotConfigured(
            "Crustdata is not connected. Add an API key under Integrations to enrich or discover companies."
        )

    products = db.execute(select(BusinessProduct).where(BusinessProduct.business_id == business.id)).scalars().all()
    services = db.execute(select(BusinessService).where(BusinessService.business_id == business.id)).scalars().all()
    client = CrustdataClient(get_credentials(db, business.id, "crustdata")["api_key"])

    company = None
    if ctx.params.get("company_id"):
        company = db.get(Company, ctx.params["company_id"])
        if company and company.business_id != business.id:
            company = None

    domain = (ctx.params.get("domain") or "").strip()
    name = (ctx.params.get("name") or (company.name if company else "")).strip()
    query = (ctx.params.get("query") or "").strip()

    if not domain and company and company.website:
        domain = company.website.replace("https://", "").replace("http://", "").split("/")[0]

    # Mode A: Enrich by domain or company name
    if domain or name:
        ctx.log.add("Resolve company", detail=domain or name)
        try:
            records = client.enrich(domains=[domain] if domain else None, names=[name] if not domain else None)
        except CrustdataError as exc:
            raise IntegrationNotConfigured(str(exc)) from exc
        if not records:
            ctx.log.add("Enrichment", status="failed", detail="Crustdata returned no matching company")
            raise IntegrationNotConfigured("Crustdata returned no company for that domain or name.")

        parsed = parse_crustdata_company(records[0])
        ctx.log.add("Enrichment received", detail=f"Profile returned for {parsed.get('name') or domain}")
        company = upsert_company_from_crustdata(db, business, products, services, parsed, existing_company=company)
        db.commit()
        ctx.log.add("Save company & intelligence report", detail=f"Fit score {company.fit_score}/100")
        return {
            "summary": f"Enriched {company.name} from Crustdata (fit score {company.fit_score}/100).",
            "company_id": company.id,
            "fit_score": company.fit_score,
            "signals": len(company.signals or []),
        }, [{"type": "company", "url": company.source_url, "title": company.name}]

    # Mode B: Search target B2B accounts
    search_query = query or " ".join(p for p in [business.industry, business.city, business.state] if p)
    ctx.log.add("Search target companies", detail=search_query[:160])
    try:
        records = client.search_companies(query=search_query, limit=5)
    except CrustdataError as exc:
        raise IntegrationNotConfigured(str(exc)) from exc

    saved = []
    for rec in records:
        parsed = parse_crustdata_company(rec)
        if parsed.get("name") or parsed.get("domain"):
            saved.append(upsert_company_from_crustdata(db, business, products, services, parsed))
    db.commit()
    ctx.log.add("Save discovered companies", detail=f"{len(saved)} company record(s) saved with provenance")
    return {
        "summary": f"Discovered and evaluated {len(saved)} target company(ies) via Crustdata.",
        "company_ids": [c.id for c in saved],
    }, [{"type": "company", "url": c.source_url, "title": c.name} for c in saved]
