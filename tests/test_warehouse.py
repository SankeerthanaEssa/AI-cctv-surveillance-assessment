"""Processes the warehouse video alone, as in the main demonstration.

Three people are visible: two stand talking, and one walks through with a pallet truck.
"""

import uuid

import pytest
from fastapi.testclient import TestClient

from app import pipeline
from app.api import routes
from app.cameras import CameraConfig, choose_cameras
from app.config import settings
from app.main import app
from app.pipeline import Run, run_pipeline
from tests.conftest import needs_real_inputs, sample_cameras, temporary_sessions

needs_warehouse = pytest.mark.skipif(
    not (settings.data_dir / "warehouse.mp4").exists(), reason="needs data/warehouse.mp4"
)

CAMERAS = [CameraConfig(name, f"{name}.mp4") for name in ("a", "b", "c")]


def test_cameras_can_be_chosen_by_name():
    assert choose_cameras(CAMERAS, None) == CAMERAS
    assert choose_cameras(CAMERAS, ["c", "a"]) == [CAMERAS[0], CAMERAS[2]]
    with pytest.raises(ValueError, match="Unknown camera: x. Choose from: a, b, c"):
        choose_cameras(CAMERAS, ["a", "x"])


@needs_real_inputs
def test_unknown_camera_stops_before_anything_is_processed(monkeypatch):
    monkeypatch.setattr("sys.argv", ["pipeline", "--camera", "nowhere"])
    monkeypatch.setattr(pipeline, "setup_logging", lambda: None)
    monkeypatch.setattr(pipeline, "run_pipeline", lambda *args: pytest.fail("must not run"))
    assert pipeline.main() == 1


@pytest.fixture(scope="module")
def warehouse(detector, tmp_path_factory):
    cameras, zones = sample_cameras("warehouse")
    with temporary_sessions() as sessions:
        run = Run(data_dir=tmp_path_factory.mktemp("warehouse"), save_video=True)
        run_pipeline(cameras, detector, sessions, run, zones=zones)
        yield sessions, run


@pytest.fixture
def client(warehouse, monkeypatch):
    sessions, run = warehouse

    def session():
        with sessions() as current:
            yield current

    monkeypatch.setitem(app.dependency_overrides, routes.get_session, session)
    monkeypatch.setattr(routes, "settings", settings.__class__(data_dir=run.data_dir))
    return TestClient(app)


@needs_real_inputs
@needs_warehouse
def test_one_camera_run(warehouse, client):
    run = warehouse[1]
    assert run.failed == [] and list(run.counts) == ["warehouse"]
    counts = run.counts["warehouse"]
    # At least the three real people. Overlapping people can get more than one track.
    assert 3 <= counts["started"] <= 5
    assert counts["started"] == counts["ended"]

    (item,) = client.get("/api/runs").json()["items"]
    assert (item["run_id"], item["cameras"]) == (str(run.id), ["warehouse"])
    persons = client.get("/api/persons", params={"run_id": str(run.id)}).json()
    assert persons["total"] == counts["started"]
    (video,) = client.get("/api/videos", params={"run_id": str(run.id)}).json()
    assert client.get(video["url"]).headers["content-type"] == "video/mp4"


@needs_real_inputs
@needs_warehouse
def test_only_the_walking_person_raises_an_alert(warehouse, client):
    (alert,) = client.get("/api/alerts").json()["items"]
    assert alert["zone_name"] == "pallet_aisle"
    assert client.get(alert["snapshot"]["url"]).status_code == 200
    zones = {visit["zone_name"] for visit in client.get("/api/zone-visits").json()["items"]}
    assert zones == {"pallet_aisle", "shelf_corner"}


@needs_real_inputs
@needs_warehouse
def test_one_camera_has_nothing_to_match(warehouse, client):
    run_id = str(warehouse[1].id)
    summary = client.get("/api/matches/summary", params={"run_id": run_id}).json()
    assert (summary["pairs"], summary["best_similarity"]) == (0, None)
    assert client.get("/api/matches", params={"run_id": run_id}).json()["total"] == 0
    other = client.get("/api/persons", params={"run_id": str(uuid.uuid4())}).json()
    assert other["total"] == 0
