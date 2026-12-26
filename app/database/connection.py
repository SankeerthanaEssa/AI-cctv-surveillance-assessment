"""PostgreSQL connection: the engine, sessions and a health check."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from sqlalchemy import URL, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from app.config import settings

# URL.create safely handles symbols such as @ or / inside the password.
DATABASE_URL = URL.create(
    drivername="postgresql+psycopg",
    username=settings.db_user,
    password=settings.db_password or None,
    host=settings.db_host,
    port=settings.db_port,
    database=settings.db_name,
)

# The engine manages a small pool of reusable connections. Creating it does not
# connect yet. pool_pre_ping replaces connections that have gone stale.
engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    connect_args={"connect_timeout": 5},
)

# Usage:
#     with SessionLocal.begin() as session:   # commits, or rolls back on error
#         session.add(...)
SessionLocal = sessionmaker(engine)


PIPELINE_LOCK = 20_261_226  # any fixed number that nothing else in this database uses


@contextmanager
def pipeline_lock() -> Iterator[bool]:
    """Yield True if no other pipeline is running, and keep others out until the end.

    PostgreSQL holds the lock for this connection, so it is released even after a crash.
    """
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        key = {"key": PIPELINE_LOCK}
        locked = connection.execute(text("SELECT pg_try_advisory_lock(:key)"), key).scalar()
        try:
            yield locked
        finally:
            if locked:
                connection.execute(text("SELECT pg_advisory_unlock(:key)"), key)


def pipeline_is_running() -> bool:
    with pipeline_lock() as free:
        return not free


@dataclass(frozen=True)
class DatabaseHealth:
    ok: bool
    message: str


def check_health() -> DatabaseHealth:
    """Run a small query to prove that PostgreSQL answers. Never raises on failure."""
    try:
        with engine.connect() as connection:
            database, version = connection.execute(
                text("SELECT current_database(), current_setting('server_version')")
            ).one()
    except SQLAlchemyError as error:
        reason = str(getattr(error, "orig", None) or error).strip()
        return DatabaseHealth(False, reason)
    return DatabaseHealth(True, f"Connected to '{database}' on PostgreSQL {version}")
