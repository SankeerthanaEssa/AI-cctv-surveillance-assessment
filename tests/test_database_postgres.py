"""Checks against the real PostgreSQL database named in .env.

They add no records and leave no changes behind. They are skipped only when
.env has no password; a wrong password or a stopped server is a failure.
"""

import uuid

import pytest
from sqlalchemy import inspect, select, text

from app.config import settings
from app.database.connection import SessionLocal, check_health, engine
from app.database.init_db import missing_tables
from app.database.models import Base

pytestmark = pytest.mark.skipif(not settings.db_password, reason="DB_PASSWORD is not set in .env")


def test_connects_to_the_configured_database():
    health = check_health()
    assert health.ok, health.message
    assert f"'{settings.db_name}'" in health.message


def test_tables_can_be_created_and_queried():
    """Create every table in a temporary schema, query it, then undo everything."""
    schema = f"test_{uuid.uuid4().hex}"
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
            scoped = connection.execution_options(schema_translate_map={None: schema})
            Base.metadata.create_all(scoped)
            assert set(inspect(connection).get_table_names(schema=schema)) == set(
                Base.metadata.tables
            )
            for table in Base.metadata.sorted_tables:
                assert scoped.execute(select(table)).all() == []
        finally:
            transaction.rollback()
    assert schema not in inspect(engine).get_schema_names()


def test_real_tables_match_the_models():
    assert missing_tables() == [], "Run: python -m app.database.init_db"
    inspector = inspect(engine)
    for name, table in Base.metadata.tables.items():
        columns = {column["name"] for column in inspector.get_columns(name)}
        assert columns == set(table.columns.keys()), name
        assert len(inspector.get_foreign_keys(name)) == len(table.foreign_keys), name
        assert {index["name"] for index in inspector.get_indexes(name)} >= {
            index.name for index in table.indexes
        }, name


def test_real_tables_can_be_queried_through_the_models():
    with SessionLocal() as session:
        for mapper in Base.registry.mappers:
            session.scalars(select(mapper.class_).limit(1)).all()
