"""Discovery job runner for Procurement Radar and B2B Customer Radar.

A live procurement search requires a configured Olostep key. A live B2B company
search requires a configured Crustdata key. Without the required provider key,
the job fails explicitly — results are never fabricated. Users can also query
the clearly labelled sample dataset that ships with a demo workspace.
"""
from datetime import datetime
from urllib.parse import urlparse

from sqlalchemy import select

from app.database.database import SessionLocal
from app.integrations.olostep.client import OlostepClient, OlostepError
from app.models import (
    Business,
    BusinessProduct,
    BusinessService,
    Company,
    DiscoveryJob,
    EvidenceRecord,
    Opportunity,
    OpportunityRequirement,
    OpportunitySource,
)
from app.services.extraction_service import extract_opportunity_from_source
from app.services.integration_service import get_credentials, is_configured
from app.services.matching_service import tokens
from app.services.opportunity_service import run_qualification

STAGES = [
    ("profile", "Understanding business profile"),
    ("search", "Searching relevant sources"),
    ("explore", "Retrieving original source pages"),
    ("extract", "Extracting structured requirements"),
    ("validate", "Validating & deduplicating records"),
    ("score", "Calculating qualification & fit"),
    ("save", "Saving records and evidence"),
]


def _stage_state(stages, key, status, detail=""):
    for stage in stages:
        if stage["key"] == key:
            stage["status"] = status
            stage["detail"] = detail
            break


def create_job(db, business, payload) -> DiscoveryJob:
    job = DiscoveryJob(
        business_id=business.id,
        mode=payload.mode,
        params=payload.model_dump(),
        status="queued",
        stage="queued",
        progress=0,
        source_mode="sample" if payload.dataset == "sample" else "live",
        result_ids=[],
        stages=[{"key": k, "label": label, "status": "pending", "detail": ""} for k, label in STAGES],
    )
    db.add(job)
    db.commit()
    return job


def _normalize_url(url: str) -> str:
    if not url:
        return ""
    parsed = urlparse(url.strip())
    host = parsed.netloc.lower()
    path = parsed.path.rstrip("/")
    query = f"?{parsed.query}" if parsed.query else ""
    return f"{parsed.scheme.lower()}://{host}{path}{query}" if host else url.strip().lower()


def _search_query(business, params, products=None, services=None) -> str:
    catalog_terms = []
    for item in list(products or [])[:3] + list(services or [])[:2]:
        if getattr(item, "name", ""):
            catalog_terms.append(item.name)
    parts = [
        params.get("product_service") or ", ".join(catalog_terms[:2]) or (business.description or "")[:120],
        params.get("industry") or business.industry,
        params.get("opportunity_type") or "tender",
        params.get("keywords"),
        params.get("location") or f"{business.city} {business.state}".strip(),
        "procurement RFP RFQ India",
    ]
    return " ".join([p for p in parts if p]).strip()


