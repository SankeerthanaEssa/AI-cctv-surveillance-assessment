"""Runs the real pipeline on the start of the real videos.

Uses the real YOLO model, ByteTrack and PostgreSQL. Everything is written to a
temporary schema and folder, then undone, so no records are left behind.
"""

from collections import Counter

import pytest
from sqlalchemy import func, select

from app.analytics.zones import Zone as ConfiguredZone
from app.cameras import CameraConfig
from app.database.models import (
    Camera,
    EntryExitRecord,
    Person,
    RestrictedAreaAlert,
    Snapshot,
    TrackingEvent,
    Zone,
    ZoneVisit,
)
from app.database.models import TrackingEventType as T
from app.database.repository import list_alerts
from app.pipeline import Run, run_pipeline
from tests.conftest import VIDEOS, needs_real_inputs, sample_cameras

DOORWAY = ((0.35, 0.65), (0.65, 0.65), (0.7, 0.9), (0.3, 0.9))

pytestmark = needs_real_inputs


def test_real_videos_produce_real_events_and_snapshots(sessions, detector, tmp_path):
    originals = [(v.stat().st_size, v.stat().st_mtime_ns) for v in VIDEOS]
    cameras, _ = sample_cameras("cam1", "cam2")
    run = run_pipeline(
        cameras, detector, sessions, Run(data_dir=tmp_path, save_video=True), max_seconds=3
    )

    assert run.failed == []
    sizes = {"cam1": (768, 432), "cam2": (4096, 2160)}
    with sessions() as session:
        for camera in session.scalars(select(Camera)).all():
            events = session.scalars(
                select(TrackingEvent).where(TrackingEvent.camera_id == camera.id)
            ).all()
            started = {e.track_id for e in events if e.event_type is T.STARTED}
            ended = {e.track_id for e in events if e.event_type is T.ENDED}
            assert started and started == ended
            width, height = sizes[camera.name]
            for event in events:
                assert event.run_id == run.id
                assert 0 <= (event.occurred_at - run.started_at).total_seconds() < 3
                assert 0 <= event.x1 < event.x2 <= width
                assert 0 <= event.y1 < event.y2 <= height
            # cam2 is analysed at 1280 wide, so this proves that boxes are scaled back.
            assert max(event.x2 for event in events) > width / 2

            snapshots = session.scalars(
                select(Snapshot).where(Snapshot.camera_id == camera.id)
            ).all()
            assert len(snapshots) == len(started)
            assert all((tmp_path / s.file_path).stat().st_size > 0 for s in snapshots)
            assert (tmp_path / "output" / str(run.id) / f"{camera.name}.mp4").stat().st_size > 0

    # Five people are visible at the start of cam1.
    assert run.counts["cam1"]["started"] == 5
    assert [(v.stat().st_size, v.stat().st_mtime_ns) for v in VIDEOS] == originals


def run_with_zones(sessions, detector, folder, **options):
    cameras, zones = sample_cameras("cam1", "cam2")
    return run_pipeline(
        cameras, detector, sessions, Run(data_dir=folder), zones=zones, **options
    )


def test_entries_exits_and_zone_visits_are_recorded_once(sessions, detector, tmp_path):
    run = run_with_zones(sessions, detector, tmp_path, max_seconds=6)
    with sessions() as session:
        times = {}  # person -> times of their tracking events
        for event in session.scalars(select(TrackingEvent)):
            assert event.person_id is not None
            times.setdefault(event.person_id, []).append(event.occurred_at)

        # One person and one entry/exit record per track, with the times of that track.
        records = session.scalars(select(EntryExitRecord)).all()
        tracks = sum(counts["started"] for counts in run.counts.values())
        assert len(records) == len(times) == tracks
        assert session.scalar(select(func.count()).select_from(Person)) == tracks
        for record in records:
            assert record.entered_at == min(times[record.person_id])
            assert record.exited_at == max(times[record.person_id])
            assert record.duration_seconds == pytest.approx(
                (record.exited_at - record.entered_at).total_seconds()
            )

        visits = session.scalars(
            select(ZoneVisit).order_by(ZoneVisit.person_id, ZoneVisit.zone_id, ZoneVisit.entered_at)
        ).all()
        entered = sum(counts["zone entries"] for counts in run.counts.values())
        assert len(visits) == entered > 0
        zone_camera = dict(session.execute(select(Zone.id, Zone.camera_id)).all())
        by_person = {record.person_id: record for record in records}
        for visit in visits:
            record = by_person[visit.person_id]
            assert record.camera_id == zone_camera[visit.zone_id]
            assert record.entered_at <= visit.entered_at <= visit.exited_at <= record.exited_at
            assert visit.duration_seconds == pytest.approx(
                (visit.exited_at - visit.entered_at).total_seconds()
            )
        for first, second in zip(visits, visits[1:]):
            if (first.person_id, first.zone_id) == (second.person_id, second.zone_id):
                assert first.exited_at <= second.entered_at  # visits never overlap


