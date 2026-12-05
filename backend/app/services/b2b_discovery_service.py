"""B2B Customer Discovery & Company Intelligence service powered by Crustdata.

Follows Crustdata 2025-11-01 endpoints (/company/search, /company/enrich, /company/identify).
Never fabricates contacts, email addresses, buying intent, or company facts.
"""
from datetime import datetime

from sqlalchemy import select

from app.integrations.crustdata.client import CrustdataClient, CrustdataError
from app.models import Company, EvidenceRecord
from app.services.integration_service import get_credentials, is_configured
from app.services.matching_service import tokens


def _extract_domain(url_or_domain: str) -> str:
    if not url_or_domain:
        return ""
    clean = url_or_domain.strip().lower()
    clean = clean.replace("https://", "").replace("http://", "")
    return clean.split("/")[0].split("?")[0]


def parse_crustdata_company(record: dict) -> dict:
    """Normalize both nested (2025-11-01 basic_info/headcount/funding/locations) and flat Crustdata responses."""
    profile = record.get("company") if isinstance(record.get("company"), dict) else record
    basic = profile.get("basic_info") if isinstance(profile.get("basic_info"), dict) else profile

    name = (basic.get("name") or profile.get("name") or "").strip()
    primary_domain = (basic.get("primary_domain") or profile.get("primary_domain") or profile.get("domain") or "").strip()
    website = (basic.get("website") or profile.get("website") or "").strip()
    if not website and primary_domain:
        website = f"https://{primary_domain}"
    if not primary_domain and website:
        primary_domain = _extract_domain(website)

    industries_raw = basic.get("industries") or profile.get("industries") or profile.get("industry")
    if isinstance(industries_raw, list):
        industry = ", ".join(str(x) for x in industries_raw if x)
    else:
        industry = str(industries_raw or "")

    hq = (profile.get("headquarters") or basic.get("headquarters") or profile.get("location") or "").strip()
    locations = profile.get("locations") or basic.get("locations") or []
    if not hq and isinstance(locations, list) and locations:
        hq_item = next((loc for loc in locations if isinstance(loc, dict) and loc.get("is_hq")), locations[0])
        if isinstance(hq_item, dict):
            hq = hq_item.get("address") or ", ".join(
                p for p in (hq_item.get("city"), hq_item.get("state"), hq_item.get("country")) if p
            )

    headcount = profile.get("headcount") if isinstance(profile.get("headcount"), dict) else {}
    total_hc = headcount.get("total") or headcount.get("linkedin") or profile.get("employee_count")
    size_range = (
        headcount.get("range")
        or basic.get("employee_count_range")
        or profile.get("employee_count_range")
        or ""
    )
    size = f"{total_hc} ({size_range})" if total_hc and size_range else str(total_hc or size_range or "")

    description = (
        basic.get("description")
        or profile.get("description")
        or profile.get("short_description")
        or ""
    ).strip()

    signals = []
    if headcount:
        hc_parts = []
        if total_hc:
            hc_parts.append(f"Total headcount: {total_hc}")
        if headcount.get("growth_rate_1y") is not None:
            hc_parts.append(f"1Y growth: {round(float(headcount['growth_rate_1y']) * 100, 1)}%")
        if hc_parts:
            signals.append({"label": "Headcount", "value": " · ".join(hc_parts), "source": "crustdata"})

    funding = profile.get("funding") if isinstance(profile.get("funding"), dict) else {}
    if funding:
        f_parts = []
        if funding.get("last_round_type"):
            f_parts.append(f"Last round: {funding['last_round_type']}")
        if funding.get("total_investment_usd"):
            f_parts.append(f"Total funding: ${float(funding['total_investment_usd']):,.0f}")
        if funding.get("last_round_date"):
            f_parts.append(f"Date: {funding['last_round_date']}")
        if f_parts:
            signals.append({"label": "Funding", "value": " · ".join(f_parts), "source": "crustdata"})

    if profile.get("revenue") and isinstance(profile.get("revenue"), (dict, str, int, float)):
        signals.append({"label": "Revenue", "value": str(profile["revenue"])[:220], "source": "crustdata"})

    return {
        "name": name,
        "domain": primary_domain,
        "website": website,
        "industry": industry[:120],
        "hq": hq[:160],
        "size": size[:60],
        "description": description,
        "signals": signals,
        "raw_keys": sorted(profile.keys()),
    }


