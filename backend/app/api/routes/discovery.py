from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_workspace
from app.api.serialize import company_out, iso, opportunity_out
from app.database.database import get_db
from app.models import Company, DiscoveryJob, Opportunity, SavedSearch
from app.schemas.opportunity import DiscoverySearchIn, SavedSearchIn
from app.services.discovery_service import create_job, execute_job, filter_opportunities
from app.services.integration_service import is_configured

router = APIRouter(prefix="/discovery", tags=["discovery"])


def job_out(job: DiscoveryJob) -> dict:
    return {
        "id": job.id,
        "mode": job.mode,
        "status": job.status,
        "stage": job.stage,
        "progress": job.progress,
        "stages": job.stages or [],
        "results_count": job.results_count,
        "result_ids": job.result_ids or [],
        "error": job.error,
        "source_mode": job.source_mode,
        "params": job.params,
        "created_at": iso(job.created_at),
        "completed_at": job.completed_at or None,
    }


@router.get("/capabilities")
def capabilities(workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    return {
        "olostep_connected": is_configured(db, business.id, "olostep"),
        "crustdata_connected": is_configured(db, business.id, "crustdata"),
        "llm_connected": is_configured(db, business.id, "llm"),
        "sample_mode_available": True,
    }


@router.post("/search", status_code=202)
def search(
    payload: DiscoverySearchIn,
    background: BackgroundTasks,
    workspace=Depends(get_workspace),
    db: Session = Depends(get_db),
):
    business, _ = workspace
    job = create_job(db, business, payload)
    background.add_task(execute_job, job.id)
    return job_out(job)


@router.get("/jobs")
def list_jobs(workspace=Depends(get_workspace), db: Session = Depends(get_db), limit: int = 10):
    business, _ = workspace
    rows = db.execute(
        select(DiscoveryJob).where(DiscoveryJob.business_id == business.id)
        .order_by(DiscoveryJob.created_at.desc()).limit(min(limit, 50))
    ).scalars().all()
    return {"items": [job_out(j) for j in rows]}


@router.get("/jobs/{job_id}")
def get_job(job_id: str, workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    job = db.get(DiscoveryJob, job_id)
    if not job or job.business_id != business.id:
        raise HTTPException(status_code=404, detail="Discovery job not found.")
    return job_out(job)


@router.get("/results")
def results(
    job_id: str,
    sort: str = "relevance",
    min_score: int = 0,
    eligibility: str = "",
    source: str = "",
    page: int = 1,
    page_size: int = 40,
    workspace=Depends(get_workspace),
    db: Session = Depends(get_db),
):
    business, _ = workspace
    job = db.get(DiscoveryJob, job_id)
    if not job or job.business_id != business.id:
        raise HTTPException(status_code=404, detail="Discovery job not found.")

    ids = list(job.result_ids or [])
    if job.mode == "b2b":
        if not ids:
            return {"items": [], "companies": [], "total": 0, "page": 1, "page_size": page_size, "mode": "b2b", "source_mode": job.source_mode}
        comp_rows = db.execute(
            select(Company).where(Company.business_id == business.id, Company.id.in_(ids))
        ).scalars().all()
        total = len(comp_rows)
        page = max(1, page)
        page_size = min(max(1, page_size), 100)
        paged = comp_rows[(page - 1) * page_size: page * page_size]
        serialized = [company_out(c) for c in paged]
        return {"items": serialized, "companies": serialized, "total": total, "page": page, "page_size": page_size, "mode": "b2b", "source_mode": job.source_mode}

    if ids:
        rows = db.execute(
            select(Opportunity).where(
                Opportunity.business_id == business.id,
                Opportunity.archived.is_(False),
                Opportunity.id.in_(ids),
            )
        ).scalars().all()
    elif job.source_mode == "sample":
        all_rows = db.execute(
            select(Opportunity).where(Opportunity.business_id == business.id, Opportunity.archived.is_(False))
        ).scalars().all()
        rows = filter_opportunities(all_rows, job.params or {})
    else:
        rows = []

    refine_params = {}
    if min_score:
        refine_params["min_score"] = min_score
    if eligibility:
        refine_params["eligibility"] = eligibility
    if source:
        refine_params["source"] = source
    if refine_params:
        rows = filter_opportunities(rows, refine_params)

    if sort == "deadline":
        rows = sorted(rows, key=lambda o: o.deadline or "9999")
    elif sort == "budget":
        rows = sorted(rows, key=lambda o: o.budget_max or 0, reverse=True)
    elif sort == "published_at":
        rows = sorted(rows, key=lambda o: o.published_at or "", reverse=True)
    elif sort == "recent":
        rows = sorted(rows, key=lambda o: o.created_at, reverse=True)
    else:
        rows = sorted(rows, key=lambda o: o.match_score or 0, reverse=True)

    total = len(rows)
    page = max(1, page)
    page_size = min(max(1, page_size), 100)
    paged = rows[(page - 1) * page_size: page * page_size]
    return {
        "items": [opportunity_out(o) for o in paged],
        "total": total,
        "page": page,
        "page_size": page_size,
        "mode": "procurement",
        "source_mode": job.source_mode,
    }


@router.get("/saved-searches")
def list_saved_searches(workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    rows = db.execute(
        select(SavedSearch).where(SavedSearch.business_id == business.id).order_by(SavedSearch.created_at.desc())
    ).scalars().all()
    return {
        "items": [
            {"id": s.id, "name": s.name, "mode": s.mode, "dataset": s.dataset, "params": s.params or {}, "created_at": iso(s.created_at)}
            for s in rows
        ]
    }


@router.post("/saved-searches", status_code=201)
def create_saved_search(payload: SavedSearchIn, workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    if not payload.name.strip():
        raise HTTPException(status_code=422, detail="Saved search name is required.")
    item = SavedSearch(
        business_id=business.id,
        name=payload.name.strip()[:200],
        mode=payload.mode,
        dataset=payload.dataset,
        params=payload.params or {},
    )
    db.add(item)
    db.commit()
    return {"id": item.id, "name": item.name, "mode": item.mode, "dataset": item.dataset, "params": item.params or {}, "created_at": iso(item.created_at)}


@router.delete("/saved-searches/{search_id}")
def delete_saved_search(search_id: str, workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, _ = workspace
    item = db.get(SavedSearch, search_id)
    if not item or item.business_id != business.id:
        raise HTTPException(status_code=404, detail="Saved search not found.")
    db.delete(item)
    db.commit()
    return {"detail": "Saved search removed."}
