"""Detects and tracks people in the configured videos, and records their visits and alerts.
At the end it looks for people who may have walked from one camera to another.

    python -m app.pipeline                 process all cameras in config/cameras.json
    python -m app.pipeline --camera cam1   process only this camera (or several)
    python -m app.pipeline --show          also show the pictures (Q or Esc stops)
    python -m app.pipeline --save-video    also save marked videos in data/output/
"""

import argparse
import heapq
import logging
import sys
import time
import uuid
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import cv2
import numpy as np
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app import uploads
from app.analytics.track_events import TrackEvent, TrackEvents
from app.analytics.zones import Zone, ZoneCheck, ZoneEvent, ZoneEventType, ZoneMonitor, load_zones
from app.cameras import CameraConfig, choose_cameras, load_cameras
from app.config import BASE_DIR, settings
from app.database.connection import SessionLocal, check_health, pipeline_lock
from app.database.init_db import missing_tables
from app.database.models import TrackingEventType
from app.database.repository import (
    add_snapshot,
    add_tracking_event,
    close_unfinished_of,
    close_unfinished_records,
    get_or_create_camera,
    record_alert,
    record_appearance,
    record_entry,
    record_exit,
    record_seen,
    record_zone_entry,
    record_zone_exit,
    sync_zones,
)
from app.matching import configured_routes, match_run
from app.uploads import Upload
from app.video.source import Frame, VideoError, VideoFile
from app.video.writer import MarkedVideoWriter
from app.vision.appearance import AppearanceModel
from app.vision.detector import PersonDetector
from app.vision.drawing import draw_people, draw_zones
from app.vision.tracked_person import TrackedPerson
from app.vision.tracker import PersonTracker

logger = logging.getLogger(__name__)


