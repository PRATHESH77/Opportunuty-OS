"""Optional, non-destructive migration script from local SQLite to Supabase PostgreSQL.

Usage:
    # Inspect source records and validate target schema without writing (dry run):
    python -m app.database.migrate_sqlite --source ./opportunityos.db --dry-run

    # Execute migration after running `alembic upgrade head` on target Supabase DB:
    python -m app.database.migrate_sqlite --source ./opportunityos.db --confirm

The source SQLite database is opened read-only and never modified or deleted.
"""
from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
import sys
from typing import Any

from sqlalchemy import Boolean, DateTime, JSON, func, inspect, select
from sqlalchemy.engine import Engine

from app.core.config import BACKEND_DIR, normalize_database_url, settings
from app.database import models_loader  # noqa: F401
from app.database.base import Base
from app.database.database import create_db_engine, mask_database_url


def _coerce_value(col, val: Any) -> Any:
    if val is None:
        return None
    col_type = col.type
    if isinstance(col_type, Boolean):
        if isinstance(val, bool):
            return val
        if isinstance(val, int):
            return bool(val)
        if isinstance(val, str):
            return val.strip().lower() in ("1", "true", "yes", "t")
    if isinstance(col_type, DateTime):
        if isinstance(val, datetime):
            return val
        if isinstance(val, str):
            s = val.strip()
            if not s:
                return None
            try:
                return datetime.fromisoformat(s.replace("Z", "+00:00")).replace(tzinfo=None)
            except ValueError:
                return None
    if isinstance(col_type, JSON):
        if isinstance(val, (dict, list)):
            return val
        if isinstance(val, str):
            s = val.strip()
            if not s:
                return {} if col.default and col.default.arg is dict else []
            try:
                return json.loads(s)
            except json.JSONDecodeError:
                return val
    return val


def migrate_sqlite_to_postgres(
    source_path: str | Path,
    target_url: str | None = None,
    *,
    confirm: bool = False,
) -> dict:
    """Copy rows from a SQLite file into a migrated PostgreSQL/target database.

    When `confirm=False` (default / dry-run), inspects schemas, counts rows, and
    checks duplicates without modifying the target database.
    """
    src_file = Path(source_path).resolve()
    if not src_file.exists():
        raise FileNotFoundError(f"Source SQLite file not found: {src_file}")

    src_url = f"sqlite:///{src_file.as_posix()}"
    resolved_target = normalize_database_url(target_url or settings.normalized_database_url)
    if resolved_target == src_url:
        raise ValueError("Target database URL cannot be the same file as the source SQLite database.")

    src_engine: Engine = create_db_engine(src_url)
    tgt_engine: Engine = create_db_engine(resolved_target)

    src_tables = set(inspect(src_engine).get_table_names())
    tgt_tables = set(inspect(tgt_engine).get_table_names())

    tables_in_order = list(Base.metadata.sorted_tables)
    missing_target = [t.name for t in tables_in_order if t.name in src_tables and t.name not in tgt_tables]
    if missing_target:
        raise RuntimeError(
            f"Target database is missing tables {missing_target}. Run `alembic upgrade head` against target first."
        )

    report_tables: list[dict] = []
    errors: list[dict] = []
    total_source = 0
    total_inserted = 0
    total_skipped = 0

    for table in tables_in_order:
        if table.name not in src_tables:
            report_tables.append(
                {
                    "table": table.name,
                    "source_count": 0,
                    "inserted": 0,
                    "skipped_duplicates": 0,
                    "target_count_after": 0,
                }
            )
            continue

        with src_engine.connect() as sconn:
            src_rows = sconn.execute(select(table)).mappings().all()

        src_count = len(src_rows)
        total_source += src_count

        with tgt_engine.connect() as tconn:
            existing_ids = {
                r[0] for r in tconn.execute(select(table.c.id)).all()
            } if "id" in table.c else set()
            existing_emails = (
                {r[0] for r in tconn.execute(select(table.c.email)).all()}
                if table.name == "users" and "email" in table.c
                else set()
            )
            existing_slugs = (
                {r[0] for r in tconn.execute(select(table.c.slug)).all()}
                if table.name == "businesses" and "slug" in table.c
                else set()
            )
            before_count = tconn.execute(select(func.count()).select_from(table)).scalar_one()

        to_insert: list[dict] = []
        skipped = 0
        for row in src_rows:
            row_id = row.get("id")
            if row_id and row_id in existing_ids:
                skipped += 1
                continue
            if table.name == "users" and row.get("email") in existing_emails:
                skipped += 1
                continue
            if table.name == "businesses" and row.get("slug") in existing_slugs:
                skipped += 1
                continue

            cleaned = {col.name: _coerce_value(col, row.get(col.name)) for col in table.columns}
            to_insert.append(cleaned)
            if row_id:
                existing_ids.add(row_id)
            if table.name == "users" and row.get("email"):
                existing_emails.add(row.get("email"))
            if table.name == "businesses" and row.get("slug"):
                existing_slugs.add(row.get("slug"))

        inserted = 0
        if confirm and to_insert:
            try:
                with tgt_engine.begin() as tconn:
                    tconn.execute(table.insert(), to_insert)
                inserted = len(to_insert)
            except Exception as exc:  # noqa: BLE001
                errors.append({"table": table.name, "error": str(exc)})
                inserted = 0
        elif not confirm:
            inserted = 0

        with tgt_engine.connect() as tconn:
            after_count = tconn.execute(select(func.count()).select_from(table)).scalar_one()

        total_inserted += inserted
        total_skipped += skipped
        report_tables.append(
            {
                "table": table.name,
                "source_count": src_count,
                "would_insert": len(to_insert) if not confirm else inserted,
                "inserted": inserted,
                "skipped_duplicates": skipped,
                "target_count_before": before_count,
                "target_count_after": after_count,
            }
        )

    src_engine.dispose()
    tgt_engine.dispose()

    return {
        "mode": "execute" if confirm else "dry_run",
        "source": str(src_file),
        "target": mask_database_url(resolved_target),
        "total_source_rows": total_source,
        "total_inserted": total_inserted,
        "total_skipped_duplicates": total_skipped,
        "errors": errors,
        "tables": report_tables,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Safely migrate OpportunityOS SQLite data into Supabase PostgreSQL."
    )
    parser.add_argument(
        "--source",
        default=str(BACKEND_DIR / "opportunityos.db"),
        help="Path to the existing SQLite database file.",
    )
    parser.add_argument(
        "--target",
        default="",
        help="Target PostgreSQL DATABASE_URL (defaults to DATABASE_URL from backend/.env).",
    )
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="Actually write rows to target DB. Without --confirm, runs in dry-run mode.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Explicitly preview migration counts without writing (default behavior).",
    )
    args = parser.parse_args()

    execute = bool(args.confirm and not args.dry_run)
    try:
        report = migrate_sqlite_to_postgres(
            args.source,
            target_url=args.target or None,
            confirm=execute,
        )
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2), file=sys.stderr)
        sys.exit(1)

    print(json.dumps({"ok": len(report["errors"]) == 0, **report}, indent=2))
    if report["errors"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
