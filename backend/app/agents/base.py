"""Shared agent execution helpers and business context."""
import time
from datetime import datetime

from sqlalchemy import select


class IntegrationNotConfigured(Exception):
    pass


class AgentCancelledError(Exception):
    pass


class DuplicateRunError(Exception):
    pass


class StepLog:
    def __init__(self):
        self.steps = []
        self.started = time.time()

    def add(self, name: str, status: str = "done", detail: str = "", **extra):
        self.steps.append({
            "name": name,
            "status": status,
            "detail": detail,
            "at": datetime.utcnow().isoformat(),
            "elapsed_ms": int((time.time() - self.started) * 1000),
            **extra,
        })

    def duration_ms(self) -> int:
        return int((time.time() - self.started) * 1000)


class AgentContext:
    def __init__(
        self,
        db,
        business,
        agent,
        params,
        log: StepLog,
        user_name: str = "",
        run_id: str = "",
        timeout_seconds: int = 60,
    ):
        from app.models import BusinessCertification, BusinessDocument, BusinessProduct, BusinessService

        self.db = db
        self.business = business
        self.agent = agent
        self.params = params or {}
        self.log = log
        self.user_name = user_name
        self.run_id = run_id
        self.timeout_seconds = timeout_seconds
        self.products = db.execute(select(BusinessProduct).where(BusinessProduct.business_id == business.id)).scalars().all()
        self.services = db.execute(select(BusinessService).where(BusinessService.business_id == business.id)).scalars().all()
        self.certifications = db.execute(select(BusinessCertification).where(BusinessCertification.business_id == business.id)).scalars().all()
        self.documents = db.execute(select(BusinessDocument).where(BusinessDocument.business_id == business.id)).scalars().all()

    def check_cancelled(self) -> None:
        if not self.run_id:
            return
        from app.models import AgentRun

        run = self.db.get(AgentRun, self.run_id)
        if run and run.status == "cancelled":
            raise AgentCancelledError("Run was cancelled by user.")
