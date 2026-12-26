"""Checks the API with records made by the real pipeline from the real videos.

The records are in a temporary schema that is undone afterwards. The last tests
only read the real database.
"""

import subprocess
import sys
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from app.api import routes
from app.config import BASE_DIR, settings
from app.database.connection import SessionLocal
from app.database.models import RestrictedAreaAlert, TrackingEvent, ZoneVisit
from app.database.repository import list_alerts
from app.main import app
from tests.conftest import needs_real_inputs, sample_cameras, temporary_sessions

pytestmark = needs_real_inputs


@pytest.fixture(scope="module")
def recorded(detector, tmp_path_factory):
    """Run the real pipeline once on the first 8 seconds of both videos."""
    from app.pipeline import Run, run_pipeline

    cameras, zones = sample_cameras("cam1", "cam2")
    with temporary_sessions() as sessions:
        run = Run(data_dir=tmp_path_factory.mktemp("data"), save_video=True)
        run_pipeline(cameras, detector, sessions, run, max_seconds=8, zones=zones)
        yield sessions, run


@pytest.fixture
def client(recorded):
    sessions, _ = recorded

    def session():
        with sessions() as current:
            yield current

    app.dependency_overrides[routes.get_session] = session
    yield TestClient(app)
    app.dependency_overrides.clear()