class CameraWorker:
    """Everything that belongs to one camera during a run."""

    def __init__(
        self,
        config: CameraConfig,
        zones: list[Zone],
        sessions: sessionmaker[Session],
        run: "Run",
        appearance_model: AppearanceModel | None = None,
    ):
        self.name = config.name
        self.run = run
        self.sessions = sessions
        self.video = VideoFile(
            BASE_DIR / config.source, settings.process_fps, settings.process_width
        )
        self.tracker = PersonTracker(
            settings.detection_confidence,
            settings.tracking_low_confidence,
            # Just under the exit timeout, so an ID never returns after its track has ended.
            lost_frames=max(1, int(settings.process_fps * settings.exit_timeout_seconds) - 1),
            appearance_model=appearance_model,
            margin=settings.tracking_margin,
            hidden_min=settings.tracking_hidden_min,
            refind_from=settings.tracking_refind_from,
        )
        self.track_events = TrackEvents(
            settings.min_track_frames,
            settings.track_sample_seconds,
            settings.exit_timeout_seconds,
        )
        self.zone_monitor = ZoneMonitor(zones, settings.zone_confirm_frames)
        # Database IDs of what is open now: track -> (person, entry record),
        # and (track, zone name) -> zone visit.
        self.open_entries: dict[int, tuple[int, int]] = {}
        self.open_visits: dict[tuple[int, str], int] = {}
        self.appearance_model = appearance_model
        self.appearances: dict[int, np.ndarray] = {}  # track -> sum of its embeddings
        self.counts: Counter[str] = Counter()
        self.writer: MarkedVideoWriter | None = None
        with sessions.begin() as session:
            self.camera_id = get_or_create_camera(session, config.name, config.source)
            closed = close_unfinished_records(session, self.camera_id)
            self.zone_ids = sync_zones(session, self.camera_id, zones)
        if closed:
            logger.warning("%s: closed %d records left open by an earlier run", self.name, closed)

    def frames(self, max_seconds: float | None) -> Iterator[tuple[float, "CameraWorker", Frame]]:
        for frame in self.video.frames():
            if max_seconds is not None and frame.offset >= max_seconds:
                return
            yield frame.offset, self, frame

    def process(self, frame: Frame, detector: PersonDetector) -> np.ndarray:
        """Analyse one frame, save what happened and return the marked picture."""
        height, width = frame.image.shape[:2]
        people = self.tracker.update(detector.detect(frame.image), frame.image)
        track_events = self.track_events.update(frame.offset, people)
        zone_events = self.zone_monitor.update(
            frame.offset, people, width, height, self.track_events.confirmed
        )
        zone_events += self.zone_monitor.end_missing(self.track_events.active)
        self._update_appearances(track_events, people, frame.image)

        picture = draw_zones(frame.image, self.zone_monitor.zones, self.zone_monitor.occupancy())
        title = f"{self.name}  {frame.offset:.1f}s"
        picture = draw_people(picture, people, title, self.zone_monitor.intruders())
        self.counts["frames"] += 1
        self.counts["frames with people"] += bool(people)
        self._save(track_events, zone_events, frame.offset, picture)
        if self.run.save_video:
            self._write_video(picture)
        return picture

    def _update_appearances(
        self, track_events: list[TrackEvent], people: list[TrackedPerson], image: np.ndarray
    ) -> None:
        """Add the current look of each track that has an event, so about once a second."""
        if self.appearance_model is None:
            return
        # A "started" event holds an older box, so take the box in the current picture.
        boxes = {person.track_id: person.box for person in people}
        for track_id in {event.person.track_id for event in track_events} & boxes.keys():
            embedding = self.appearance_model.embed(image, boxes[track_id])
            if embedding is not None:
                self.appearances[track_id] = self.appearances.get(track_id, 0) + embedding

    def finish(self) -> None:
        """End the tracks and zone visits that are still open."""
        track_events = self.track_events.finish()
        self._save(track_events, self.zone_monitor.end_missing(self.track_events.active))
        self.run.zone_checks[self.name] = self.zone_monitor.checks()
        for check in self.run.zone_checks[self.name]:
            if check.looks_misplaced:
                logger.warning(
                    "%s: %d tracks passed in front of zone '%s', but no feet entered it. "
                    "It may be drawn on a wall instead of the floor",
                    self.name,
                    check.passed_in_front,
                    check.zone,
                )

    def close(self) -> None:
        self.video.close()
        if self.writer is not None:
            self.writer.close()

    def _time(self, offset: float) -> datetime:
        """Turn a position in the video into a date and time."""
        return self.run.started_at + timedelta(seconds=offset)

    def _save(
        self,
        track_events: list[TrackEvent],
        zone_events: list[ZoneEvent],
        offset: float = 0.0,
        picture: np.ndarray | None = None,
    ) -> None:
        if not track_events and not zone_events:
            return
        # Everything from one frame is saved together or not at all.
        with self.sessions.begin() as session:
            # Track events come first, because a new track creates the person that
            # its zone visits refer to.
            for event in track_events:
                self._save_track_event(session, event, offset, picture)
            for event in zone_events:
                self._save_zone_event(session, event, offset, picture)
            for event in track_events:
                if event.type is TrackingEventType.ENDED:
                    del self.open_entries[event.person.track_id]
                    self.appearances.pop(event.person.track_id, None)
        for event in track_events + zone_events:
            self.counts[event.type.value] += 1

    def _save_track_event(
        self, session: Session, event: TrackEvent, offset: float, picture: np.ndarray | None
    ) -> None:
        track_id, happened_at = event.person.track_id, self._time(event.offset)
        if event.type is TrackingEventType.STARTED:
            self.open_entries[track_id] = record_entry(session, self.camera_id, happened_at)
        person_id, record_id = self.open_entries[track_id]
        if event.type is TrackingEventType.ENDED:
            record_exit(session, record_id, happened_at)
            if track_id in self.appearances:
                total = self.appearances[track_id]
                record_appearance(session, person_id, total / np.linalg.norm(total))
        record_seen(session, person_id, happened_at)
        add_tracking_event(
            session,
            self.camera_id,
            person_id,
            self.run.id,
            self.run.started_at,
            event,
            self.video.scale,
        )
        if event.type is TrackingEventType.STARTED and picture is not None:
            path = self._write_snapshot(f"track{track_id}", picture)
            if path is not None:
                add_snapshot(session, self.camera_id, person_id, path, self._time(offset))
                self.counts["snapshots"] += 1

    def _save_zone_event(
        self, session: Session, event: ZoneEvent, offset: float, picture: np.ndarray | None
    ) -> None:
        key = (event.track_id, event.zone)
        happened_at = self._time(event.offset)
        if event.type is ZoneEventType.ENTERED:
            person_id, _ = self.open_entries[event.track_id]
            self.open_visits[key] = record_zone_entry(
                session, self.zone_ids[event.zone], person_id, happened_at
            )
            if event.raises_alert:
                self._save_alert(session, event, person_id, offset, picture)
        else:
            record_zone_exit(session, self.open_visits.pop(key), happened_at)

    def _save_alert(
        self,
        session: Session,
        event: ZoneEvent,
        person_id: int,
        offset: float,
        picture: np.ndarray | None,
    ) -> None:
        visit_id = self.open_visits[(event.track_id, event.zone)]
        alert_id = record_alert(session, visit_id, self._time(event.offset))
        logger.warning(
            "%s: ALERT %d: track %d (person %d) entered restricted zone '%s' at %.1fs",
            self.name,
            alert_id,
            event.track_id,
            person_id,
            event.zone,
            event.offset,
        )
        self.counts["alerts"] += 1
        # An alert is still saved if its picture cannot be written.
        path = None if picture is None else self._write_snapshot(f"alert{alert_id}", picture)
        if path is not None:
            add_snapshot(session, self.camera_id, person_id, path, self._time(offset), alert_id)
            self.counts["snapshots"] += 1

    def _write_snapshot(self, label: str, picture: np.ndarray) -> str | None:
        """Save the picture and return its path relative to data/."""
        path = self.run.data_dir / "snapshots" / str(self.run.id) / f"{self.name}_{label}.jpg"
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            saved = cv2.imwrite(str(path), picture)
        except (OSError, cv2.error) as error:
            logger.error("%s: snapshot error: %s", self.name, error)
            saved = False
        if not saved:
            logger.error("%s: could not save snapshot %s", self.name, path)
            return None
        return path.relative_to(self.run.data_dir).as_posix()

    def _write_video(self, picture: np.ndarray) -> None:
        if self.writer is None:
            path = self.run.data_dir / "output" / str(self.run.id) / f"{self.name}.mp4"
            height, width = picture.shape[:2]
            self.writer = MarkedVideoWriter(path, settings.process_fps, width, height)
            logger.info("%s: saving marked video to %s", self.name, path)
        self.writer.write(picture)


