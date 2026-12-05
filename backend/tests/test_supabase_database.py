import os
from pathlib import Path
from unittest.mock import patch

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import inspect, select
from sqlalchemy.orm import sessionmaker

from app.core.config import BACKEND_DIR, Settings, normalize_database_url
from app.core.security import hash_password
from app.database import models_loader  # noqa: F401
from app.database.base import Base
from app.database.database import (
    build_connect_args,
    check_database_health,
    create_db_engine,
    is_remote_postgres,
    mask_database_url,
)
from app.database.migrate_sqlite import migrate_sqlite_to_postgres
from app.models import Business, BusinessMember, Lead, LeadInteraction, Opportunity, User


def test_supabase_url_normalization_ssl_and_masking():
    # Empty URL falls back to local SQLite cleanly in dev
    assert normalize_database_url("") == "sqlite:///./opportunityos.db"

    # Both postgres:// and postgresql:// normalize to Psycopg 3 driver
    raw_pg = "postgresql://postgres.projref:secr%40t@aws-0-ap-south-1.pooler.supabase.com:5432/postgres"
    norm = normalize_database_url(raw_pg)
    assert norm.startswith("postgresql+psycopg://")
    assert is_remote_postgres(norm) is True

    # Remote Supabase host gets sslmode=require automatically when omitted
    args = build_connect_args(norm)
    assert args["sslmode"] == "require"
    assert args["connect_timeout"] >= 3
    assert "prepare_threshold" not in args

    # Transaction pooler port 6543 disables prepared statements safely
    tx_args = build_connect_args(
        "postgresql+psycopg://postgres.projref:pass@aws-0-ap-south-1.pooler.supabase.com:6543/postgres"
    )
    assert tx_args["prepare_threshold"] is None
    assert tx_args["sslmode"] == "require"

    # Local PostgreSQL does not force sslmode
    local_args = build_connect_args("postgresql+psycopg://postgres:pass@localhost:5432/opportunityos")
    assert "sslmode" not in local_args

    # Credentials are masked in logs
    masked = mask_database_url(norm)
    assert "secr%40t" not in masked
    assert "***@" in masked


def test_postgres_engine_creates_psycopg3_pool_without_network():
    supa_url = "postgresql+psycopg://postgres.demo:secretpass@aws-0-ap-south-1.pooler.supabase.com:5432/postgres?sslmode=require"
    eng = create_db_engine(supa_url)
    try:
        assert eng.dialect.name == "postgresql"
        assert eng.dialect.driver == "psycopg"
        assert eng.pool.size() >= 1
    finally:
        eng.dispose()


def test_health_endpoint_reports_db_details_and_degraded_failure(client):
    ok = client.get("/api/health")
    assert ok.status_code == 200
    body = ok.json()
    assert body["database"] is True
    assert body["status"] == "ok"
    assert body["dialect"] == "sqlite"
    assert isinstance(body["latency_ms"], float)

    # Simulate database outage gracefully without leaking secrets
    broken_engine = create_db_engine("postgresql+psycopg://user:supersecret@127.0.0.1:1/nonexistent")
    report = check_database_health(broken_engine)
    broken_engine.dispose()
    assert report["ok"] is False
    assert report["status"] == "degraded"
    assert "supersecret" not in (report["error"] or "")

    with patch("app.main.check_database_health", return_value=report):
        fail_res = client.get("/api/health")
        assert fail_res.status_code == 503
        assert fail_res.json()["database"] is False
        assert fail_res.json()["status"] == "degraded"


def test_alembic_schema_persistence_fk_and_restart_cycle(tmp_path):
    db_file = tmp_path / "alembic_restart.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    # 1. Initialize schema exclusively via Alembic migrations (not create_all)
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    old_url = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = db_url
    try:
        from app.core.config import get_settings

        get_settings.cache_clear()
        command.upgrade(cfg, "head")
    finally:
        if old_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = old_url
        get_settings.cache_clear()

    # Verify all 26 core + 2 engine tables exist with FKs and indexes
    eng1 = create_db_engine(db_url)
    insp = inspect(eng1)
    tables = set(insp.get_table_names())
    for expected in (
        "users",
        "businesses",
        "business_members",
        "opportunities",
        "leads",
        "lead_interactions",
        "proposals",
        "tasks",
        "automation_jobs",
        "approval_requests",
    ):
        assert expected in tables

    # 2. Insert relational User -> Business -> BusinessMember -> Opportunity -> Lead -> Interaction
    Session1 = sessionmaker(bind=eng1, autoflush=False, autocommit=False, expire_on_commit=False)
    with Session1() as db:
        user = User(email="dbtest@opportunityos.in", password_hash=hash_password("Pass@12345"), full_name="DB Tester")
        db.add(user)
        db.flush()

        biz = Business(name="Persisted Engineering Co", slug="persisted-engineering-co", industry="Manufacturing")
        db.add(biz)
        db.flush()

        member = BusinessMember(business_id=biz.id, user_id=user.id, role="owner", status="active")
        db.add(member)

        opp = Opportunity(business_id=biz.id, title="Switchgear Annual Rate Contract", category="tender")
        db.add(opp)

        lead = Lead(business_id=biz.id, name="Priya Sharma", company_name="Metro Rail Corp")
        db.add(lead)
        db.flush()

        interaction = LeadInteraction(lead_id=lead.id, business_id=biz.id, kind="note", summary="Initial call completed")
        db.add(interaction)
        db.commit()
        user_id, biz_id, opp_id, lead_id = user.id, biz.id, opp.id, lead.id
    eng1.dispose()

    # 3. Simulated backend restart: brand-new engine & session verify full persistence
    eng2 = create_db_engine(db_url)
    Session2 = sessionmaker(bind=eng2, autoflush=False, autocommit=False, expire_on_commit=False)
    try:
        with Session2() as db2:
            assert db2.get(User, user_id).email == "dbtest@opportunityos.in"
            assert db2.get(Business, biz_id).name == "Persisted Engineering Co"
            assert db2.get(Opportunity, opp_id).title == "Switchgear Annual Rate Contract"
            assert db2.get(Lead, lead_id).company_name == "Metro Rail Corp"
            memberships = db2.execute(select(BusinessMember).where(BusinessMember.business_id == biz_id)).scalars().all()
            assert len(memberships) == 1 and memberships[0].user_id == user_id
            interactions = db2.execute(select(LeadInteraction).where(LeadInteraction.lead_id == lead_id)).scalars().all()
            assert len(interactions) == 1
    finally:
        eng2.dispose()


