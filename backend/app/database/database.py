"""Database engine, connection pooling (Supabase PostgreSQL & SQLite), and health checks."""
from collections.abc import Generator
import logging
import time
from urllib.parse import parse_qs, urlsplit

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import normalize_database_url, settings

logger = logging.getLogger("opportunityos.database")


def mask_database_url(url: str | None) -> str:
    """Return a log-safe URL with any password redacted."""
    raw = (url or "").strip()
    if not raw or raw.startswith("sqlite"):
        return raw
    try:
        parts = urlsplit(raw)
        host_part = parts.hostname or ""
        if parts.port:
            host_part = f"{host_part}:{parts.port}"
        auth_part = ""
        if parts.username:
            auth_part = f"{parts.username}:***@" if parts.password is not None else f"{parts.username}@"
        query = f"?{parts.query}" if parts.query else ""
        return f"{parts.scheme}://{auth_part}{host_part}{parts.path}{query}"
    except Exception:  # noqa: BLE001
        return "<database-url>"


def is_remote_postgres(url: str) -> bool:
    """Return True when url points to a non-local PostgreSQL host (e.g. Supabase)."""
    norm = normalize_database_url(url)
    if not norm.startswith("postgresql"):
        return False
    host = (urlsplit(norm).hostname or "").lower()
    return host not in ("", "localhost", "127.0.0.1", "::1")


def build_connect_args(database_url: str) -> dict:
    """Build SQLAlchemy/Psycopg 3 connection arguments for SQLite or Supabase PostgreSQL."""
    norm = normalize_database_url(database_url)
    if norm.startswith("sqlite"):
        return {"check_same_thread": False}

    parts = urlsplit(norm)
    query_params = {k.lower(): v for k, v in parse_qs(parts.query).items()}
    connect_args: dict = {"connect_timeout": max(3, int(settings.DB_CONNECT_TIMEOUT))}

    # Enforce SSL automatically for remote PostgreSQL hosts (such as Supabase) unless configured in URL
    if "sslmode" not in query_params:
        if settings.DB_SSL_MODE:
            connect_args["sslmode"] = settings.DB_SSL_MODE
        elif is_remote_postgres(norm):
            connect_args["sslmode"] = "require"

    # PgBouncer transaction pooler (port 6543) does not support server-side prepared statements
    try:
        if parts.port == 6543:
            connect_args["prepare_threshold"] = None
    except ValueError:
        pass

    return connect_args


def create_db_engine(database_url: str | None = None) -> Engine:
    """Create a SQLAlchemy 2.0 Engine with appropriate pooling for SQLite or Supabase PostgreSQL."""
    norm = normalize_database_url(database_url or settings.normalized_database_url)
    connect_args = build_connect_args(norm)

    if norm.startswith("sqlite"):
        return create_engine(
            norm,
            pool_pre_ping=True,
            connect_args=connect_args,
        )

    return create_engine(
        norm,
        pool_pre_ping=True,
        pool_size=max(1, int(settings.DB_POOL_SIZE)),
        max_overflow=max(0, int(settings.DB_MAX_OVERFLOW)),
        pool_recycle=max(60, int(settings.DB_POOL_RECYCLE)),
        pool_timeout=30,
        connect_args=connect_args,
    )


engine = create_db_engine(settings.normalized_database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def check_database_health(target_engine: Engine | None = None) -> dict:
    """Verify database connectivity and SQL execution with graceful error reporting."""
    eng = target_engine or engine
    dialect = eng.dialect.name
    url_str = str(eng.url)
    connect_args = build_connect_args(url_str) if dialect == "postgresql" else {}
    ssl_enforced = ("sslmode=require" in url_str.lower()) or (connect_args.get("sslmode") == "require")
    started = time.perf_counter()

    try:
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))
            database_name = None
            server_version = None
            if dialect == "postgresql":
                row = conn.execute(text("SELECT current_database(), current_setting('server_version')")).first()
                if row:
                    database_name, server_version = row[0], row[1]
            elif dialect == "sqlite":
                row = conn.execute(text("SELECT sqlite_version()")).first()
                server_version = row[0] if row else None
                database_name = "sqlite"

        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        return {
            "ok": True,
            "status": "ok",
            "dialect": dialect,
            "database_name": database_name,
            "server_version": server_version,
            "ssl_enforced": ssl_enforced,
            "latency_ms": latency_ms,
            "error": None,
        }
    except Exception as exc:  # noqa: BLE001
        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        logger.warning(
            "Database health check failed (%s, target=%s): %s",
            dialect,
            mask_database_url(url_str),
            exc,
        )
        return {
            "ok": False,
            "status": "degraded",
            "dialect": dialect,
            "database_name": None,
            "server_version": None,
            "ssl_enforced": ssl_enforced,
            "latency_ms": latency_ms,
            "error": "Database connection unavailable.",
        }


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