@dataclass
class Run:
    """One run of the pipeline."""

    data_dir: Path = settings.data_dir
    save_video: bool = False
    id: uuid.UUID = field(default_factory=uuid.uuid4)
    # Both videos are treated as if they started at this moment.
    started_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    counts: dict[str, Counter[str]] = field(default_factory=dict)
    failed: list[str] = field(default_factory=list)  # cameras that could not be opened
    zone_checks: dict[str, list[ZoneCheck]] = field(default_factory=dict)


def run_pipeline(
    cameras: list[CameraConfig],
    detector: PersonDetector,
    sessions: sessionmaker[Session],
    run: Run,
    show: bool = False,
    max_seconds: float | None = None,
    zones: dict[str, list[Zone]] | None = None,
    appearance_model: AppearanceModel | None = None,
    on_progress: Callable[[float], None] | None = None,
) -> Run:
    """Process all cameras together, always taking the earliest frame next."""
    workers: list[CameraWorker] = []
    try:
        for config in cameras:
            try:
                worker = CameraWorker(
                    config, (zones or {}).get(config.name, []), sessions, run, appearance_model
                )
            except VideoError as error:
                logger.error("%s: %s", config.name, error)  # carry on with the other cameras
                run.failed.append(config.name)
                continue
            workers.append(worker)
            run.counts[worker.name] = worker.counts
            video = worker.video
            logger.info(
                "%s: opened %s (%dx%d, %.2f FPS)",
                worker.name,
                video.path.name,
                video.width,
                video.height,
                video.fps,
            )

        try:
            streams = [worker.frames(max_seconds) for worker in workers]
            for _, worker, frame in heapq.merge(*streams, key=lambda item: item[0]):
                picture = worker.process(frame, detector)
                if on_progress is not None:
                    on_progress(frame.offset)
                if show:
                    cv2.imshow(worker.name, picture)
                    if cv2.waitKey(1) & 0xFF in (ord("q"), 27):
                        logger.info("Stopped by the user")
                        break
        except KeyboardInterrupt:
            logger.info("Stopped with Ctrl+C")
        for worker in workers:
            worker.finish()
    finally:
        for worker in workers:
            worker.close()
        if show:
            cv2.destroyAllWindows()
    return run


def setup_logging() -> None:
    log_dir = settings.data_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(log_dir / "pipeline.log", encoding="utf-8"),
        ],
    )


