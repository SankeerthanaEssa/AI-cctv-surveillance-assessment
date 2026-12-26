"""Check the database and create any missing tables.

    python -m app.database.init_db           check the connection, create tables
    python -m app.database.init_db --check   check only, change nothing
"""

import sys

from sqlalchemy import inspect

from app.database.connection import check_health, engine
from app.database.models import Base


def missing_tables() -> list[str]:
    """Names of the tables that our models need but the database does not have."""
    existing = set(inspect(engine).get_table_names())
    return sorted(set(Base.metadata.tables) - existing)


def create_tables() -> None:
    """Create missing tables. Existing tables and their data are left alone."""
    Base.metadata.create_all(engine)


def main() -> int:
    health = check_health()
    print(health.message if health.ok else f"Connection failed: {health.message}")
    if not health.ok:
        print("Check that PostgreSQL is running and that the values in .env are correct.")
        return 1

    missing = missing_tables()
    if missing and "--check" not in sys.argv[1:]:
        create_tables()
        print("Created tables:", ", ".join(missing))
        missing = missing_tables()

    if missing:
        print("Missing tables:", ", ".join(missing))
        return 1
    print(f"All {len(Base.metadata.tables)} tables are present.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
