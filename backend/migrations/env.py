from logging.config import fileConfig

from alembic import context

from app.core.config import get_settings, normalize_database_url
from app.database import models_loader  # noqa: F401
from app.database.base import Base
from app.database.database import create_db_engine

config = context.config
normalized_url = normalize_database_url(get_settings().DATABASE_URL)
# Escape `%` so ConfigParser interpolation does not break on URL-encoded passwords.
config.set_main_option("sqlalchemy.url", normalized_url.replace("%", "%%"))

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=normalized_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = create_db_engine(normalized_url)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
