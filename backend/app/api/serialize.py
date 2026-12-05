from datetime import date, datetime


def iso(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def money(value, currency="INR"):
    if value is None:
        return None
    return f"{currency} {value:,.0f}"


def user_out(user) -> dict:
    return {
        "id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "phone": user.phone,
        "job_title": user.job_title,
        "avatar_color": user.avatar_color,
        "onboarding_complete": user.onboarding_complete,
        "created_at": iso(user.created_at),
    }


def business_out(business) -> dict:
    return {
        "id": business.id,
        "name": business.name,
        "slug": business.slug,
        "website": business.website,
        "email": business.email,
        "phone": business.phone,
        "country": business.country,
        "state": business.state,
        "city": business.city,
        "registration_number": business.registration_number,
        "gstin": business.gstin,
        "industry": business.industry,
        "category": business.category,
        "company_size": business.company_size,
        "year_established": business.year_established,
        "description": business.description,
        "certifications": business.certifications or [],
        "licenses": business.licenses or [],
        "service_regions": business.service_regions or [],
        "manufacturing_capacity": business.manufacturing_capacity,
        "years_experience": business.years_experience,
        "previous_projects": business.previous_projects or [],
        "available_documents": business.available_documents or [],
        "growth_objectives": business.growth_objectives or [],
        "onboarding_step": business.onboarding_step,
        "onboarding_complete": business.onboarding_complete,
        "is_demo": business.is_demo,
        "plan": business.plan,
        "created_at": iso(business.created_at),
    }


def opportunity_out(opp, requirements=None, detail=False) -> dict:
    data = {
        "id": opp.id,
        "title": opp.title,
        "organization": opp.organization,
        "reference_number": getattr(opp, "reference_number", "") or "",
        "category": opp.category,
        "industry": opp.industry,
        "location": opp.location,
        "description": opp.description,
        "scope_of_work": opp.scope_of_work,
        "contact_details": getattr(opp, "contact_details", "") or "",
        "submission_details": getattr(opp, "submission_details", "") or "",
        "deadline": opp.deadline or None,
        "published_at": opp.published_at or None,
        "budget_min": opp.budget_min,
        "budget_max": opp.budget_max,
        "currency": opp.currency,
        "status": opp.status,
        "match_score": opp.match_score,
        "eligibility": opp.eligibility,
        "source_name": opp.source_name,
        "source_url": opp.source_url,
        "last_verified_at": opp.last_verified_at or None,
        "is_demo": opp.is_demo,
        "archived": opp.archived,
        "created_at": iso(opp.created_at),
    }
    if requirements is not None:
        data["requirements"] = [
            {
                "id": r.id,
                "label": r.label,
                "value": r.value,
                "kind": r.kind,
                "mandatory": r.mandatory,
                "category": r.category,
            }
            for r in requirements
        ]
    return data


def match_out(match) -> dict:
    if not match:
        return None
    checks = getattr(match, "checks", None) or []
    matched_reqs = [c["label"] for c in checks if c.get("state") == "matched"]
    failed_reqs = [c["label"] for c in checks if c.get("state") == "not_matched"]
    missing_docs = [c["label"] for c in checks if c.get("kind") == "document" and c.get("state") != "matched"]
    recs = match.recommendations or []
    return {
        "id": match.id,
        "overall": match.overall,
        "product_score": match.product_score,
        "location_score": match.location_score,
        "eligibility_score": match.eligibility_score,
        "capability_score": match.capability_score,
        "deadline_score": match.deadline_score,
        "eligibility": match.eligibility,
        "explanation": match.explanation,
        "matched_requirements": matched_reqs,
        "failed_requirements": failed_reqs,
        "missing_documents": missing_docs,
        "missing_information": match.missing_information or [],
        "recommendations": recs,
        "recommended_next_action": recs[0] if recs else "",
        "dimensions": match.dimensions or [],
        "checks": checks,
        "engine": match.engine,
        "scored_at": iso(match.created_at),
    }


def company_out(company, detail=False) -> dict:
    data = {
        "id": company.id,
        "name": company.name,
        "industry": company.industry,
        "website": company.website,
        "hq": company.hq,
        "size": company.size,
        "description": company.description,
        "signals": company.signals or [],
        "research_sources": company.research_sources or [],
        "source": company.source,
        "source_url": company.source_url,
        "data_confidence": company.data_confidence,
        "last_enriched_at": company.last_enriched_at or None,
        "fit_score": getattr(company, "fit_score", None),
        "intelligence_report": getattr(company, "intelligence_report", None) or {},
        "is_demo": str(company.is_demo).lower() == "true",
        "created_at": iso(company.created_at),
    }
    return data


def lead_out(lead) -> dict:
    return {
        "id": lead.id,
        "name": lead.name,
        "company_name": lead.company_name,
        "company_id": lead.company_id,
        "job_title": lead.job_title,
        "email": lead.email,
        "phone": lead.phone,
        "website": lead.website,
        "industry": lead.industry,
        "location": lead.location,
        "source": lead.source,
        "score": lead.score,
        "stage": lead.stage,
        "estimated_value": lead.estimated_value,
        "currency": lead.currency,
        "owner_name": lead.owner_name,
        "notes": lead.notes,
        "last_interaction_at": lead.last_interaction_at or None,
        "next_follow_up_at": lead.next_follow_up_at or None,
        "is_demo": str(lead.is_demo).lower() == "true",
        "created_at": iso(lead.created_at),
    }


def proposal_out(proposal, include_sections=False) -> dict:
    data = {
        "id": proposal.id,
        "title": proposal.title,
        "opportunity_id": proposal.opportunity_id,
        "lead_id": proposal.lead_id,
        "company_id": proposal.company_id,
        "status": proposal.status,
        "value": proposal.value,
        "currency": proposal.currency,
        "version": proposal.version,
        "generated_by": proposal.generated_by,
        "created_by_name": proposal.created_by_name,
        "approved_by_name": proposal.approved_by_name,
        "submitted_at": proposal.submitted_at or None,
        "placeholders": proposal.placeholders or [],
        "section_count": len(proposal.sections or []),
        "updated_at": iso(proposal.updated_at),
        "created_at": iso(proposal.created_at),
    }
    if include_sections:
        data["sections"] = proposal.sections or []
    return data


def agent_out(agent, stats=None) -> dict:
    return {
        "id": agent.id,
        "key": agent.key,
        "name": agent.name,
        "description": agent.description,
        "status": agent.status,
        "provider": agent.provider,
        "current_task": agent.current_task,
        "last_run_at": iso(agent.last_run_at),
        "total_runs": agent.total_runs or 0,
        "success_rate": (stats or {}).get("success_rate"),
        "avg_duration_ms": (stats or {}).get("avg_duration_ms"),
        "last_status": (stats or {}).get("last_status"),
    }


def agent_run_out(run) -> dict:
    return {
        "id": run.id,
        "agent_id": run.agent_id,
        "agent_key": run.agent_key,
        "request": run.request,
        "input": run.input or {},
        "steps": run.steps or [],
        "output": run.output or {},
        "evidence": run.evidence or [],
        "status": run.status,
        "error": run.error,
        "duration_ms": run.duration_ms,
        "created_at": iso(run.created_at),
    }


def workflow_out(wf) -> dict:
    return {
        "id": wf.id,
        "name": wf.name,
        "description": wf.description,
        "trigger": wf.trigger,
        "conditions": wf.conditions or [],
        "actions": wf.actions or [],
        "schedule": wf.schedule,
        "timezone": getattr(wf, "timezone", "Asia/Kolkata") or "Asia/Kolkata",
        "status": wf.status,
        "executor": "native" if (wf.executor or "native") in ("native", "local") else wf.executor,
        "requires_review": bool(getattr(wf, "requires_review", False)),
        "assignee_name": getattr(wf, "assignee_name", "") or "",
        "next_run_at": iso(getattr(wf, "next_run_at", None)),
        "last_run_at": iso(wf.last_run_at),
        "run_count": wf.run_count or 0,
    }


def workflow_run_out(run) -> dict:
    return {
        "id": run.id,
        "workflow_id": run.workflow_id,
        "job_id": getattr(run, "job_id", None),
        "trigger": run.trigger,
        "status": run.status,
        "duration_ms": run.duration_ms,
        "error": run.error,
        "result_summary": getattr(run, "result_summary", "") or "",
        "log": run.log or [],
        "executor": "native" if (run.executor or "native") in ("native", "local") else run.executor,
        "execution_id": getattr(run, "execution_id", "") or "",
        "started_at": iso(getattr(run, "started_at", None)),
        "completed_at": iso(getattr(run, "completed_at", None)),
        "created_at": iso(run.created_at),
    }


def automation_job_out(job) -> dict:
    return {
        "id": job.id,
        "workflow_id": job.workflow_id,
        "name": job.name or job.job_type,
        "job_type": job.job_type,
        "payload": job.payload or {},
        "status": job.status,
        "priority": job.priority if job.priority is not None else 5,
        "attempts": job.attempts or 0,
        "max_attempts": job.max_attempts or 3,
        "last_error": job.last_error or "",
        "current_step": getattr(job, "current_step", "") or "",
        "idempotency_key": job.idempotency_key or "",
        "locked_by": getattr(job, "locked_by", "") or "",
        "result": job.result or {},
        "scheduled_at": iso(job.scheduled_at),
        "started_at": iso(job.started_at),
        "completed_at": iso(job.completed_at),
        "locked_until": iso(job.locked_until),
        "created_at": iso(job.created_at),
        "updated_at": iso(job.updated_at),
    }


def approval_out(req) -> dict:
    return {
        "id": req.id,
        "action_type": req.action_type,
        "title": req.title,
        "reason": req.reason or "",
        "related_entity_type": req.related_entity_type or "",
        "related_entity_id": req.related_entity_id,
        "proposed_payload": req.proposed_payload or {},
        "payload_hash": req.payload_hash or "",
        "evidence_links": req.evidence_links or [],
        "risks": req.risks or [],
        "status": req.status,
        "requested_by": req.requested_by or "",
        "reviewed_by": req.reviewed_by or "",
        "review_comment": req.review_comment or "",
        "requested_at": iso(req.requested_at),
        "reviewed_at": iso(req.reviewed_at),
        "executed_at": iso(getattr(req, "executed_at", None)),
        "expires_at": iso(req.expires_at),
    }


def task_out(task) -> dict:
    return {
        "id": task.id,
        "title": task.title,
        "description": task.description,
        "priority": task.priority,
        "due_date": task.due_date or None,
        "status": task.status,
        "kind": task.kind,
        "lead_id": task.lead_id,
        "opportunity_id": task.opportunity_id,
        "proposal_id": task.proposal_id,
        "assignee_name": task.assignee_name,
        "completed_at": task.completed_at or None,
        "created_at": iso(task.created_at),
    }


def notification_out(n) -> dict:
    return {
        "id": n.id,
        "title": n.title,
        "body": n.body,
        "kind": n.kind,
        "read": n.read,
        "link": n.link,
        "created_at": iso(n.created_at),
    }


def evidence_out(e) -> dict:
    return {
        "id": e.id,
        "field": e.field,
        "value": e.value,
        "source_url": e.source_url,
        "quote": e.quote,
        "retrieved_at": e.retrieved_at,
        "last_checked_at": getattr(e, "last_checked_at", "") or e.retrieved_at,
        "status": e.status,
        "provider": e.provider,
        "confidence": getattr(e, "confidence", None),
        "is_ai_interpreted": bool(getattr(e, "is_ai_interpreted", False)),
        "history": getattr(e, "history", None) or [],
        "opportunity_id": e.opportunity_id,
        "company_id": e.company_id,
    }
