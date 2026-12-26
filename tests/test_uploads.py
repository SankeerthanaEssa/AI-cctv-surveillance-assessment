"""Uploading a video, drawing restricted zones and processing it.

Uses real videos, the real models and PostgreSQL. Files go to a temporary folder and
records to a temporary schema that is undone afterwards.
"""

import json
import sys
import time
import uuid

import cv2
import numpy as np
import psutil
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app import pipeline, uploads
from app.analytics.zones import ZoneCheck
from app.api import routes, upload_routes
from app.cameras import load_cameras
from app.config import settings
from app.database.connection import pipeline_is_running, pipeline_lock
from app.database.models import Base, Camera, EntryExitRecord, Person, Zone, ZoneVisit
from app.database.repository import delete_upload_records
from app.main import app
from tests.conftest import needs_real_inputs, temporary_sessions

pytestmark = needs_real_inputs
WAREHOUSE = settings.data_dir / "warehouse.mp4"
needs_warehouse = pytest.mark.skipif(not WAREHOUSE.exists(), reason="needs data/warehouse.mp4")

AISLE = [[0.34, 0.72], [0.62, 0.72], [0.82, 1.0], [0.4, 1.0]]
SQUARE = [[0.1, 0.1], [0.3, 0.1], [0.3, 0.3], [0.1, 0.3]]


def make_video(path, seconds=2, fps=5, size=(320, 240)):
    """A video of an empty grey room."""
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, size)
    for _ in range(round(seconds * fps)):
        writer.write(np.full((size[1], size[0], 3), 90, np.uint8))
    writer.release()
    return path.read_bytes()


@pytest.fixture(scope="module")
def database():
    with temporary_sessions() as sessions:
        yield sessions


@pytest.fixture
def started(monkeypatch):
    """The uploads that were started. The program itself is replaced by a waiting one."""
    calls = []

    def command(upload_id):
        calls.append(upload_id)
        return [sys.executable, "-c", "import time; time.sleep(60)"]

    monkeypatch.setattr(uploads, "command", command)
    yield calls
    for upload_id in calls:
        stop(upload_id)


def stop(upload_id):
    try:
        process = psutil.Process(uploads.load(upload_id).pid)
        for one in [*process.children(recursive=True), process]:
            one.kill()
        process.wait(5)
    except (psutil.Error, uploads.UploadError, TypeError):
        pass


@pytest.fixture
def client(database, tmp_path, monkeypatch, started):
    def session():
        with database() as current:
            yield current

    # The memory test sets its own limit. Here, other programs must not cause failures.
    changed = settings.__class__(data_dir=tmp_path, min_free_memory_mb=0)
    for module in (uploads, upload_routes, routes, pipeline):
        monkeypatch.setattr(module, "settings", changed)
    monkeypatch.setattr(pipeline, "SessionLocal", database)
    monkeypatch.setitem(app.dependency_overrides, routes.get_session, session)
    return TestClient(app)


def send(client, content, name="room.mp4", **headers):
    return client.post(
        "/api/uploads",
        params={"file_name": name},
        content=content,
        headers={"Content-Type": "video/mp4", **headers},
    )


@pytest.fixture
def room(client, tmp_path):
    """An uploaded video without people."""
    response = send(client, make_video(tmp_path / "room.mp4"))
    assert response.status_code == 201, response.text
    return response.json()


def folders(tmp_path):
    root = tmp_path / "uploads"
    return list(root.iterdir()) if root.exists() else []


# --- Upload ---


def test_upload_is_saved_and_described(client, room, tmp_path):
    assert (room["file_name"], room["state"], room["zones"]) == ("room.mp4", "uploaded", [])
    assert (room["width"], room["height"], room["duration_seconds"]) == (320, 240, 2)
    assert room["camera_name"] == f"upload-{room['id'][:8]}"
    saved = tmp_path / "uploads" / room["id"] / "video.mp4"
    assert saved.read_bytes() == (tmp_path / "room.mp4").read_bytes()
    listed = client.get("/api/uploads").json()
    assert listed["items"] == [room]
    assert listed["limits"] == {"max_megabytes": 500, "max_minutes": 10}
    assert client.get(f"/api/uploads/{room['id']}").json() == room