def process(args: argparse.Namespace, upload: Upload | None) -> str | None:
    """Process the videos. Returns None, or the reason if it did not work."""
    if missing := missing_tables():
        logger.error("Missing tables: %s. Run: python -m app.database.init_db", ", ".join(missing))
        return "The database tables are missing"

    try:
        if upload is None:
            cameras = load_cameras(settings.config_dir / "cameras.json")
            zones = load_zones(settings.config_dir / "zones.json", [c.name for c in cameras])
            cameras = choose_cameras(cameras, args.camera)
            run = Run(save_video=args.save_video)
            max_seconds, on_progress = args.seconds, None
        else:
            path = upload.video
            source = path.relative_to(BASE_DIR) if path.is_relative_to(BASE_DIR) else path
            cameras = [CameraConfig(upload.camera, source.as_posix())]
            zones = {upload.camera: uploads.zones_of(upload)}
            run = Run(settings.data_dir, save_video=True, id=uuid.UUID(upload.run_id))
            max_seconds = settings.max_upload_minutes * 60 + 1
            on_progress = UploadProgress(upload)
        detector = PersonDetector(
            settings.models_dir / "yolo26n.pt",
            settings.inference_device,
            settings.tracking_low_confidence,
        )
        routes = configured_routes()
        try:
            appearance_model = AppearanceModel(settings.models_dir)
        except FileNotFoundError as error:
            logger.warning("%s. Cross-camera matching is off for this run,", error)
            logger.warning("and track IDs are more likely to move to another person.")
            logger.warning("To turn it on: python -m scripts.download_models")
            appearance_model = None
        start = time.monotonic()
        run_pipeline(
            cameras,
            detector,
            SessionLocal,
            run,
            args.show,
            max_seconds,
            zones,
            appearance_model,
            on_progress,
        )
        if appearance_model is not None:
            with SessionLocal.begin() as session:
                match_run(session, run.id, routes)
    except (ValueError, FileNotFoundError) as error:
        logger.error("%s", error)
        return "The settings, the zones or the AI model could not be read"
    except SQLAlchemyError as error:
        logger.error("Stopped because saving to the database failed: %s", error)
        return "Saving to the database failed"
    except Exception:
        logger.exception("Stopped by an unexpected error")
        return "An unexpected error stopped the processing. See data/logs/pipeline.log"

    for name, counts in run.counts.items():
        logger.info("%s: %s", name, ", ".join(f"{key} {value}" for key, value in counts.items()))
    logger.info("Run %s finished in %.1fs", run.id, time.monotonic() - start)
    if run.failed:
        logger.error("Cameras that failed: %s", ", ".join(run.failed))
        return "The video could not be opened"
    if upload is not None:
        uploads.save_zone_checks(upload.id, run.zone_checks[upload.camera])
    return None


class UploadProgress:
    """Reports to the dashboard how far an upload has been processed."""

    def __init__(self, upload: Upload):
        self._upload = upload
        self._reported_at = 0.0

    def __call__(self, offset: float) -> None:
        if time.monotonic() - self._reported_at < 0.5:
            return
        self._reported_at = time.monotonic()
        # 100 is only shown once everything has been saved.
        percent = min(99, int(100 * offset / self._upload.duration_seconds))
        uploads.update(self._upload.id, state="processing", progress=percent)


def process_alone(args: argparse.Namespace, upload: Upload | None) -> str | None:
    health = check_health()
    if not health.ok:
        logger.error("Database connection failed: %s", health.message)
        return "The database is unavailable"
    logger.info(health.message)
    with pipeline_lock() as free:
        if not free:
            logger.error("Another run is in progress. Wait until it is finished.")
            return "Another video is being processed"
        return process(args, upload)


def main() -> int:
    parser = argparse.ArgumentParser(description="Detect and track people in the videos.")
    parser.add_argument("--camera", nargs="+", metavar="NAME", help="process only these cameras")
    parser.add_argument("--upload", metavar="ID", help="process a video uploaded in the dashboard")
    parser.add_argument("--show", action="store_true", help="show the marked pictures")
    parser.add_argument("--save-video", action="store_true", help="save marked videos")
    parser.add_argument("--seconds", type=float, help="process only the first part of each video")
    args = parser.parse_args()
    setup_logging()
    if args.upload is None:
        return 1 if process_alone(args, None) else 0

    # The dashboard starts this. It gives the upload a run ID first.
    try:
        upload = uploads.load(args.upload)
    except uploads.UploadError as error:
        logger.error("%s", error)
        return 1
    if upload.state != "starting" or upload.run_id is None:
        logger.error("Start uploaded videos in the dashboard")
        return 1
    problem = process_alone(args, upload)
    if problem is None:
        uploads.update(upload.id, state="finished", progress=100)
        return 0
    try:
        with SessionLocal.begin() as session:
            close_unfinished_of(session, upload.camera)
    except SQLAlchemyError as error:
        logger.error("Could not close the open records: %s", error)
    uploads.update(upload.id, state="failed", error=problem)
    return 1


if __name__ == "__main__":
    sys.exit(main())
