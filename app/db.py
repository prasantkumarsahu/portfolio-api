"""Database engine and sessions.

On Vercel every function instance is short-lived, so connections are not pooled here:
Supabase's transaction pooler (Supavisor) does the pooling. Prepared statements are off
because a transaction pooler can hand each statement to a different server connection.
"""

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine, make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import NullPool

from .config import get_settings


class Base(DeclarativeBase):
    pass


# Options some providers add to their connection strings for other clients (Prisma's
# pgbouncer flag, for one). The Postgres driver rejects them, so they are dropped.
FOREIGN_OPTIONS = ("pgbouncer", "connection_limit", "pool_timeout")


def normalize_url(url: str) -> str:
    """The connection string as copied from Supabase, made ready for psycopg."""
    url = url.strip()
    for scheme in ("postgres://", "postgresql://"):
        if url.startswith(scheme):
            url = "postgresql+psycopg://" + url[len(scheme) :]
    if not url.startswith("postgresql+psycopg://"):
        return url
    parsed = make_url(url)
    return parsed.difference_update_query(FOREIGN_OPTIONS).render_as_string(hide_password=False)


def make_engine(url: str) -> Engine:
    url = normalize_url(url)
    if url.startswith("postgresql+psycopg://"):
        return create_engine(url, poolclass=NullPool, connect_args={"prepare_threshold": None})
    return create_engine(url)


@lru_cache
def get_sessionmaker() -> sessionmaker[Session]:
    return sessionmaker(make_engine(get_settings().database_url), expire_on_commit=False)


def get_session() -> Iterator[Session]:
    with get_sessionmaker()() as session:
        yield session