def evaluate_company_suitability(business, products, services, company_data: dict) -> dict:
    """Deterministically evaluate how well a discovered/enriched company fits the business profile."""
    target_industries = {
        (item.target_industry or "").strip().lower()
        for item in list(products) + list(services)
        if getattr(item, "target_industry", "")
    }
    offer_terms = set()
    for item in list(products) + list(services):
        offer_terms |= tokens(f"{item.name} {item.description} {item.category} {item.target_industry} {' '.join(item.keywords or [])}")
    offer_terms |= tokens(f"{business.industry} {business.category} {business.description}")

    comp_text = f"{company_data.get('name', '')} {company_data.get('industry', '')} {company_data.get('description', '')}"
    comp_tokens = tokens(comp_text)
    overlap = sorted(offer_terms & comp_tokens)

    comp_industry = (company_data.get("industry") or "").lower()
    industry_match = any(ind and ind in comp_industry for ind in target_industries) or (
        bool(business.industry) and business.industry.lower() in comp_industry
    )

    hq_lower = (company_data.get("hq") or "").lower()
    region_match = any(
        r and r.lower() in hq_lower
        for r in [business.city, business.state, business.country] + list(business.service_regions or [])
    )

    score = 25
    if industry_match:
        score += 35
    score += min(25, len(overlap) * 5)
    if region_match:
        score += 15
    score = min(100, score)

    reasons = []
    if industry_match:
        reasons.append(f"Industry aligns with your target segments ({company_data.get('industry')}).")
    if overlap:
        reasons.append(f"Profile keywords matched: {', '.join(overlap[:6])}.")
    if region_match:
        reasons.append(f"Headquarters ({company_data.get('hq')}) is within your service coverage.")
    if not reasons:
        reasons.append("Limited direct overlap recorded; review company profile before outreach.")

    gaps = []
    if not company_data.get("website"):
        gaps.append("Company website/domain missing")
    if not company_data.get("hq"):
        gaps.append("Headquarters location not returned")
    if not company_data.get("signals"):
        gaps.append("No headcount or funding signals returned by provider")

    return {
        "fit_score": score,
        "summary": " ".join(reasons),
        "matched_terms": overlap[:10],
        "industry_match": industry_match,
        "region_match": region_match,
        "data_gaps": gaps,
        "generated_at": datetime.utcnow().isoformat(),
    }


def upsert_company_from_crustdata(
    db,
    business,
    products,
    services,
    parsed: dict,
    existing_company: Company | None = None,
) -> Company:
    now = datetime.utcnow().isoformat()
    company = existing_company
    if not company and parsed.get("domain"):
        candidates = db.execute(select(Company).where(Company.business_id == business.id)).scalars().all()
        for c in candidates:
            if _extract_domain(c.website) == parsed["domain"] or (
                parsed.get("name") and c.name.strip().lower() == parsed["name"].strip().lower()
            ):
                company = c
                break

    if not company:
        company = Company(
            business_id=business.id,
            name=(parsed.get("name") or parsed.get("domain") or "Unknown company")[:200],
        )
        db.add(company)
        db.flush()

    company.name = (parsed.get("name") or company.name)[:200]
    company.industry = parsed.get("industry") or company.industry
    company.website = parsed.get("website") or company.website
    company.hq = parsed.get("hq") or company.hq
    company.size = parsed.get("size") or company.size
    company.description = parsed.get("description") or company.description
    company.signals = parsed.get("signals") or company.signals or []
    company.source = "crustdata"
    company.source_url = parsed.get("website") or (f"https://{parsed['domain']}" if parsed.get("domain") else company.source_url)
    company.data_confidence = "verified"
    company.last_enriched_at = now
    company.is_demo = "false"

    sources = list(company.research_sources or [])
    if company.source_url and not any(s.get("url") == company.source_url for s in sources if isinstance(s, dict)):
        sources.append({"label": "Crustdata profile", "url": company.source_url, "retrieved_at": now})
    company.research_sources = sources

    report = evaluate_company_suitability(business, products, services, {
        "name": company.name,
        "industry": company.industry,
        "hq": company.hq,
        "website": company.website,
        "description": company.description,
        "signals": company.signals,
    })
    company.fit_score = report["fit_score"]
    company.intelligence_report = report

    for field_name, field_val in (
        ("name", company.name),
        ("industry", company.industry),
        ("hq", company.hq),
        ("size", company.size),
        ("description", company.description),
    ):
        db.add(EvidenceRecord(
            business_id=business.id,
            company_id=company.id,
            field=field_name,
            value=str(field_val)[:600],
            source_url=company.source_url,
            quote=f"Crustdata company profile ({field_name})" if field_val else "Not returned by Crustdata",
            retrieved_at=now,
            last_checked_at=now,
            status="verified" if field_val else "missing",
            provider="crustdata",
            confidence=0.9 if field_val else None,
            is_ai_interpreted=False,
            history=[],
        ))

    db.flush()
    return company