def get(client, path, **params):
    response = client.get(f"/api{path}", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def camera_ids(client):
    return {camera["name"]: camera["id"] for camera in get(client, "/cameras")["items"]}


def test_cameras(client):
    page = get(client, "/cameras")
    assert [(c["name"], c["source"]) for c in page["items"]] == [
        ("cam1", "data/cam1.mp4"),
        ("cam2", "data/cam2.mp4"),
    ]
    assert page["total"] == 2


def test_persons_have_their_track_and_no_appearance_data(client, recorded):
    run = recorded[1]
    page = get(client, "/persons", limit=200)
    assert page["total"] == sum(counts["started"] for counts in run.counts.values())
    for person in page["items"]:
        assert set(person) == {"id", "first_seen_at", "last_seen_at", "in_view", "tracks"}
        assert person["in_view"] is False
        (track,) = person["tracks"]
        assert track["run_id"] == str(run.id)
    cam1 = get(client, "/persons", camera_id=camera_ids(client)["cam1"])
    assert cam1["total"] == run.counts["cam1"]["started"] == 5
    assert {p["tracks"][0]["camera_name"] for p in cam1["items"]} == {"cam1"}


def test_pages_cover_everything_once(client):
    whole = get(client, "/events", limit=200)
    ids = []
    for offset in range(0, whole["total"], 40):
        page = get(client, "/events", limit=40, offset=offset)
        assert (page["total"], page["limit"], page["offset"]) == (whole["total"], 40, offset)
        ids += [event["id"] for event in page["items"]]
    assert len(ids) == len(set(ids)) == whole["total"]
    assert ids[:200] == [event["id"] for event in whole["items"]]
    assert get(client, "/events", offset=whole["total"])["items"] == []


def test_event_filters(client, recorded):
    run = recorded[1]
    cam2 = camera_ids(client)["cam2"]
    started = get(client, "/events", camera_id=cam2, event_type="started", limit=200)
    assert started["total"] == run.counts["cam2"]["started"]
    assert {(e["camera_name"], e["event_type"]) for e in started["items"]} == {("cam2", "started")}
    assert all(e["box"]["x2"] > e["box"]["x1"] for e in started["items"])

    one = started["items"][0]
    own = get(client, "/events", person_id=one["person_id"])["items"]
    assert {event["track_id"] for event in own} == {one["track_id"]}
    assert get(client, "/events", run_id="00000000-0000-0000-0000-000000000000")["total"] == 0


def test_event_time_filter_includes_both_ends(client, recorded):
    sessions, run = recorded
    start, end = run.started_at + timedelta(seconds=2), run.started_at + timedelta(seconds=4)
    page = get(client, "/events", start_time=start.isoformat(), end_time=end.isoformat(), limit=200)
    with sessions() as session:
        expected = session.scalar(
            select(func.count())
            .select_from(TrackingEvent)
            .where(TrackingEvent.occurred_at.between(start, end))
        )
    assert page["total"] == expected > 0
    times = [datetime.fromisoformat(event["occurred_at"]) for event in page["items"]]
    assert all(start <= time <= end for time in times)
    assert times == sorted(times, reverse=True)

    # The same local time without a time zone gives the same answer.
    local = [time.astimezone().replace(tzinfo=None).isoformat() for time in (start, end)]
    assert get(client, "/events", start_time=local[0], end_time=local[1])["total"] == expected

    exact = page["items"][0]["occurred_at"]
    assert get(client, "/events", start_time=exact, end_time=exact)["total"] >= 1


def test_timeline_of_a_person_who_entered_a_restricted_zone_twice(client, recorded):
    with recorded[0]() as session:
        person_id = session.scalar(
            select(ZoneVisit.person_id)
            .join(RestrictedAreaAlert)
            .group_by(ZoneVisit.person_id)
            .having(func.count() == 2)
        )
    result = get(client, f"/persons/{person_id}/timeline")
    assert result["person"]["id"] == person_id
    (record,) = result["entry_exit_records"]
    assert record["duration_seconds"] > 0
    visits = [v for v in result["zone_visits"] if v["zone_name"] == "doorway_floor"]
    assert len({visit["alert_id"] for visit in visits} - {None}) == 2

    types = [item["type"] for item in result["timeline"]]
    assert types[0] == "camera_entry" and types[-1] == "camera_exit"
    doorway = [i["type"] for i in result["timeline"] if i["zone_name"] == "doorway_floor"]
    assert doorway == ["zone_entry", "alert", "zone_exit"] * 2
    times = [datetime.fromisoformat(item["time"]) for item in result["timeline"]]
    assert times == sorted(times)


def test_alerts_match_the_database(client, recorded):
    sessions, run = recorded
    page = get(client, "/alerts", limit=200)
    with sessions() as session:
        expected = list_alerts(session, run.id)
    assert page["total"] == len(expected) > 0
    for item, alert in zip(page["items"], expected, strict=True):
        assert (item["id"], item["camera_name"], item["zone_name"], item["track_id"]) == (
            alert.alert_id,
            alert.camera_name,
            alert.zone_name,
            alert.track_id,
        )
        assert item["person_id"] == alert.person_id
        assert item["snapshot"]["path"] == alert.snapshot_path
    cam1 = get(client, "/alerts", camera_id=camera_ids(client)["cam1"])
    assert cam1["total"] == run.counts["cam1"]["alerts"] == 2
    later = (run.started_at + timedelta(days=1)).isoformat()
    assert get(client, "/alerts", start_time=later)["total"] == 0


def test_zones_show_how_the_file_and_database_compare(client, monkeypatch, tmp_path):
    page = get(client, "/zones")
    # The recorded run used cam1 and cam2, so the warehouse zones are only in the file.
    used = [zone for zone in page["items"] if zone["camera_name"] != "warehouse"]
    assert len(used) == 4 and page["total"] == 6
    assert {zone["status"] for zone in used} == {"in_sync"}

    square = "[[0, 0], [1, 0], [1, 1]]"
    (tmp_path / "cameras.json").write_text((settings.config_dir / "cameras.json").read_text())
    (tmp_path / "zones.json").write_text(
        f'{{"cam1": [{{"name": "left_floor", "polygon": {square}}},'
        f' {{"name": "new", "polygon": {square}, "restricted": true}}]}}'
    )
    changed = settings.__class__(config_dir=tmp_path)
    monkeypatch.setattr(routes, "settings", changed)
    zones = {(z["camera_name"], z["name"]): z for z in get(client, "/zones")["items"]}
    assert zones["cam1", "left_floor"]["status"] == "config_changed"
    assert zones["cam1", "right_floor"]["status"] == "database_only"
    assert zones["cam1", "new"]["status"] == "config_only"
    assert zones["cam1", "new"]["id"] is None
    assert get(client, "/zones", limit=2, offset=4)["items"] == [zones["cam2", "left_floor"]]

    (tmp_path / "zones.json").write_text("not json")
    response = client.get("/api/zones")
    assert response.status_code == 500
    assert str(tmp_path) not in response.text


def test_stats_match_the_pipeline(client, recorded):
    counts = recorded[1].counts.values()
    stats = get(client, "/stats")
    assert stats["cameras"] == 2
    assert stats["tracks"] == stats["persons"] == sum(c["started"] for c in counts)
    assert stats["events"] == sum(c["started"] + c["updated"] + c["ended"] for c in counts)
    assert stats["zone_visits"] == sum(c["zone entries"] for c in counts)
    assert stats["alerts"] == stats["unacknowledged_alerts"] == sum(c["alerts"] for c in counts)


def test_runs_and_run_filter(client, recorded):
    run = recorded[1]
    page = get(client, "/runs")
    (item,) = page["items"]
    assert item["run_id"] == str(run.id)
    assert datetime.fromisoformat(item["started_at"]) == run.started_at
    assert item["tracks"] == sum(counts["started"] for counts in run.counts.values())
    assert item["cameras"] == ["cam1", "cam2"]

    other = "00000000-0000-0000-0000-000000000000"
    for path in ("/persons", "/alerts", "/zone-visits", "/events"):
        everything = get(client, path)["total"]
        assert get(client, path, run_id=str(run.id))["total"] == everything > 0
        assert get(client, path, run_id=other)["total"] == 0
    assert get(client, "/stats", run_id=str(run.id)) == get(client, "/stats")
    empty = get(client, "/stats", run_id=other)
    assert empty.pop("cameras") == 2 and set(empty.values()) == {0}


def test_zone_visits(client, recorded):
    page = get(client, "/zone-visits", limit=200)
    assert page["total"] == sum(counts["zone entries"] for counts in recorded[1].counts.values())
    assert all(visit["duration_seconds"] >= 0 for visit in page["items"])
    zone = page["items"][0]["zone_id"]
    own = get(client, "/zone-visits", zone_id=zone, limit=200)["items"]
    assert own == [visit for visit in page["items"] if visit["zone_id"] == zone]
    with_alert = [visit for visit in page["items"] if visit["alert_id"]]
    assert len(with_alert) == get(client, "/alerts")["total"]


def test_snapshot_pictures(client, recorded, monkeypatch):
    run = recorded[1]
    monkeypatch.setattr(routes, "settings", settings.__class__(data_dir=run.data_dir))
    snapshot = get(client, "/alerts")["items"][0]["snapshot"]
    response = client.get(snapshot["url"])
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/jpeg"
    assert response.content == (run.data_dir / snapshot["path"]).read_bytes()
    assert client.get("/api/snapshots/2147483647/image").status_code == 404


def test_snapshot_outside_the_snapshots_folder_is_not_served(client, recorded, monkeypatch):
    folder = recorded[1].data_dir / "elsewhere"  # the pictures are no longer below this folder
    monkeypatch.setattr(routes, "settings", settings.__class__(data_dir=folder))
    snapshot = get(client, "/alerts")["items"][0]["snapshot"]
    assert client.get(snapshot["url"]).status_code == 404


def test_marked_videos_can_be_played_in_a_browser(client, recorded, monkeypatch):
    run = recorded[1]
    monkeypatch.setattr(routes, "settings", settings.__class__(data_dir=run.data_dir))
    videos = get(client, "/videos", run_id=str(run.id))
    assert [video["camera_name"] for video in videos] == ["cam1", "cam2"]
    for video in videos:
        response = client.get(video["url"], headers={"Range": "bytes=0-99"})
        assert response.status_code == 206  # needed for jumping to a position
        assert response.headers["content-type"] == "video/mp4"
        assert response.content[4:8] == b"ftyp"
    unknown = get(client, "/videos", run_id="00000000-0000-0000-0000-000000000000")
    assert {video["url"] for video in unknown} == {None}
    assert client.get(f"/api/videos/{run.id}/cam9").status_code == 404
    assert client.get(f"/api/videos/{run.id}/..%5Ccam1").status_code in (404, 422)


@pytest.mark.parametrize(
    "path",
    [
        "/events?limit=0",
        "/events?limit=201",
        "/events?offset=-1",
        "/events?camera_id=abc",
        "/events?camera_id=99999999999",
        "/events?event_type=flying",
        "/events?run_id=1",
        "/events?start_time=yesterday",
        "/events?start_time=0001-01-01T00:00:00",
        "/events?start_time=2026-01-02T00:00:00&end_time=2026-01-01T00:00:00",
        "/alerts?start_time=2026-01-02T00:00:00Z&end_time=2026-01-01T00:00:00",
        "/persons/0/timeline",
        "/matches/summary",
        "/matches?person_id=0",
        "/persons/99999999999/timeline",
    ],
)
def test_bad_requests_are_explained(client, path):
    response = client.get(f"/api{path}")
    assert response.status_code == 422
    assert response.json()["detail"]


def test_unknown_person_is_not_found(client):
    response = client.get("/api/persons/2147483647/timeline")
    assert response.status_code == 404
    assert response.json() == {"detail": "Person 2147483647 not found"}


def test_the_api_cannot_change_anything(client):
    for path in ("/persons", "/events", "/alerts", "/zones", "/cameras", "/matches"):
        assert client.post(f"/api{path}").status_code == 405
        assert client.delete(f"/api{path}").status_code == 405


def test_unreachable_database_gives_503_without_details(monkeypatch):
    # Nothing listens on port 1, so this fails in the same way as a stopped server.
    broken = create_engine(
        "postgresql+psycopg://someone@127.0.0.1:1/none", connect_args={"connect_timeout": 2}
    )
    monkeypatch.setattr("app.database.connection.engine", broken)
    monkeypatch.setattr(routes, "SessionLocal", sessionmaker(broken))
    client = TestClient(app)
    response = client.get("/api/stats")
    assert (response.status_code, response.json()) == (
        503,
        {"detail": "The database is unavailable"},
    )
    response = client.get("/api/health")
    assert response.status_code == 503
    assert response.json()["status"] == "unavailable"
    assert "127.0.0.1" not in response.text and "someone" not in response.text


def test_health_and_stats_of_the_real_database():
    client = TestClient(app)
    health = get(client, "/health")
    assert health["status"] == "ok"
    assert settings.db_name in health["database"]
    with SessionLocal() as session:
        events = session.scalar(select(func.count()).select_from(TrackingEvent))
    assert get(client, "/stats")["events"] == events
    assert get(client, "/events", limit=1)["total"] == events


def test_server_does_not_load_the_ai_libraries():
    heavy = "{'torch', 'ultralytics', 'openvino'}"
    code = f"import sys, app.main; sys.exit(bool({heavy} & set(sys.modules)))"
    assert subprocess.run([sys.executable, "-B", "-c", code], cwd=BASE_DIR).returncode == 0