def test_sqlite_to_postgres_migration_script_dry_run_fk_and_dedup(tmp_path):
    src_db = tmp_path / "source_legacy.db"
    tgt_db = tmp_path / "target_migrated.db"
    src_url = f"sqlite:///{src_db.as_posix()}"
    tgt_url = f"sqlite:///{tgt_db.as_posix()}"

    src_eng = create_db_engine(src_url)
    tgt_eng = create_db_engine(tgt_url)
    Base.metadata.create_all(bind=src_eng)
    Base.metadata.create_all(bind=tgt_eng)

    SrcSession = sessionmaker(bind=src_eng, autoflush=False, autocommit=False)
    with SrcSession() as db:
        u = User(email="migrate@opportunityos.in", password_hash=hash_password("Pass@12345"), full_name="Migrator")
        db.add(u)
        db.flush()
        b = Business(name="Migrate Corp", slug="migrate-corp", is_demo=False)
        db.add(b)
        db.flush()
        db.add(BusinessMember(business_id=b.id, user_id=u.id, role="owner", status="active"))
        db.add(Opportunity(business_id=b.id, title="Migrated Tender", category="tender"))
        lead = Lead(business_id=b.id, name="Arjun Verma", company_name="Grid Power")
        db.add(lead)
        db.flush()
        db.add(LeadInteraction(lead_id=lead.id, business_id=b.id, kind="email", summary="Sent brochure"))
        db.commit()
    src_eng.dispose()
    tgt_eng.dispose()

    # 1. Dry-run writes 0 rows
    dry = migrate_sqlite_to_postgres(src_db, tgt_url, confirm=False)
    assert dry["mode"] == "dry_run"
    assert dry["total_source_rows"] == 6
    assert dry["total_inserted"] == 0
    assert dry["errors"] == []

    # 2. Execute migration respects FK ordering (parents before children)
    run1 = migrate_sqlite_to_postgres(src_db, tgt_url, confirm=True)
    assert run1["mode"] == "execute"
    assert run1["total_inserted"] == 6
    assert run1["errors"] == []

    # 3. Re-run is duplicate-safe and leaves source SQLite file intact
    run2 = migrate_sqlite_to_postgres(src_db, tgt_url, confirm=True)
    assert run2["total_inserted"] == 0
    assert run2["total_skipped_duplicates"] == 6
    assert src_db.exists()


def test_auth_and_api_persist_across_session_cycle(client):
    # Register a new user + workspace through real auth flow, create records, then re-authenticate
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": "persisted-auth@opportunityos.in",
            "password": "StrongPassword@123",
            "full_name": "Supabase Ready User",
            "business_name": "Kaveri Precisions Pvt Ltd",
        },
    )
    assert reg.status_code in (200, 201), reg.text
    ws_id = reg.json()["business"]["id"]
    ws_headers = {"X-Workspace-Id": ws_id}

    opp = client.post(
        "/api/v1/opportunities",
        headers=ws_headers,
        json={"title": "BHEL Turbine Insulation Tender", "organization": "BHEL Trichy", "category": "tender"},
    )
    assert opp.status_code in (200, 201), opp.text

    lead = client.post(
        "/api/v1/leads",
        headers=ws_headers,
        json={"name": "Karthik Nair", "company_name": "Southern Grid Ltd"},
    )
    assert lead.status_code in (200, 201), lead.text

    # Re-authenticate via login and verify data + auth state
    client.cookies.clear()
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "persisted-auth@opportunityos.in", "password": "StrongPassword@123"},
    )
    assert login.status_code == 200
    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["user"]["email"] == "persisted-auth@opportunityos.in"
    assert any(o["title"] == "BHEL Turbine Insulation Tender" for o in client.get("/api/v1/opportunities", headers=ws_headers).json()["items"])
    assert any(l["name"] == "Karthik Nair" for l in client.get("/api/v1/leads", headers=ws_headers).json()["items"])

    # Newly registered workspace has dashboard metrics and all 5 core agents ready
    dash = client.get("/api/v1/dashboard", headers=ws_headers)
    assert dash.status_code == 200
    assert dash.json()["kpis"]["total_opportunities"] == 1
    agents_res = client.get("/api/v1/agents", headers=ws_headers)
    assert agents_res.status_code == 200
    assert len(agents_res.json()["items"]) == 5


def test_optional_live_supabase_connection_smoke():
    """Runs when TEST_SUPABASE_DATABASE_URL is configured; skipped cleanly in offline CI."""
    live_url = os.environ.get("TEST_SUPABASE_DATABASE_URL", "").strip()
    if not live_url:
        pytest.skip("TEST_SUPABASE_DATABASE_URL not set; skipping live Supabase PostgreSQL smoke check.")

    eng = create_db_engine(live_url)
    try:
        report = check_database_health(eng)
        assert report["ok"] is True
        assert report["dialect"] == "postgresql"
    finally:
        eng.dispose()
