"""The API endpoints for results. They only read data. See upload_routes for uploads."""

import logging
import uuid
from collections.abc import Iterator
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from fastapi.responses import FileResponse
from pydantic import AfterValidator
from sqlalchemy.orm import Session

from app.analytics.zones import load_zones
from app.api import schemas
from app.cameras import UPLOAD_PREFIX, load_cameras
from app.config import settings
from app.database import queries
from app.database.connection import SessionLocal, check_health
from app.database.init_db import missing_tables
from app.database.models import Person, Snapshot, TrackingEventType
from app.database.repository import alerts_query
from app.matching import compare_run, configured_routes
from app.video.playback import find_marked_video

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api")


def get_session() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session


def with_time_zone(value: datetime) -> datetime:
    """Treat a time without a time zone as this computer's local time."""
    if value.tzinfo is not None:
        return value
    try:
        return value.astimezone()
    except (OverflowError, OSError) as error:
        raise ValueError("time is out of range") from error


MAX_ID = 2**31 - 1  # the largest number a PostgreSQL integer can hold
SessionDep = Annotated[Session, Depends(get_session)]
Id = Annotated[int, Path(ge=1, le=MAX_ID)]
IdFilter = Annotated[int | None, Query(ge=1, le=MAX_ID)]
Limit = Annotated[int, Query(ge=1, le=200, description="Records per page")]
Offset = Annotated[int, Query(ge=0, le=MAX_ID, description="Records to skip")]
Time = Annotated[datetime, AfterValidator(with_time_zone)]
StartTime = Annotated[Time | None, Query(description="Earliest time, e.g. 2026-01-31T09:00:00")]
EndTime = Annotated[Time | None, Query(description="Latest time, e.g. 2026-01-31T17:00:00")]


def check_time_range(start: datetime | None, end: datetime | None) -> None:
    if start is not None and end is not None and start > end:
        raise HTTPException(422, "start_time must not be after end_time")


@router.get("/health", responses={503: {"model": schemas.Health}})
def health(response: Response) -> schemas.Health:
    """Is the application running, and can it use the database?"""
    result = check_health()
    ok, message = result.ok, result.message
    if not ok:
        # The full reason can name the host and user, so it goes only to the log.
        logger.error("Database check failed: %s", message)
        message = "Cannot connect to the database"
    elif missing := missing_tables():
        ok, message = False, f"Missing tables: {', '.join(missing)}"
    if not ok:
        response.status_code = 503
    return schemas.Health(
        status="ok" if ok else "unavailable", application=settings.app_name, database=message
    )


@router.get("/cameras")
def list_cameras(
    session: SessionDep, limit: Limit = 50, offset: Offset = 0
) -> schemas.Page[schemas.CameraOut]:
    rows, total = queries.fetch_page(session, queries.cameras_query(), limit, offset)
    return schemas.Page(items=rows, total=total, limit=limit, offset=offset)


@router.get("/runs")
def list_runs(
    session: SessionDep, limit: Limit = 50, offset: Offset = 0
) -> schemas.Page[schemas.RunOut]:
    """Runs of the pipeline, newest first."""
    rows, total = queries.fetch_page(session, queries.runs_query(), limit, offset)
    return schemas.Page(items=rows, total=total, limit=limit, offset=offset)


def _person(row, tracks) -> schemas.PersonOut:
    return schemas.PersonOut(
        id=row.id,
        first_seen_at=row.first_seen_at,
        last_seen_at=row.last_seen_at,
        in_view=row.in_view,
        tracks=tracks.get(row.id, []),
    )