def filter_opportunities(rows: list[Opportunity], params: dict) -> list[Opportunity]:
    """Apply all supported filters consistently across live and sample datasets."""
    industry = (params.get("industry") or "").strip().lower()
    product_service = (params.get("product_service") or "").strip()
    location = (params.get("location") or "").strip().lower()
    opp_type = (params.get("opportunity_type") or params.get("category") or "").strip().lower()
    keywords = (params.get("keywords") or params.get("search") or "").strip()
    status_filter = (params.get("status") or "").strip().lower()
    eligibility = (params.get("eligibility") or "").strip().lower()
    source = (params.get("source") or "").strip().lower()
    min_score = int(params.get("min_score") or 0)

    budget_min = params.get("budget_min")
    budget_max = params.get("budget_max")
    deadline_from = (params.get("deadline_from") or "").strip()[:10]
    deadline_to = (params.get("deadline_to") or "").strip()[:10]
    published_from = (params.get("published_from") or "").strip()[:10]
    published_to = (params.get("published_to") or "").strip()[:10]

    matched = []
    for opp in rows:
        haystack = " ".join([
            opp.title or "",
            opp.organization or "",
            opp.reference_number or "",
            opp.description or "",
            opp.scope_of_work or "",
            opp.industry or "",
            opp.category or "",
            opp.location or "",
        ]).lower()

        if industry and industry not in (opp.industry or "").lower() and industry not in haystack:
            continue
        if location and location not in (opp.location or "").lower() and location not in haystack:
            continue
        if opp_type and opp_type != (opp.category or "").lower() and opp_type not in haystack:
            continue
        if status_filter and (opp.status or "").lower() != status_filter:
            continue
        if eligibility and (opp.eligibility or "").lower() != eligibility:
            continue
        if min_score and (opp.match_score or 0) < min_score:
            continue
        if source and source not in (opp.source_name or "").lower() and source not in (opp.source_url or "").lower():
            continue

        if product_service:
            ps_tokens = tokens(product_service)
            if ps_tokens and not any(t in haystack for t in ps_tokens):
                continue
            if not ps_tokens and product_service.lower() not in haystack:
                continue

        if keywords:
            kw_tokens = tokens(keywords)
            if kw_tokens:
                if not any(t in haystack for t in kw_tokens):
                    continue
            elif keywords.lower() not in haystack:
                continue

        if budget_min is not None:
            upper = opp.budget_max if opp.budget_max is not None else opp.budget_min
            if upper is None or upper < float(budget_min):
                continue
        if budget_max is not None:
            lower = opp.budget_min if opp.budget_min is not None else opp.budget_max
            if lower is None or lower > float(budget_max):
                continue

        dl = (opp.deadline or "")[:10]
        if deadline_from and (not dl or dl < deadline_from):
            continue
        if deadline_to and (not dl or dl > deadline_to):
            continue

        pub = (opp.published_at or "")[:10]
        if published_from and (not pub or pub < published_from):
            continue
        if published_to and (not pub or pub > published_to):
            continue

        matched.append(opp)

    return matched


def _is_duplicate(db, business_id: str, url: str, ref_no: str, title: str, org: str) -> Opportunity | None:
    norm_url = _normalize_url(url)
    existing_opps = db.execute(
        select(Opportunity).where(Opportunity.business_id == business_id)
    ).scalars().all()
    for existing in existing_opps:
        if norm_url and _normalize_url(existing.source_url) == norm_url:
            return existing
        if ref_no and existing.reference_number and ref_no.lower() == existing.reference_number.lower():
            return existing
        if title and existing.title and title.strip().lower() == existing.title.strip().lower():
            if not org or not existing.organization or org.strip().lower() == existing.organization.strip().lower():
                return existing
    return None


