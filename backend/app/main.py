from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import inspect

from app.api.routes import (
    agents,
    analytics,
    auth,
    automation,
    businesses,
    calendar,
    companies,
    contact,
    dashboard,
    discovery,
    integrations,
    leads,
    notifications,
    opportunities,
    proposals,
    search,
    tasks,
)
from app.core.config import settings
from app.core.logging import configure_logging
from app.database.database import SessionLocal, check_database_health, engine, mask_database_url
from app.database import models_loader  # noqa: F401  (ensures all models are registered)
from app.database.base import Base

configure_logging()
logger = logging.getLogger("opportunityos")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    logger.info("Connecting database dialect=%s target=%s", engine.dialect.name, mask_database_url(str(engine.url)))
    # Production and PostgreSQL deployments manage schema via Alembic (`alembic upgrade head`).
    # Keep create_all strictly for local SQLite development & test isolation.
    if settings.is_sqlite and settings.ENV.lower() != "production":
        Base.metadata.create_all(bind=engine)
    else:
        try:
            existing_tables = inspect(engine).get_table_names()
            if "users" not in existing_tables:
                logger.warning(
                    "Database schema not initialized (missing 'users' table). Run `alembic upgrade head` in backend/."
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Database inspection failed during startup: %s", exc)

    db = SessionLocal()
    try:
        from app.engine.executor import migrate_legacy_workflows
        from app.seed import seed_if_empty

        if settings.ENV.lower() != "production":
            migrated = migrate_legacy_workflows(db)
            if migrated:
                logger.info("Migrated %s legacy n8n workflow(s) to native execution", migrated)
            created = seed_if_empty(db)
            if created:
                logger.info("Seeded demo workspace")
    except Exception:  # noqa: BLE001
        logger.exception("Demo seed skipped")
    finally:
        db.close()
    yield


app = FastAPI(
    title="OpportunityOS API",
    description="Autonomous business development platform for Indian MSMEs.",
    version="1.0.0",
    docs_url="/api/docs" if settings.ENV.lower() != "production" else None,
    openapi_url="/api/openapi.json" if settings.ENV.lower() != "production" else None,
    lifespan=lifespan,
)

allowed_origins = [
    origin.strip().rstrip("/")
    for origin in (settings.FRONTEND_URL or "").split(",")
    if origin.strip()
]
if settings.ENV.lower() != "production":
    for dev_origin in ("http://localhost:3000", "http://127.0.0.1:3000"):
        if dev_origin not in allowed_origins:
            allowed_origins.append(dev_origin)

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Workspace-Id"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


for router in (
    auth.router, businesses.router, dashboard.router, discovery.router, opportunities.router,
    leads.router, companies.router, proposals.router, agents.router, automation.router,
    tasks.router, calendar.router, analytics.router, integrations.router, notifications.router,
    search.router, contact.router,
):
    app.include_router(router, prefix=settings.API_PREFIX)


@app.exception_handler(Exception)
async def unhandled_exception(request: Request, exc: Exception):
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "An unexpected server error occurred."})


@app.get("/api/health", tags=["system"])
def health():
    report = check_database_health(engine)
    payload = {
        "status": report["status"],
        "database": report["ok"],
        "dialect": report["dialect"],
        "database_name": report["database_name"],
        "server_version": report["server_version"],
        "ssl_enforced": report["ssl_enforced"],
        "latency_ms": report["latency_ms"],
        "version": "1.0.0",
    }
    if not report["ok"]:
        payload["error"] = report["error"]
        return JSONResponse(status_code=503, content=payload)
    return payload
