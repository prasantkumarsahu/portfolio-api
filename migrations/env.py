"""Alembic migrations. Uses DATABASE_URL from the environment or .env.

Run them against Supabase with the session pooler or direct connection (port 5432), not
the transaction pooler: `uv run alembic upgrade head`.
"""

from logging.config import fileConfig

from alembic import context

from app import models  # noqa: F401 - registers the tables
from app.config import get_settings
from app.db import Base, make_engine, normalize_url

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=normalize_url(get_settings().database_url), target_metadata=target_metadata, literal_binds=True
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = make_engine(get_settings().database_url)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
