"""Shared by the tests that use the real videos, YOLO model and PostgreSQL."""

import uuid
from contextlib import contextmanager

import pytest
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from app.analytics.zones import load_zones
from app.cameras import choose_cameras, load_cameras
from app.config import settings
from app.database.connection import engine
from app.database.models import Base

WEIGHTS = settings.models_dir / "yolo26n.pt"
VIDEOS = [settings.data_dir / "cam1.mp4", settings.data_dir / "cam2.mp4"]

needs_real_inputs = pytest.mark.skipif(
    not (settings.db_password and WEIGHTS.exists() and all(v.exists() for v in VIDEOS)),
    reason="needs .env, models/yolo26n.pt, data/cam1.mp4 and data/cam2.mp4",
)



def sample_cameras(*names):
    """The configured cameras with these names, and the zones of all cameras."""
    cameras = load_cameras(settings.config_dir / "cameras.json")
    zones = load_zones(settings.config_dir / "zones.json", [camera.name for camera in cameras])
    return choose_cameras(cameras, list(names)), zones


@contextmanager
def temporary_sessions():
    """Sessions that write to a temporary schema, which is rolled back afterwards."""
    schema = f"test_{uuid.uuid4().hex}"
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
            scoped = connection.execution_options(schema_translate_map={None: schema})
            Base.metadata.create_all(scoped)
            yield sessionmaker(scoped, join_transaction_mode="create_savepoint")
        finally:
            transaction.rollback()


@pytest.fixture
def sessions():
    with temporary_sessions() as factory:
        yield factory


@pytest.fixture(scope="session")
def detector():
    from app.vision.detector import PersonDetector  # slow to load, so only when needed

    return PersonDetector(WEIGHTS, settings.inference_device, settings.tracking_low_confidence)