def test_restricted_zone_raises_one_alert_per_visit(sessions, detector, tmp_path):
    """In the first 8 seconds of cam2, one real person enters the doorway zone twice."""
    zones = {"cam2": [ConfiguredZone("doorway", DOORWAY, restricted=True), ConfiguredZone("free", DOORWAY)]}
    run = run_pipeline(
        [CameraConfig("cam2", "data/cam2.mp4")],
        detector,
        sessions,
        Run(data_dir=tmp_path),
        max_seconds=8,
        zones=zones,
    )
    with sessions() as session:
        alerts = list_alerts(session, run.id)
        visits = session.scalars(
            select(ZoneVisit).join(Zone).where(Zone.name == "doorway")
        ).all()
        # Exactly one alert for each visit, however long it lasted, at the entry time.
        assert len(alerts) == run.counts["cam2"]["alerts"] == len(visits) > 0
        assert {(a.person_id, a.triggered_at) for a in alerts} == {
            (v.person_id, v.entered_at) for v in visits
        }
        # The person who left and came back has a second alert.
        per_person = Counter(alert.person_id for alert in alerts)
        assert max(per_person.values()) == 2

        for alert in alerts:
            assert (alert.camera_name, alert.zone_name) == ("cam2", "doorway")
            assert alert.acknowledged_at is None
            # The person and track number belong to the same real track.
            tracks = session.scalars(
                select(TrackingEvent.track_id).where(TrackingEvent.person_id == alert.person_id)
            ).all()
            assert set(tracks) == {alert.track_id}
            assert (tmp_path / alert.snapshot_path).stat().st_size > 0
        assert len({alert.snapshot_path for alert in alerts}) == len(alerts)


def test_no_alerts_without_restricted_zones(sessions, detector, tmp_path):
    run = run_pipeline(
        [CameraConfig("cam2", "data/cam2.mp4")],
        detector,
        sessions,
        Run(data_dir=tmp_path),
        max_seconds=1,
        zones={"cam2": [ConfiguredZone("free", DOORWAY)]},
    )
    assert run.counts["cam2"]["zone entries"] > 0
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(RestrictedAreaAlert)) == 0


def test_alert_is_kept_when_its_snapshot_cannot_be_saved(sessions, detector, tmp_path):
    (tmp_path / "snapshots").write_text("a file where the folder should be")
    run = run_pipeline(
        [CameraConfig("cam2", "data/cam2.mp4")],
        detector,
        sessions,
        Run(data_dir=tmp_path),
        max_seconds=1,
        zones={"cam2": [ConfiguredZone("doorway", DOORWAY, restricted=True)]},
    )
    with sessions() as session:
        alerts = list_alerts(session, run.id)
        assert alerts and all(alert.snapshot_path is None for alert in alerts)


def test_next_run_closes_records_left_open_by_a_crash(sessions, detector, tmp_path):
    class CrashingDetector:
        """The real detector, stopped by an error part of the way through."""

        calls = 0

        def detect(self, image):
            self.calls += 1
            if self.calls > 20:
                raise RuntimeError("crash")
            return detector.detect(image)

    with pytest.raises(RuntimeError, match="crash"):
        run_with_zones(sessions, CrashingDetector(), tmp_path)
    open_records = select(func.count()).select_from(EntryExitRecord).where(
        EntryExitRecord.exited_at.is_(None)
    )
    open_visits = select(func.count()).select_from(ZoneVisit).where(ZoneVisit.exited_at.is_(None))
    with sessions() as session:
        assert session.scalar(open_records) > 0
        assert session.scalar(open_visits) > 0

    run_with_zones(sessions, detector, tmp_path, max_seconds=1)
    with sessions() as session:
        assert session.scalar(open_records) == 0
        assert session.scalar(open_visits) == 0
        # Zones are reused by the second run, not added again.
        assert session.scalar(select(func.count()).select_from(Zone)) == 4


def test_zone_removed_from_the_configuration_becomes_inactive(sessions, detector, tmp_path):
    camera = [CameraConfig("cam1", "data/cam1.mp4")]
    zones = sample_cameras("cam1")[1]["cam1"]
    for configured in (zones, zones[:1]):
        run_pipeline(
            camera, detector, sessions, Run(data_dir=tmp_path), max_seconds=0.1,
            zones={"cam1": configured},
        )
    with sessions() as session:
        active = dict(session.execute(select(Zone.name, Zone.is_active)).all())
    assert active == {"left_floor": True, "right_floor": False}


def test_one_broken_camera_does_not_stop_the_other(sessions, detector, tmp_path):
    cameras = [CameraConfig("broken", "data/none.mp4"), CameraConfig("cam1", "data/cam1.mp4")]
    run = run_pipeline(cameras, detector, sessions, Run(data_dir=tmp_path), max_seconds=1)
    assert run.failed == ["broken"]
    assert run.counts["cam1"]["started"] == 5
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(Camera)) == 1