def test_wrong_files_are_refused_and_removed(client, tmp_path):
    good = make_video(tmp_path / "good.mp4")
    cases = [
        (send(client, good, "clip.avi"), 415, "Choose an MP4"),
        (send(client, b"just some text", "notes.mp4"), 415, "not an MP4"),
        (send(client, b"", "empty.mp4"), 415, "not an MP4"),
        (send(client, good[: len(good) // 2], "half.mp4"), 422, "damaged"),
        (send(client, good, **{"Content-Type": "text/plain"}), 415, "Choose an MP4"),
        (send(client, good, **{"Content-Length": str(501 * 1024 * 1024)}), 413, "500 MB"),
    ]
    for response, status, message in cases:
        assert response.status_code == status, response.text
        assert message in response.json()["detail"]
    assert folders(tmp_path) == []


def test_size_is_counted_when_it_is_not_announced(client, tmp_path, monkeypatch):
    small = settings.__class__(data_dir=tmp_path, max_upload_mb=1)
    monkeypatch.setattr(uploads, "settings", small)

    def parts():  # sent in parts, so there is no Content-Length
        for _ in range(3):
            yield b"\0" * 600_000

    response = send(client, parts())
    assert response.status_code == 413
    assert folders(tmp_path) == []


def test_too_long_video_is_refused(client, tmp_path):
    long = make_video(tmp_path / "long.mp4", seconds=602, fps=1, size=(64, 48))
    response = send(client, long)
    assert (response.status_code, response.json()["detail"]) == (
        422,
        "The video is longer than 10 minutes",
    )
    assert folders(tmp_path) == []


def test_file_name_is_never_used_as_a_path(client, tmp_path):
    content = make_video(tmp_path / "a.mp4")
    for name, shown in (("../../evil.mp4", "evil.mp4"), ("C:\\x\\con.mp4", "con.mp4")):
        upload = send(client, content, name).json()
        assert upload["file_name"] == shown
    assert sorted(path.name for path in tmp_path.rglob("*.mp4")) == ["a.mp4"] + ["video.mp4"] * 2


def test_same_video_twice_gives_two_separate_uploads(client, tmp_path):
    content = make_video(tmp_path / "a.mp4")
    one, two = send(client, content).json(), send(client, content).json()
    assert one["id"] != two["id"] and one["camera_name"] != two["camera_name"]


def test_full_disk(client, tmp_path, monkeypatch, room):
    monkeypatch.setattr(uploads.shutil, "disk_usage", lambda path: type("U", (), {"free": 1000}))
    response = send(client, (tmp_path / "room.mp4").read_bytes())
    assert response.status_code == 507 and "disk space" in response.json()["detail"]
    assert client.post(f"/api/uploads/{room['id']}/start").status_code == 507
    assert client.get(f"/api/uploads/{room['id']}").json()["state"] == "uploaded"


def test_preview_picture(client, room):
    for seconds in (0, 1, 500):  # past the end shows one of the last pictures
        response = client.get(f"/api/uploads/{room['id']}/frame", params={"seconds": seconds})
        assert response.headers["content-type"] == "image/jpeg"
        picture = cv2.imdecode(np.frombuffer(response.content, np.uint8), cv2.IMREAD_COLOR)
        assert picture.shape == (240, 320, 3)


def test_upload_from_before_zone_checks_still_opens(client, room, tmp_path):
    path = tmp_path / "uploads" / room["id"] / "job.json"
    saved = json.loads(path.read_text())
    del saved["zone_checks"]
    path.write_text(json.dumps(saved))
    assert client.get(f"/api/uploads/{room['id']}").json() == room | {"zone_checks": None}


def test_zone_on_a_wall_is_reported(client, room, tmp_path):
    uploads.save_zone_checks(room["id"], [ZoneCheck("Zone 1", entered=0, passed_in_front=5)])
    (check,) = client.get(f"/api/uploads/{room['id']}").json()["zone_checks"]
    assert check == {
        "zone": "Zone 1",
        "entered": 0,
        "passed_in_front": 5,
        "looks_misplaced": True,
    }


def test_unknown_upload(client):
    other = uuid.uuid4()
    assert client.get(f"/api/uploads/{other}").status_code == 404
    assert client.get(f"/api/uploads/{other}/frame").status_code == 404
    assert client.put(f"/api/uploads/{other}/zones", json={"zones": []}).status_code == 404
    assert client.post(f"/api/uploads/{other}/start").status_code == 404
    assert client.get("/api/uploads/not-an-id").status_code == 422


# --- Zones ---


def save(client, upload, *zones):
    return client.put(f"/api/uploads/{upload['id']}/zones", json={"zones": list(zones)})


def test_zones_are_saved_and_can_be_replaced(client, room):
    first = {"name": "Door", "polygon": SQUARE}
    assert save(client, room, first, {"name": " Bay ", "polygon": AISLE}).status_code == 200
    assert [z["name"] for z in client.get(f"/api/uploads/{room['id']}").json()["zones"]] == [
        "Door",
        "Bay",
    ]
    assert save(client, room, first).json()["zones"] == [first]
    assert save(client, room).json()["zones"] == []


@pytest.mark.parametrize(
    ("polygon", "message"),
    [
        (SQUARE[:2], "at least 3 corners"),
        ([[0, 0], [1.2, 0], [1, 1]], "from 0 to 1"),
        ([[0, 0], [0.5, 0.5], [1, 1]], "no area"),
        ([[0.1, 0.1], [0.9, 0.9], [0.9, 0.1], [0.1, 0.8]], "cross"),
        ([[0.5, 0.5 + 0.004 * i] for i in range(30)] + [[0.9, i / 40] for i in range(30)], "corners"),
    ],
)
def test_bad_zone_shapes_are_explained(client, room, polygon, message):
    response = save(client, room, {"name": "Bay", "polygon": polygon})
    assert response.status_code == 422
    assert message in response.json()["detail"]
    assert client.get(f"/api/uploads/{room['id']}").json()["zones"] == []


def test_bad_zone_names_are_explained(client, room):
    zone = {"name": "Bay", "polygon": SQUARE}
    response = save(client, room, zone, zone)
    assert (response.status_code, response.json()["detail"]) == (422, "Two zones have the same name")
    assert save(client, room, zone | {"name": "  "}).status_code == 422
    assert save(client, room, *(zone | {"name": str(i)} for i in range(21))).status_code == 422


def test_concave_zone_is_allowed(client, room):
    shape = [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.5, 0.4], [0.1, 0.9]]
    assert save(client, room, {"name": "Bay", "polygon": shape}).status_code == 200


# --- Starting, and what can go wrong ---


def test_only_one_video_at_a_time(client, room, tmp_path, started):
    other = send(client, (tmp_path / "room.mp4").read_bytes()).json()
    first = client.post(f"/api/uploads/{room['id']}/start")
    assert (first.status_code, first.json()["state"]) == (202, "starting")
    for upload in (room, other):
        response = client.post(f"/api/uploads/{upload['id']}/start")
        assert response.status_code == 409
        assert "being processed" in response.json()["detail"]
    assert started == [room["id"]]
    # The zones that the results refer to can no longer change.
    assert save(client, room, {"name": "Bay", "polygon": SQUARE}).status_code == 409
    assert save(client, other, {"name": "Bay", "polygon": SQUARE}).status_code == 200


def test_run_started_in_powershell_also_blocks(client, room, started):
    with pipeline_lock() as free:
        assert free and pipeline_is_running()
        assert client.post(f"/api/uploads/{room['id']}/start").status_code == 409
    assert not pipeline_is_running()
    assert started == []


def test_little_memory_or_no_model(client, room, tmp_path, monkeypatch, started):
    for change, message in (
        ({"min_free_memory_mb": 10**9}, "free memory"),
        ({"models_dir": tmp_path, "min_free_memory_mb": 0}, "model is missing"),
    ):
        monkeypatch.setattr(uploads, "settings", settings.__class__(data_dir=tmp_path, **change))
        response = client.post(f"/api/uploads/{room['id']}/start")
        assert response.status_code == 503 and message in response.json()["detail"]
    assert started == []


def test_crash_is_noticed_and_can_be_retried(client, room, database, started):
    first = client.post(f"/api/uploads/{room['id']}/start").json()
    # It crashed after saving that someone came into view.
    with database.begin() as session:
        from app.database.repository import get_or_create_camera, record_entry
        from datetime import datetime, timezone

        camera_id = get_or_create_camera(session, room["camera_name"], "x")
        record_entry(session, camera_id, datetime.now(timezone.utc))
    assert client.get(f"/api/uploads/{room['id']}").json()["state"] == "starting"
    stop(room["id"])
    after = client.get(f"/api/uploads/{room['id']}").json()
    assert after["state"] == "failed" and "unexpectedly" in after["error"]
    with database() as session:
        still_open = select(func.count()).select_from(EntryExitRecord).where(
            EntryExitRecord.camera_id == camera_id, EntryExitRecord.exited_at.is_(None)
        )
        assert session.scalar(still_open) == 0

    again = client.post(f"/api/uploads/{room['id']}/start").json()
    assert (again["state"], again["error"]) == ("starting", None)
    assert again["run_id"] != first["run_id"]


def test_real_program_that_stops_at_once(client, room, monkeypatch):
    monkeypatch.setattr(uploads, "command", lambda _: [sys.executable, "-c", "raise SystemExit(3)"])
    client.post(f"/api/uploads/{room['id']}/start")
    deadline = time.monotonic() + 10
    while (state := client.get(f"/api/uploads/{room['id']}").json()["state"]) == "starting":
        assert time.monotonic() < deadline
        time.sleep(0.1)
    assert state == "failed"


# --- The whole path ---


@pytest.fixture
def run_now(client, detector, monkeypatch):
    """Start an upload and process it with the real pipeline inside this test."""

    def run(upload_id):
        assert client.post(f"/api/uploads/{upload_id}/start").status_code == 202
        monkeypatch.setattr("sys.argv", ["pipeline", "--upload", upload_id])
        monkeypatch.setattr(pipeline, "setup_logging", lambda: None)
        monkeypatch.setattr(pipeline, "PersonDetector", lambda *_: detector)
        code = pipeline.main()
        return code, client.get(f"/api/uploads/{upload_id}").json()

    return run


@needs_warehouse
def test_warehouse_video_from_upload_to_results(client, run_now, database):
    results = []
    # The same video and the same zone name twice, with different shapes.
    for polygon in (AISLE, SQUARE):
        upload = send(client, WAREHOUSE.read_bytes(), "warehouse.mp4").json()
        assert (upload["width"], upload["height"]) == (3840, 2160)
        save(client, upload, {"name": "Aisle", "polygon": polygon})
        code, upload = run_now(upload["id"])
        assert (code, upload["state"], upload["progress"], upload["error"]) == (0, "finished", 100, None)
        results.append(upload)
    # Nobody comes near the second zone, so there is nothing to warn about.
    assert [upload["zone_checks"] for upload in results] == [
        [{"zone": "Aisle", "entered": 1, "passed_in_front": 0, "looks_misplaced": False}],
        [{"zone": "Aisle", "entered": 0, "passed_in_front": 0, "looks_misplaced": False}],
    ]

    for upload, alerts in zip(results, (1, 0)):
        query = {"run_id": upload["run_id"]}
        stats = client.get("/api/stats", params=query).json()
        assert 3 <= stats["persons"] <= 5
        assert stats["alerts"] == stats["zone_visits"] == alerts
        run = next(r for r in client.get("/api/runs").json()["items"] if r["run_id"] == query["run_id"])
        assert run["cameras"] == [upload["camera_name"]]
        video = next(v for v in client.get("/api/videos", params=query).json() if v["url"])
        assert client.get(video["url"]).headers["content-type"] == "video/mp4"

    query = {"run_id": results[0]["run_id"]}
    (alert,) = client.get("/api/alerts", params=query).json()["items"]
    assert (alert["zone_name"], alert["camera_name"]) == ("Aisle", results[0]["camera_name"])
    assert client.get(alert["snapshot"]["url"]).headers["content-type"] == "image/jpeg"

    # The second upload did not change the zone of the first one.
    zones = {z["camera_name"]: z for z in client.get("/api/zones").json()["items"]}
    assert zones[results[0]["camera_name"]]["polygon"] == AISLE
    assert zones[results[1]["camera_name"]]["polygon"] == SQUARE
    assert zones[results[0]["camera_name"]]["status"] == "in_sync"

    with database() as session:
        before = session.scalar(select(func.count()).select_from(Person))
    assert client.post(f"/api/uploads/{results[0]['id']}/start").status_code == 409
    with database() as session:
        assert session.scalar(select(func.count()).select_from(Person)) == before


@needs_warehouse
def test_without_zones_there_are_no_visits_or_alerts(client, run_now):
    upload = send(client, WAREHOUSE.read_bytes(), "warehouse.mp4").json()
    _, upload = run_now(upload["id"])
    stats = client.get("/api/stats", params={"run_id": upload["run_id"]}).json()
    assert stats["persons"] >= 3
    assert (stats["zone_visits"], stats["alerts"]) == (0, 0)


def test_video_without_people(client, room, run_now):
    code, upload = run_now(room["id"])
    assert (code, upload["state"]) == (0, "finished")
    assert client.get("/api/stats", params={"run_id": upload["run_id"]}).json()["persons"] == 0


@needs_warehouse
def test_error_during_processing(client, run_now, database, monkeypatch, detector):
    upload = send(client, WAREHOUSE.read_bytes(), "warehouse.mp4").json()
    save(client, upload, {"name": "Aisle", "polygon": AISLE})
    calls = []

    def detect(image):
        calls.append(1)
        if len(calls) > 25:
            raise RuntimeError("secret details")
        return type(detector).detect(detector, image)

    monkeypatch.setattr(detector, "detect", detect)
    code, upload = run_now(upload["id"])
    assert (code, upload["state"]) == (1, "failed")
    assert "unexpected error" in upload["error"] and "secret" not in upload["error"]
    with database() as session:
        camera = session.scalar(select(Camera.id).where(Camera.name == upload["camera_name"]))
        entries = session.scalars(
            select(EntryExitRecord).where(EntryExitRecord.camera_id == camera)
        ).all()
        visits = session.scalars(select(ZoneVisit).join(Zone).where(Zone.camera_id == camera)).all()
        assert entries and visits
        assert all(record.exited_at for record in [*entries, *visits])


# --- Deleting ---


def files_in(folder):
    return {path.relative_to(folder) for path in folder.rglob("*") if path.is_file()}


def rows(database):
    with database() as session:
        return {
            table.name: session.scalar(select(func.count()).select_from(table))
            for table in Base.metadata.sorted_tables
        }


@needs_warehouse
def test_delete_removes_only_the_selected_upload(client, run_now, database, tmp_path):
    def processed():
        upload = send(client, WAREHOUSE.read_bytes(), "warehouse.mp4").json()
        save(client, upload, {"name": "Aisle", "polygon": AISLE})
        assert run_now(upload["id"])[0] == 0
        return client.get(f"/api/uploads/{upload['id']}").json()

    original = WAREHOUSE.stat()
    kept = processed()
    kept_rows, kept_files = rows(database), files_in(tmp_path)
    kept_stats = client.get("/api/stats", params={"run_id": kept["run_id"]}).json()
    assert kept_stats["alerts"] == 1
    deleted = processed()
    assert rows(database) != kept_rows
    # The program that stands in for the pipeline still has the log open.
    assert client.delete(f"/api/uploads/{deleted['id']}").status_code == 409
    assert client.get(f"/api/uploads/{deleted['id']}").json() == deleted
    stop(deleted["id"])

    response = client.delete(f"/api/uploads/{deleted['id']}")
    assert (response.status_code, response.json()) == (200, {"id": deleted["id"]})

    # Records and files are exactly what they were before the second upload.
    assert rows(database) == kept_rows
    assert files_in(tmp_path) == kept_files
    assert not list(tmp_path.rglob("*.deleted"))
    assert client.get("/api/uploads").json()["items"] == [kept]
    assert client.get("/api/stats", params={"run_id": kept["run_id"]}).json() == kept_stats
    assert client.delete(f"/api/uploads/{deleted['id']}").status_code == 404
    now = WAREHOUSE.stat()
    assert (now.st_size, now.st_mtime_ns) == (original.st_size, original.st_mtime_ns)


def test_delete_an_upload_that_was_not_processed(client, room, tmp_path):
    assert client.delete(f"/api/uploads/{room['id']}").status_code == 200
    assert folders(tmp_path) == []


def test_delete_is_refused_while_processing(client, room, tmp_path, started):
    other = send(client, (tmp_path / "room.mp4").read_bytes()).json()
    client.post(f"/api/uploads/{room['id']}/start")
    for upload in (room, other):
        response = client.delete(f"/api/uploads/{upload['id']}")
        assert response.status_code == 409 and "processing" in response.json()["detail"]
    assert len(folders(tmp_path)) == 2
    stop(room["id"])
    assert client.delete(f"/api/uploads/{room['id']}").status_code == 200
    assert [folder.name for folder in folders(tmp_path)] == [other["id"]]


def test_failed_delete_puts_everything_back(client, room, tmp_path):
    before = files_in(tmp_path)

    def broken(camera):
        raise RuntimeError("database failed")

    with pytest.raises(RuntimeError):
        uploads.delete(room["id"], broken)
    assert files_in(tmp_path) == before
    assert client.get(f"/api/uploads/{room['id']}").json() == room


def test_configured_cameras_can_never_be_deleted(database):
    with database() as session, pytest.raises(ValueError, match="not an uploaded video"):
        delete_upload_records(session, "cam1")


def test_pipeline_refuses_an_upload_that_was_not_started(client, room, monkeypatch):
    monkeypatch.setattr(pipeline, "setup_logging", lambda: None)
    for upload_id in (room["id"], str(uuid.uuid4())):
        monkeypatch.setattr("sys.argv", ["pipeline", "--upload", upload_id])
        assert pipeline.main() == 1


def test_configured_cameras_cannot_look_like_uploads(tmp_path):
    path = tmp_path / "cameras.json"
    path.write_text(json.dumps([{"name": "upload-1", "source": "a.mp4"}]))
    with pytest.raises(ValueError, match="used for uploads"):
        load_cameras(path)
