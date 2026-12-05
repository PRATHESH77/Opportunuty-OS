"""Verify database connectivity, SSL, and schema readiness against Supabase PostgreSQL or SQLite.

Usage:
    python -m app.database.verify_supabase
"""
import json
import sys

from sqlalchemy import inspect

from app.core.config import get_settings
from app.database import models_loader  # noqa: F401
from app.database.base import Base
from app.database.database import check_database_health, create_db_engine, mask_database_url


def main() -> None:
    cfg = get_settings()
    eng = create_db_engine(cfg.normalized_database_url)
    report = check_database_health(eng)
    expected_tables = sorted(Base.metadata.tables.keys())
    existing_tables: list[str] = []
    missing_tables: list[str] = expected_tables

    if report["ok"]:
        existing_tables = sorted(inspect(eng).get_table_names())
        existing_set = set(existing_tables)
        missing_tables = [t for t in expected_tables if t not in existing_set]

    eng.dispose()
    output = {
        "target": mask_database_url(cfg.normalized_database_url),
        "health": report,
        "expected_table_count": len(expected_tables),
        "existing_table_count": len(existing_tables),
        "missing_tables": missing_tables,
        "ready": bool(report["ok"] and not missing_tables),
        "next_step": (
            "Run `alembic upgrade head` in backend/ to initialize tables."
            if report["ok"] and missing_tables
            else (
                "Check DATABASE_URL in backend/.env and network/SSL access."
                if not report["ok"]
                else "Database connection and schema are ready."
            )
        ),
    }
    print(json.dumps(output, indent=2))
    if not report["ok"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
