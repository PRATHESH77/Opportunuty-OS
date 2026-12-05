"""Human Approval Manager with payload integrity verification and audit logging."""
import hashlib
import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.engine.logger import NotificationDispatcher, utcnow_naive
from app.models import ApprovalRequest

EXTERNAL_COMMITMENT_ACTIONS = {
    "send_external_email",
    "send_proposal_to_customer",
    "submit_tender",
    "accept_commercial_offer",
    "make_payment",
    "share_confidential_info",
}


class ApprovalError(Exception):
    pass


def compute_payload_hash(payload: dict | None) -> str:
    canonical = json.dumps(payload or {}, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class ApprovalManager:
    @staticmethod
    def request_approval(
        db,
        *,
        business_id: str,
        action_type: str,
        title: str,
        reason: str = "",
        related_entity_type: str = "",
        related_entity_id: str | None = None,
        proposed_payload: dict | None = None,
        evidence_links: list[dict] | None = None,
        risks: list[str] | None = None,
        requested_by: str = "Automation Engine",
        expires_hours: int = 72,
    ) -> ApprovalRequest:
        payload_dict = dict(proposed_payload or {})
        payload_hash = compute_payload_hash(payload_dict)

        # Avoid creating duplicate pending requests for the exact same payload
        existing = db.execute(
            select(ApprovalRequest).where(
                ApprovalRequest.business_id == business_id,
                ApprovalRequest.action_type == action_type,
                ApprovalRequest.payload_hash == payload_hash,
                ApprovalRequest.status == "pending",
            )
        ).scalars().first()
        if existing:
            return existing

        now = utcnow_naive()
        req = ApprovalRequest(
            business_id=business_id,
            action_type=action_type[:80],
            title=title[:240],
            reason=reason,
            related_entity_type=related_entity_type[:60],
            related_entity_id=related_entity_id,
            proposed_payload=payload_dict,
            payload_hash=payload_hash,
            evidence_links=list(evidence_links or []),
            risks=list(risks or []),
            status="pending",
            requested_by=requested_by[:160],
            requested_at=now,
            expires_at=now + timedelta(hours=max(1, expires_hours)),
        )
        db.add(req)
        db.flush()

        NotificationDispatcher.dispatch(
            db,
            business_id=business_id,
            title=f"Approval needed: {req.title[:160]}",
            body=reason or f"Action '{action_type}' requires human approval before execution.",
            kind="approval",
            link="/app/automation?tab=approvals",
        )
        NotificationDispatcher.audit(
            db,
            business_id=business_id,
            action="approval.requested",
            entity="approval_request",
            entity_id=req.id,
            actor_name=requested_by,
            meta={"action_type": action_type, "payload_hash": payload_hash},
        )
        db.commit()
        return req

    @staticmethod
    def approve(
        db,
        *,
        business_id: str,
        approval_id: str,
        reviewer_name: str,
        comment: str = "",
        execute_now: bool = True,
    ) -> tuple[ApprovalRequest, dict | None]:
        req = db.get(ApprovalRequest, approval_id)
        if not req or req.business_id != business_id:
            raise ApprovalError("Approval request not found in this workspace.")
        if req.status != "pending":
            raise ApprovalError(f"Approval request is already '{req.status}'.")

        now = utcnow_naive()
        if req.expires_at and req.expires_at < now:
            req.status = "expired"
            db.commit()
            raise ApprovalError("Approval request has expired; create a new request.")

        # Verify payload integrity before approving
        current_hash = compute_payload_hash(req.proposed_payload)
        if current_hash != req.payload_hash:
            raise ApprovalError("Proposed payload changed since request creation; re-request approval.")

        req.status = "approved"
        req.reviewed_by = reviewer_name[:160]
        req.review_comment = comment
        req.reviewed_at = now
        NotificationDispatcher.audit(
            db,
            business_id=business_id,
            action="approval.approved",
            entity="approval_request",
            entity_id=req.id,
            actor_name=reviewer_name,
            meta={"action_type": req.action_type, "comment": comment[:200]},
        )
        db.commit()

        exec_result = None
        if execute_now:
            exec_result = ApprovalManager.execute_approved(db, business_id=business_id, approval_id=req.id, actor_name=reviewer_name)
        return req, exec_result

    @staticmethod
    def reject(
        db,
        *,
        business_id: str,
        approval_id: str,
        reviewer_name: str,
        comment: str = "",
    ) -> ApprovalRequest:
        req = db.get(ApprovalRequest, approval_id)
        if not req or req.business_id != business_id:
            raise ApprovalError("Approval request not found in this workspace.")
        if req.status != "pending":
            raise ApprovalError(f"Approval request is already '{req.status}'.")

        req.status = "rejected"
        req.reviewed_by = reviewer_name[:160]
        req.review_comment = comment
        req.reviewed_at = utcnow_naive()
        NotificationDispatcher.audit(
            db,
            business_id=business_id,
            action="approval.rejected",
            entity="approval_request",
            entity_id=req.id,
            actor_name=reviewer_name,
            meta={"action_type": req.action_type, "comment": comment[:200]},
        )
        db.commit()
        return req

    @staticmethod
    def execute_approved(
        db,
        *,
        business_id: str,
        approval_id: str,
        actor_name: str = "Approval Manager",
    ) -> dict:
        from app.engine.actions import ActionRegistry
        from app.models import Business

        req = db.get(ApprovalRequest, approval_id)
        if not req or req.business_id != business_id:
            raise ApprovalError("Approval request not found in this workspace.")
        if req.status != "approved":
            raise ApprovalError(f"Cannot execute request in status '{req.status}'. Human approval is required.")

        now = utcnow_naive()
        if req.expires_at and req.expires_at < now:
            req.status = "expired"
            db.commit()
            raise ApprovalError("Approval has expired; request fresh approval.")

        # Tampering check: approval is strictly bound to exact payload hash
        if compute_payload_hash(req.proposed_payload) != req.payload_hash:
            raise ApprovalError(
                "Payload integrity check failed: proposed payload was modified after approval. Request approval again."
            )

        business = db.get(Business, business_id)
        if not business:
            raise ApprovalError("Workspace business not found.")

        payload = dict(req.proposed_payload or {})
        payload["_approval_verified_id"] = req.id

        # If this is an external commitment action type with no automated transport,
        # record authorised dispatch safely in audit/entity state rather than fabricating email/portal delivery.
        if req.action_type in EXTERNAL_COMMITMENT_ACTIONS and not ActionRegistry.has_action(req.action_type):
            result = _execute_authorised_external_record(db, business, req, actor_name)
        else:
            result = ActionRegistry.execute(db, business, req.action_type, payload, actor_name=actor_name)

        req.status = "executed"
        req.executed_at = utcnow_naive()
        NotificationDispatcher.audit(
            db,
            business_id=business_id,
            action="approval.executed",
            entity="approval_request",
            entity_id=req.id,
            actor_name=actor_name,
            meta={"action_type": req.action_type, "result": result},
        )
        db.commit()
        return result


def _execute_authorised_external_record(db, business, req: ApprovalRequest, actor_name: str) -> dict:
    from app.models import Lead, LeadInteraction, Opportunity, Proposal

    payload = req.proposed_payload or {}
    if req.action_type == "send_proposal_to_customer" and req.related_entity_id:
        prop = db.get(Proposal, req.related_entity_id)
        if prop and prop.business_id == business.id:
            prop.status = "submitted"
            prop.approved_by_name = req.reviewed_by or actor_name
            prop.submitted_at = utcnow_naive().isoformat()
            return {"proposal_id": prop.id, "status": "submitted", "authorised_by": req.reviewed_by}
    if req.action_type == "submit_tender" and req.related_entity_id:
        opp = db.get(Opportunity, req.related_entity_id)
        if opp and opp.business_id == business.id:
            opp.status = "submitted"
            return {"opportunity_id": opp.id, "status": "submitted", "authorised_by": req.reviewed_by}
    if req.action_type == "send_external_email" and req.related_entity_id:
        lead = db.get(Lead, req.related_entity_id)
        if lead and lead.business_id == business.id:
            db.add(LeadInteraction(
                lead_id=lead.id,
                business_id=business.id,
                kind="email",
                summary=f"Authorised follow-up message approved by {req.reviewed_by}: {str(payload.get('subject') or payload.get('message') or '')[:200]}",
                detail=payload,
                author_name=req.reviewed_by or actor_name,
            ))
            lead.last_interaction_at = utcnow_naive().isoformat()
            return {"lead_id": lead.id, "recorded": True, "authorised_by": req.reviewed_by}
    return {"action_type": req.action_type, "authorised_by": req.reviewed_by, "recorded": True}
