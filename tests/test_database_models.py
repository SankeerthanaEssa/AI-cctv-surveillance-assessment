"""Checks on the database code that do not need a running database."""

from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from app.config import Settings
from app.database.connection import DATABASE_URL
from app.database.models import Base


def test_every_required_table_is_defined():
    assert set(Base.metadata.tables) == {
        "cameras",
        "persons",
        "person_matches",
        "tracking_events",
        "entry_exit_records",
        "zones",
        "zone_visits",
        "restricted_area_alerts",
        "snapshots",
    }


def test_all_times_have_a_time_zone():
    for table in Base.metadata.tables.values():
        for column in table.columns:
            if column.name.endswith("_at"):
                assert column.type.timezone, f"{table.name}.{column.name}"


def test_models_produce_postgresql_tables():
    for table in Base.metadata.sorted_tables:
        assert "CREATE TABLE" in str(CreateTable(table).compile(dialect=postgresql.dialect()))


def test_connection_uses_postgresql():
    assert DATABASE_URL.drivername == "postgresql+psycopg"


def test_password_is_hidden_when_settings_are_printed():
    assert "not-a-real-password" not in repr(Settings(db_password="not-a-real-password"))
