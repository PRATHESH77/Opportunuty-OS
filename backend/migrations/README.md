# Database schema and migrations

## How the schema is created today

The application owns its schema through SQLAlchemy models in `app/models/`
(26 tables across users, businesses, catalogue, opportunities, requirements,
leads, companies, proposals, agents, workflows, tasks, notifications, audit
logs and integrations).

On startup `app/main.py` runs:

```python
Base.metadata.create_all(bind=engine)
```

`Base` is the declarative base in `app/database/base.py`, and
`app/database/models_loader.py` imports every model module so all tables are
registered before `create_all` runs. This is enough for a fresh SQLite file and
for the seeded demo workspace, and it is what the test suite uses.

`create_all` is create-only: it never alters or drops an existing table. Schema
changes to an existing deployment therefore need a migration.

## Adding Alembic for a managed deployment

For production, wrap the same metadata in Alembic so schema changes are
versioned and reviewable:

```bash
cd backend
source .venv/bin/activate
pip install alembic
alembic init migrations
```

In `alembic/env.py` set:

```python
from app.database.base import Base
from app.database import models_loader  # noqa: F401
from app.core.config import settings

config.set_main_option("sqlalchemy.url", settings.DATABASE_URL)
target_metadata = Base.metadata
```

Then create the baseline and apply it:

```bash
alembic revision --autogenerate -m "baseline schema"
alembic upgrade head
```

Once Alembic owns the schema, remove the `create_all` call from the startup
handler (or gate it behind `settings.ENV == "development"`) so migrations are
the single source of truth. Keep running `alembic upgrade head` as a deploy
step before starting the API process.

## SQLite to Supabase PostgreSQL

The models are portable across SQLite and Supabase PostgreSQL using SQLAlchemy 2.0 + Psycopg 3:

1. In `backend/.env`, set your **Supabase Session Pooler** connection string (recommended over direct IPv6 connections and transaction mode):
   `DATABASE_URL=postgresql+psycopg://postgres.[PROJECT-REF]:[YOUR-PASSWORD]@aws-0-[REGION].pooler.supabase.com:5432/postgres?sslmode=require`
2. Ensure dependencies are installed: `pip install -r requirements.txt` (includes `psycopg[binary]>=3.2.0`).
3. Apply the versioned Alembic schema to Supabase PostgreSQL:
   ```bash
   cd backend
   alembic upgrade head
   ```
4. If you have an existing local SQLite database (`opportunityos.db`) with records to preserve, preview and run the optional non-destructive data migration script:
   ```bash
   python -m app.database.migrate_sqlite --source ./opportunityos.db --dry-run
   python -m app.database.migrate_sqlite --source ./opportunityos.db --confirm
   ```
   Your original SQLite file is opened read-only and never modified or deleted.

`app/database/database.py` automatically normalizes `postgresql://`/`postgres://` URLs to `postgresql+psycopg://`, enforces SSL (`sslmode=require`) for remote PostgreSQL hosts, configures connection pooling (`pool_pre_ping=True`, `pool_size`, `max_overflow`, `pool_recycle`), and provides `check_database_health()` for `/api/health`.