def _b2b_query_and_filters(business, params: dict, products, services) -> tuple[str, dict | None]:
    target_industry = params.get("industry") or next(
        (i.target_industry for i in list(products) + list(services) if getattr(i, "target_industry", "")),
        "",
    ) or business.industry
    parts = [
        params.get("product_service"),
        target_industry,
        params.get("keywords"),
        params.get("location") or business.state or business.country,
    ]
    query = " ".join(p for p in parts if p).strip() or business.name

    filter_clauses = []
    if params.get("location"):
        filter_clauses.append({"field": "locations.country", "op": "=", "value": params["location"]})
    return query, ({"and": filter_clauses} if filter_clauses else None)


def run_b2b_discovery(db, business, job, stages, params, products, services) -> None:
    """Execute the separate B2B Customer Radar pipeline via Crustdata."""
    from app.services.discovery_service import _stage_state

    if not is_configured(db, business.id, "crustdata"):
        _stage_state(stages, "search", "failed", "Crustdata is not connected.")
        job.status = "failed"
        job.stage = "search"
        job.error = (
            "Crustdata is not connected, so no live B2B company discovery ran. "
            "Add a Crustdata API key under Integrations, or run the sample dataset search."
        )
        job.stages = stages
        job.completed_at = datetime.utcnow().isoformat()
        db.commit()
        return

    creds = get_credentials(db, business.id, "crustdata")
    client = CrustdataClient(creds["api_key"])
    query, _ = _b2b_query_and_filters(business, params, products, services)

    try:
        raw_companies = client.search_companies(
            query=query,
            limit=8,
            fields=["basic_info", "headcount", "funding", "locations"],
        )
    except CrustdataError as exc:
        _stage_state(stages, "search", "failed", str(exc))
        job.status = "failed"
        job.stage = "search"
        job.error = str(exc)
        job.stages = stages
        job.completed_at = datetime.utcnow().isoformat()
        db.commit()
        return

    _stage_state(stages, "search", "done", f"Crustdata returned {len(raw_companies)} candidate organisation(s).")
    job.progress = 42
    _stage_state(stages, "explore", "running", "Enriching company profiles via Crustdata...")
    job.stage = "explore"
    job.stages = stages
    db.commit()

    # Enrich discovered domains in batch when domains are available
    parsed_list = [parse_crustdata_company(r) for r in raw_companies]
    domains = [p["domain"] for p in parsed_list if p.get("domain")]
    enriched_by_domain: dict[str, dict] = {}
    if domains:
        try:
            enriched_raw = client.enrich(domains=domains[:10])
            for er in enriched_raw:
                ep = parse_crustdata_company(er)
                if ep.get("domain"):
                    enriched_by_domain[ep["domain"]] = ep
        except CrustdataError:
            # Plan restrictions or partial enrichment failures degrade gracefully to search payload
            pass

    _stage_state(stages, "explore", "done", f"Enriched {len(enriched_by_domain)} company profile(s).")
    _stage_state(stages, "extract", "running")
    job.progress = 68
    job.stage = "extract"
    job.stages = stages
    db.commit()

    saved_companies: list[Company] = []
    for base_parsed in parsed_list:
        dom = base_parsed.get("domain", "")
        merged = {**base_parsed, **(enriched_by_domain.get(dom, {}))}
        if not merged.get("name") and not dom:
            continue
        company = upsert_company_from_crustdata(db, business, products, services, merged)
        saved_companies.append(company)

    _stage_state(stages, "extract", "done", f"Structured {len(saved_companies)} company profile(s).")
    _stage_state(stages, "validate", "done", "Stored Crustdata provenance and field-level evidence.")
    _stage_state(stages, "score", "done", "Evaluated suitability against your products and services.")
    _stage_state(stages, "save", "done", f"Saved {len(saved_companies)} target account(s).")

    job.result_ids = [c.id for c in saved_companies]
    job.results_count = len(saved_companies)
    job.progress = 100
    job.status = "succeeded"
    job.stage = "completed"
    job.completed_at = datetime.utcnow().isoformat()
    job.stages = stages
    db.commit()