def _ingest_procurement_links(
    db,
    business,
    client: OlostepClient | None,
    links: list[dict],
    params: dict,
) -> tuple[list[Opportunity], int, int]:
    """Retrieve source pages, extract structured fields, deduplicate, qualify and persist."""
    created: list[Opportunity] = []
    scraped_count = 0
    dedup_skipped = 0

    for link in links[:8]:
        url = (link.get("url") or link.get("link") or "").strip()
        fallback_title = (link.get("title") or link.get("name") or "").strip()
        fallback_desc = (link.get("description") or link.get("snippet") or "").strip()
        if not fallback_title or not url:
            continue

        raw_text = (link.get("markdown_content") or link.get("text_content") or "").strip()
        scrape_error = ""
        if not raw_text and client is not None:
            try:
                scrape_res = client.scrape(url, formats=["markdown", "text"])
                result = scrape_res.get("result") or scrape_res
                raw_text = (
                    result.get("markdown_content")
                    or result.get("text_content")
                    or result.get("html_content")
                    or ""
                ).strip()
                if raw_text:
                    scraped_count += 1
            except OlostepError as exc:
                scrape_error = str(exc)
        elif raw_text:
            scraped_count += 1

        extracted = extract_opportunity_from_source(
            raw_text=raw_text,
            source_url=url,
            fallback_title=fallback_title,
            fallback_description=fallback_desc,
            default_industry=params.get("industry") or business.industry,
            default_location=params.get("location") or "",
            provider="olostep",
            scrape_error=scrape_error,
            db=db,
            business_id=business.id,
        )
        f = extracted["fields"]

        dup = _is_duplicate(db, business.id, url, f.get("reference_number", ""), f["title"], f.get("organization", ""))
        if dup:
            dedup_skipped += 1
            continue

        now = extracted["retrieved_at"]
        opp = Opportunity(
            business_id=business.id,
            title=f["title"][:300],
            organization=(f.get("organization") or link.get("organization") or "")[:200],
            reference_number=(f.get("reference_number") or "")[:120],
            category=params.get("opportunity_type") or "tender",
            industry=(f.get("industry") or params.get("industry") or business.industry)[:120],
            location=(f.get("location") or "")[:160],
            description=(fallback_desc or f.get("scope_of_work") or "")[:2000],
            scope_of_work=(f.get("scope_of_work") or "")[:3000],
            contact_details=(f.get("contact_details") or "")[:1000],
            submission_details=(f.get("submission_details") or "")[:1000],
            deadline=f.get("deadline") or "",
            published_at=f.get("published_at") or "",
            budget_min=f.get("budget_min"),
            budget_max=f.get("budget_max"),
            currency=f.get("currency") or "INR",
            status="discovered",
            source_name="Olostep",
            source_url=url[:700],
            last_verified_at=now if raw_text else "",
            is_demo=False,
            eligibility="unknown",
        )
        db.add(opp)
        db.flush()

        db.add(OpportunitySource(
            opportunity_id=opp.id,
            provider="olostep",
            url=url[:700],
            title=opp.title,
            published_at=opp.published_at,
            retrieved_at=now,
        ))

        for req in extracted["requirements"]:
            db.add(OpportunityRequirement(
                opportunity_id=opp.id,
                label=req["label"],
                value=req["value"],
                kind=req["kind"],
                mandatory=bool(req["mandatory"]),
                category=req["kind"],
            ))

        for ev in extracted["evidence"]:
            db.add(EvidenceRecord(
                business_id=business.id,
                opportunity_id=opp.id,
                field=ev["field"],
                value=ev["value"],
                source_url=ev["source_url"][:700],
                quote=ev["quote"],
                retrieved_at=ev["retrieved_at"],
                last_checked_at=ev["last_checked_at"],
                status=ev["status"],
                provider=ev["provider"],
                confidence=ev["confidence"],
                is_ai_interpreted=ev["is_ai_interpreted"],
                history=[],
            ))

        db.flush()
        run_qualification(db, business, opp)
        created.append(opp)

    db.commit()
    return created, scraped_count, dedup_skipped


def _ingest_links(db, business, links, params, mode) -> list[Opportunity]:
    """Compatibility wrapper for single-step ingestion when no scrape client is passed."""
    created, _, _ = _ingest_procurement_links(db, business, None, links, params)
    return created


def _filter_sample_companies(rows: list[Company], params: dict) -> list[Company]:
    industry = (params.get("industry") or "").strip().lower()
    location = (params.get("location") or "").strip().lower()
    keywords = (params.get("keywords") or params.get("product_service") or "").strip()
    matched = []
    for comp in rows:
        haystack = " ".join([comp.name or "", comp.industry or "", comp.hq or "", comp.description or ""]).lower()
        if industry and industry not in (comp.industry or "").lower() and industry not in haystack:
            continue
        if location and location not in (comp.hq or "").lower() and location not in haystack:
            continue
        if keywords:
            kw_tokens = tokens(keywords)
            if kw_tokens and not any(t in haystack for t in kw_tokens):
                continue
            if not kw_tokens and keywords.lower() not in haystack:
                continue
        matched.append(comp)
    return matched