@router.get("/persons")
def list_persons(
    session: SessionDep,
    camera_id: IdFilter = None,
    run_id: uuid.UUID | None = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> schemas.Page[schemas.PersonOut]:
    """Tracked persons, newest first. One record is one track, not one real person."""
    query = queries.persons_query(camera_id, run_id)
    rows, total = queries.fetch_page(session, query, limit, offset)
    tracks = queries.tracks_of(session, [row.id for row in rows])
    items = [_person(row, tracks) for row in rows]
    return schemas.Page(items=items, total=total, limit=limit, offset=offset)


@router.get("/persons/{person_id}/timeline", responses={404: {"description": "No such person"}})
def person_timeline(session: SessionDep, person_id: Id) -> schemas.PersonTimeline:
    """Everything recorded about one person, in order of time."""
    person = session.execute(queries.persons_query().where(Person.id == person_id)).one_or_none()
    if person is None:
        raise HTTPException(404, f"Person {person_id} not found")
    records = queries.entry_exit_records_of(session, person_id)
    visits = session.execute(queries.zone_visits_query(person_id=person_id)).all()[::-1]

    kind = schemas.TimelineItemType
    moments = []
    for record in records:
        moments.append((record.entered_at, kind.CAMERA_ENTRY, record.camera_name, None))
        moments.append((record.exited_at, kind.CAMERA_EXIT, record.camera_name, None))
    for visit in visits:
        place = (visit.camera_name, visit.zone_name)
        moments.append((visit.entered_at, kind.ZONE_ENTRY, *place))
        moments.append((visit.alert_triggered_at, kind.ALERT, *place))
        moments.append((visit.exited_at, kind.ZONE_EXIT, *place))
    order = list(kind)
    timeline = [
        schemas.TimelineItem(time=time, type=type_, camera_name=camera, zone_name=zone)
        for time, type_, camera, zone in moments
        if time is not None  # not left yet, or no alert
    ]
    timeline.sort(key=lambda item: (item.time, order.index(item.type)))
    return schemas.PersonTimeline(
        person=_person(person, queries.tracks_of(session, [person_id])),
        entry_exit_records=records,
        zone_visits=visits,
        timeline=timeline,
    )


@router.get("/events")
def list_events(
    session: SessionDep,
    camera_id: IdFilter = None,
    person_id: IdFilter = None,
    run_id: uuid.UUID | None = None,
    event_type: TrackingEventType | None = None,
    start_time: StartTime = None,
    end_time: EndTime = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> schemas.Page[schemas.EventOut]:
    """Tracking events, newest first. Times without a time zone mean the server's local time."""
    check_time_range(start_time, end_time)
    query = queries.events_query(camera_id, person_id, run_id, event_type, start_time, end_time)
    rows, total = queries.fetch_page(session, query, limit, offset)
    items = [
        schemas.EventOut(
            **row._mapping, box=schemas.BoundingBox(x1=row.x1, y1=row.y1, x2=row.x2, y2=row.y2)
        )
        for row in rows
    ]
    return schemas.Page(items=items, total=total, limit=limit, offset=offset)


@router.get("/zones")
def list_zones(
    session: SessionDep, limit: Limit = 50, offset: Offset = 0
) -> schemas.Page[schemas.ZoneOut]:
    """Zones from config/zones.json and the database. The status tells how they compare.

    When a zone is in both, the values shown are the ones in the database.
    """
    try:
        names = [camera.name for camera in load_cameras(settings.config_dir / "cameras.json")]
        configured = {
            (camera, zone.name): zone
            for camera, zones in load_zones(settings.config_dir / "zones.json", names).items()
            for zone in zones
        }
    except ValueError as error:
        logger.error("%s", error)
        raise HTTPException(500, "The camera or zone configuration file is not valid") from error

    items = []
    for row in queries.all_zones(session):
        zone = configured.pop((row.camera_name, row.name), None)
        if row.camera_name.startswith(UPLOAD_PREFIX):
            status = schemas.ZoneStatus.IN_SYNC  # drawn in the dashboard, not in the file
        elif zone is None:
            status = schemas.ZoneStatus.DATABASE_ONLY
        elif (
            [list(corner) for corner in zone.polygon] == row.polygon
            and zone.restricted == row.is_restricted
            and row.is_active
        ):
            status = schemas.ZoneStatus.IN_SYNC
        else:
            status = schemas.ZoneStatus.CONFIG_CHANGED
        items.append(
            schemas.ZoneOut(
                id=row.id,
                camera_name=row.camera_name,
                name=row.name,
                polygon=row.polygon,
                is_restricted=row.is_restricted,
                is_active=row.is_active,
                status=status,
            )
        )
    for (camera, name), zone in configured.items():  # those not found in the database
        items.append(
            schemas.ZoneOut(
                id=None,
                camera_name=camera,
                name=name,
                polygon=zone.polygon,
                is_restricted=zone.restricted,
                is_active=False,
                status=schemas.ZoneStatus.CONFIG_ONLY,
            )
        )
    items.sort(key=lambda item: (item.camera_name, item.name))
    page = items[offset : offset + limit]
    return schemas.Page(items=page, total=len(items), limit=limit, offset=offset)


@router.get("/zone-visits")
def list_zone_visits(
    session: SessionDep,
    run_id: uuid.UUID | None = None,
    camera_id: IdFilter = None,
    zone_id: IdFilter = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> schemas.Page[schemas.ZoneVisitOut]:
    """Zone visits, newest first."""
    query = queries.zone_visits_query(run_id, camera_id, zone_id)
    rows, total = queries.fetch_page(session, query, limit, offset)
    return schemas.Page(items=rows, total=total, limit=limit, offset=offset)


@router.get("/alerts")
def list_alerts(
    session: SessionDep,
    camera_id: IdFilter = None,
    run_id: uuid.UUID | None = None,
    start_time: StartTime = None,
    end_time: EndTime = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> schemas.Page[schemas.AlertOut]:
    """Restricted-area alerts, newest first."""
    check_time_range(start_time, end_time)
    query = alerts_query(run_id, camera_id, start_time, end_time)
    rows, total = queries.fetch_page(session, query, limit, offset)
    items = [
        schemas.AlertOut(
            **row._mapping,
            id=row.alert_id,
            snapshot=None
            if row.snapshot_id is None
            else schemas.SnapshotOut(
                id=row.snapshot_id,
                path=row.snapshot_path,
                url=f"/api/snapshots/{row.snapshot_id}/image",
                taken_at=row.snapshot_taken_at,
            ),
        )
        for row in rows
    ]
    return schemas.Page(items=items, total=total, limit=limit, offset=offset)


def _match_side(row, side: str) -> schemas.MatchSide:
    values = {
        name: getattr(row, f"{side}_{name}")
        for name in ("person_id", "camera_name", "track_id", "entered_at", "exited_at")
    }
    snapshot_id = getattr(row, f"{side}_snapshot_id")
    url = f"/api/snapshots/{snapshot_id}/image" if snapshot_id else None
    return schemas.MatchSide(**values, snapshot_url=url)


@router.get("/matches")
def list_matches(
    session: SessionDep,
    run_id: uuid.UUID | None = None,
    person_id: IdFilter = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> schemas.Page[schemas.MatchOut]:
    """Possible cross-camera matches, most similar first. They are not verified identities."""
    query = queries.matches_query(run_id, person_id)
    rows, total = queries.fetch_page(session, query, limit, offset)
    items = [
        schemas.MatchOut(
            id=row.id,
            run_id=row.from_run_id,
            similarity=row.similarity,
            threshold=row.threshold,
            travel_seconds=(row.to_entered_at - row.from_exited_at).total_seconds(),
            departed=_match_side(row, "from"),
            arrived=_match_side(row, "to"),
        )
        for row in rows
    ]
    return schemas.Page(items=items, total=total, limit=limit, offset=offset)


@router.get("/matches/summary")
def matching_summary(session: SessionDep, run_id: uuid.UUID) -> schemas.MatchingSummary:
    """How many tracks of a run were compared, and how similar the best pair is.

    Uses the saved appearance data and the current settings. No AI model is loaded.
    """
    try:
        routes = configured_routes()
    except ValueError as error:
        raise HTTPException(500, "The camera settings cannot be read") from error
    rows = queries.appearances_of_run(session, run_id)
    result = compare_run(session, run_id, routes)
    return schemas.MatchingSummary(
        run_id=run_id,
        routes=routes,
        threshold=settings.reid_similarity_threshold,
        min_margin=settings.reid_min_margin,
        tracks=len(rows),
        tracks_with_appearance=sum(row.embedding is not None for row in rows),
        pairs=result.pairs,
        pairs_in_time=len(result.in_time),
        pairs_alike=len(result.alike),
        best_similarity=result.in_time[0].similarity if result.in_time else None,
    )


@router.get("/stats")
def stats(session: SessionDep, run_id: uuid.UUID | None = None) -> schemas.Stats:
    """Totals over all runs, or for one run. Cameras are always counted in total."""
    return schemas.Stats(**queries.count_records(session, run_id))


@router.get("/snapshots/{snapshot_id}/image", responses={404: {"description": "No such picture"}})
def snapshot_image(session: SessionDep, snapshot_id: Id) -> FileResponse:
    snapshot = session.get(Snapshot, snapshot_id)
    if snapshot is None:
        raise HTTPException(404, f"Snapshot {snapshot_id} not found")
    folder = (settings.data_dir / "snapshots").resolve()
    path = (settings.data_dir / snapshot.file_path).resolve()
    # Never serve a file from outside the snapshots folder.
    if not path.is_relative_to(folder) or not path.is_file():
        raise HTTPException(404, f"The picture of snapshot {snapshot_id} is missing")
    return FileResponse(path, media_type="image/jpeg")


@router.get("/videos")
def list_videos(session: SessionDep, run_id: uuid.UUID) -> list[schemas.VideoOut]:
    """The marked recordings of one run, one for each camera."""
    videos = []
    for camera in session.execute(queries.cameras_query()):
        found = find_marked_video(settings.data_dir, run_id, camera.name)
        url = f"/api/videos/{run_id}/{camera.name}" if found else None
        videos.append(schemas.VideoOut(run_id=run_id, camera_name=camera.name, url=url))
    return videos


@router.get("/videos/{run_id}/{camera_name}", responses={404: {"description": "No such video"}})
def video_file(
    run_id: uuid.UUID, camera_name: Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]+$")]
) -> FileResponse:
    """A marked recording. Supports jumping to any position."""
    path = find_marked_video(settings.data_dir, run_id, camera_name)
    if path is None:
        raise HTTPException(404, "There is no playable video for this run and camera")
    return FileResponse(path, media_type="video/mp4")