def execute_job(job_id: str) -> None:
    db = SessionLocal()
    try:
        job = db.get(DiscoveryJob, job_id)
        if not job:
            return
        business = db.get(Business, job.business_id)
        products = db.execute(select(BusinessProduct).where(BusinessProduct.business_id == business.id)).scalars().all()
        services = db.execute(select(BusinessService).where(BusinessService.business_id == business.id)).scalars().all()
        params = job.params or {}
        stages = list(job.stages or [])

        job.status = "running"
        job.stage = "profile"
        job.progress = 8
        _stage_state(stages, "profile", "running")
        job.stages = stages
        db.commit()

        _stage_state(stages, "profile", "done", f"Loaded profile ({len(products)} products, {len(services)} services).")
        job.progress = 18
        _stage_state(stages, "search", "running")
        job.stage = "search"
        job.stages = stages
        db.commit()

        if job.source_mode == "sample":
            _stage_state(stages, "search", "done", "Sample dataset selected by the user.")
            _stage_state(stages, "explore", "done", "Sample records only — no external request made.")
            _stage_state(stages, "extract", "running")
            job.progress = 55
            job.stage = "extract"
            job.stages = stages
            db.commit()

            if job.mode == "b2b":
                companies = db.execute(select(Company).where(Company.business_id == business.id)).scalars().all()
                matched_companies = _filter_sample_companies(companies, params)
                job.result_ids = [c.id for c in matched_companies]
                job.results_count = len(matched_companies)
                _stage_state(stages, "extract", "done", f"{len(matched_companies)} sample company record(s) matched.")
                _stage_state(stages, "validate", "done", "Sample records are illustrative, not live Crustdata discoveries.")
                _stage_state(stages, "score", "done", "Company fit evaluated against business offering.")
                _stage_state(stages, "save", "done", "No new records written.")
            else:
                rows = db.execute(
                    select(Opportunity).where(Opportunity.business_id == business.id, Opportunity.archived.is_(False))
                ).scalars().all()
                matched = filter_opportunities(rows, params)
                job.result_ids = [o.id for o in matched]
                job.results_count = len(matched)
                _stage_state(stages, "extract", "done", f"{len(matched)} sample record(s) matched all active filters.")
                _stage_state(stages, "validate", "done", "Sample records are illustrative, not live discoveries.")
                _stage_state(stages, "score", "done", "Existing deterministic match scores retained.")
                _stage_state(stages, "save", "done", "No new records written.")

            job.progress = 100
            job.status = "succeeded"
            job.stage = "completed"
            job.completed_at = datetime.utcnow().isoformat()
            job.stages = stages
            db.commit()
            return

        if job.mode == "b2b":
            from app.services.b2b_discovery_service import run_b2b_discovery

            run_b2b_discovery(db, business, job, stages, params, products, services)
            return

        if not is_configured(db, business.id, "olostep"):
            _stage_state(stages, "search", "failed", "Olostep is not connected.")
            job.status = "failed"
            job.stage = "search"
            job.error = (
                "Olostep is not connected, so no live opportunities were searched. "
                "Add an Olostep API key under Integrations, or run the sample dataset search."
            )
            job.stages = stages
            job.completed_at = datetime.utcnow().isoformat()
            db.commit()
            return

        creds = get_credentials(db, business.id, "olostep")
        query = _search_query(business, params, products=products, services=services)
        try:
            client = OlostepClient(creds["api_key"])
            links = client.search(query, limit=8)
        except OlostepError as exc:
            _stage_state(stages, "search", "failed", str(exc))
            job.status = "failed"
            job.stage = "search"
            job.error = str(exc)
            job.stages = stages
            job.completed_at = datetime.utcnow().isoformat()
            db.commit()
            return

        _stage_state(stages, "search", "done", f"{len(links)} candidate source(s) found.")
        job.progress = 38
        _stage_state(stages, "explore", "running", "Retrieving original source pages via Olostep scrape...")
        job.stage = "explore"
        job.stages = stages
        db.commit()

        created, scraped_count, dedup_skipped = _ingest_procurement_links(db, business, client, links, params)
        filtered_created = filter_opportunities(created, params)

        _stage_state(stages, "explore", "done", f"Retrieved {scraped_count}/{len(links[:8])} source page(s).")
        _stage_state(stages, "extract", "done", f"Extracted structured fields and requirements for {len(created)} opportunity(ies).")
        _stage_state(stages, "validate", "done", f"Deduplicated {dedup_skipped} existing record(s); flagged missing fields.")
        _stage_state(stages, "score", "done", f"Ran deterministic qualification on {len(created)} opportunity(ies).")
        _stage_state(stages, "save", "done", f"Saved {len(created)} opportunity(ies) with field-level evidence.")

        job.result_ids = [o.id for o in filtered_created]
        job.results_count = len(filtered_created)
        job.progress = 100
        job.status = "succeeded"
        job.stage = "completed"
        job.completed_at = datetime.utcnow().isoformat()
        job.stages = stages
        db.commit()
    except Exception as exc:  # noqa: BLE001 - surfaced to the user in job.error
        db.rollback()
        job = db.get(DiscoveryJob, job_id)
        if job:
            job.status = "failed"
            job.error = f"Discovery job failed: {exc.__class__.__name__}"
            job.completed_at = datetime.utcnow().isoformat()
            db.commit()
    finally:
        db.close()
