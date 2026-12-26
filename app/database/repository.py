"""Saves pipeline results. The caller controls the transaction (commit or rollback)."""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

import numpy as np
from sqlalchemy import Select, delete, func, select, update
from sqlalchemy.orm import Session

from app.analytics.matching import Pair
from app.analytics.track_events import TrackEvent
from app.analytics.zones import Zone
from app.cameras import UPLOAD_PREFIX
from app.database.models import (
    Camera,
    EntryExitRecord,
    Person,
    PersonMatch,
    RestrictedAreaAlert,
    Snapshot,
    TrackingEvent,
    TrackingEventType,
    ZoneVisit,
)
from app.database.models import Zone as ZoneRow
from app.database.queries import persons_of_run


def get_or_create_camera(session: Session, name: str, source: str) -> int:
    """Return the ID of the named camera, adding it the first time it is used."""
    camera = session.scalar(select(Camera).where(Camera.name == name))
    if camera is None:
        camera = Camera(name=name, source=source)
        session.add(camera)
        session.flush()  # asks PostgreSQL for the new ID
    else:
        camera.source = source
    return camera.id


def sync_zones(session: Session, camera_id: int, zones: list[Zone]) -> dict[str, int]:
    """Copy the configured zones of a camera to the database and return their IDs.

    Zones removed from the configuration are only marked inactive, because old
    visits still refer to them.
    """
    rows = {
        row.name: row
        for row in session.scalars(select(ZoneRow).where(ZoneRow.camera_id == camera_id))
    }
    for row in rows.values():
        row.is_active = False
    for zone in zones:
        row = rows.get(zone.name)
        if row is None:
            row = rows[zone.name] = ZoneRow(camera_id=camera_id, name=zone.name)
            session.add(row)
        row.polygon = [list(corner) for corner in zone.polygon]
        row.is_restricted = zone.restricted
        row.is_active = True
    session.flush()
    return {zone.name: rows[zone.name].id for zone in zones}


def close_unfinished_records(session: Session, camera_id: int) -> int:
    """Close records left open by a run that crashed, using the time last seen.

    Returns how many records were closed.
    """
    last_seen = select(Person.last_seen_at)
    entries = session.execute(
        update(EntryExitRecord)
        .where(EntryExitRecord.camera_id == camera_id, EntryExitRecord.exited_at.is_(None))
        .values(
            exited_at=func.greatest(
                EntryExitRecord.entered_at,
                last_seen.where(Person.id == EntryExitRecord.person_id).scalar_subquery(),
            )
        )
        .execution_options(synchronize_session=False)
    )
    camera_zones = select(ZoneRow.id).where(ZoneRow.camera_id == camera_id)
    visits = session.execute(
        update(ZoneVisit)
        .where(ZoneVisit.zone_id.in_(camera_zones), ZoneVisit.exited_at.is_(None))
        .values(
            exited_at=func.greatest(
                ZoneVisit.entered_at,
                last_seen.where(Person.id == ZoneVisit.person_id).scalar_subquery(),
            )
        )
        .execution_options(synchronize_session=False)
    )
    return entries.rowcount + visits.rowcount


def close_unfinished_of(session: Session, camera_name: str) -> None:
    """Close the open records of a camera whose processing has failed."""
    camera_id = session.scalar(select(Camera.id).where(Camera.name == camera_name))
    if camera_id is not None:
        close_unfinished_records(session, camera_id)


def delete_upload_records(session: Session, camera_name: str) -> None:
    """Delete the camera of one uploaded video and everything recorded with it."""
    if not camera_name.startswith(UPLOAD_PREFIX):
        raise ValueError(f"{camera_name} is not an uploaded video")
    camera_id = session.scalar(select(Camera.id).where(Camera.name == camera_name))
    if camera_id is None:
        return  # it was never processed
    persons = session.scalars(
        select(EntryExitRecord.person_id)
        .where(EntryExitRecord.camera_id == camera_id)
        .union(
            select(TrackingEvent.person_id).where(
                TrackingEvent.camera_id == camera_id, TrackingEvent.person_id.is_not(None)
            )
        )
    ).all()
    visits = select(ZoneVisit.id).join(ZoneRow).where(ZoneRow.camera_id == camera_id)
    zones = select(ZoneRow.id).where(ZoneRow.camera_id == camera_id)
    # Rows that refer to others go first.
    for statement in (
        delete(Snapshot).where(Snapshot.camera_id == camera_id),
        delete(RestrictedAreaAlert).where(RestrictedAreaAlert.zone_visit_id.in_(visits)),
        delete(ZoneVisit).where(ZoneVisit.zone_id.in_(zones)),
        delete(ZoneRow).where(ZoneRow.camera_id == camera_id),
        delete(EntryExitRecord).where(EntryExitRecord.camera_id == camera_id),
        delete(TrackingEvent).where(TrackingEvent.camera_id == camera_id),
        delete(PersonMatch).where(
            PersonMatch.from_person_id.in_(persons) | PersonMatch.to_person_id.in_(persons)
        ),
        delete(Person).where(Person.id.in_(persons)),
        delete(Camera).where(Camera.id == camera_id),
    ):
        session.execute(statement, execution_options={"synchronize_session": False})


def record_entry(session: Session, camera_id: int, entered_at: datetime) -> tuple[int, int]:
    """Add an anonymous person and their entry. Returns the person and record IDs.

    Every track gets its own person. Tracks that may be the same person are linked
    afterwards by replace_matches.
    """
    person = Person(first_seen_at=entered_at, last_seen_at=entered_at)
    session.add(person)
    session.flush()
    record = EntryExitRecord(camera_id=camera_id, person_id=person.id, entered_at=entered_at)
    session.add(record)
    session.flush()
    return person.id, record.id


def record_exit(session: Session, record_id: int, exited_at: datetime) -> None:
    session.get_one(EntryExitRecord, record_id).exited_at = exited_at


def record_seen(session: Session, person_id: int, seen_at: datetime) -> None:
    session.get_one(Person, person_id).last_seen_at = seen_at


def record_appearance(session: Session, person_id: int, embedding: np.ndarray) -> None:
    session.get_one(Person, person_id).embedding = embedding.tolist()


def replace_matches(
    session: Session, run_id: uuid.UUID, matches: list[Pair], threshold: float
) -> None:
    """Save the cross-camera matches of a run instead of its earlier ones."""
    session.execute(
        delete(PersonMatch)
        .where(PersonMatch.from_person_id.in_(persons_of_run(run_id)))
        .execution_options(synchronize_session=False)
    )
    for pair in matches:
        session.add(
            PersonMatch(
                from_person_id=pair.earlier.person_id,
                to_person_id=pair.later.person_id,
                similarity=pair.similarity,
                threshold=threshold,
            )
        )


def record_zone_entry(
    session: Session, zone_id: int, person_id: int, entered_at: datetime
) -> int:
    """Start a zone visit and return its ID."""
    visit = ZoneVisit(zone_id=zone_id, person_id=person_id, entered_at=entered_at)
    session.add(visit)
    session.flush()
    return visit.id


def record_zone_exit(session: Session, visit_id: int, exited_at: datetime) -> None:
    """Finish a zone visit. PostgreSQL then fills in duration_seconds."""
    session.get_one(ZoneVisit, visit_id).exited_at = exited_at


def record_alert(session: Session, visit_id: int, triggered_at: datetime) -> int:
    """Add the alert of a visit to a restricted zone and return its ID.

    The database allows only one alert per visit.
    """
    alert = RestrictedAreaAlert(zone_visit_id=visit_id, triggered_at=triggered_at)
    session.add(alert)
    session.flush()
    return alert.id


@dataclass(frozen=True)
class AlertDetails:
    """An alert together with everything it is linked to."""

    alert_id: int
    triggered_at: datetime
    acknowledged_at: datetime | None
    camera_id: int
    camera_name: str
    zone_id: int
    zone_name: str
    person_id: int
    run_id: uuid.UUID
    track_id: int
    snapshot_id: int | None
    snapshot_path: str | None  # relative to data/
    snapshot_taken_at: datetime | None


def alerts_query(
    run_id: uuid.UUID | None = None,
    camera_id: int | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
) -> Select:
    """Select alerts with everything they are linked to, newest first.

    The columns match AlertDetails.
    """
    query = (
        select(
            RestrictedAreaAlert.id.label("alert_id"),
            RestrictedAreaAlert.triggered_at,
            RestrictedAreaAlert.acknowledged_at,
            Camera.id.label("camera_id"),
            Camera.name.label("camera_name"),
            ZoneRow.id.label("zone_id"),
            ZoneRow.name.label("zone_name"),
            ZoneVisit.person_id,
            TrackingEvent.run_id,
            TrackingEvent.track_id,
            Snapshot.id.label("snapshot_id"),
            Snapshot.file_path.label("snapshot_path"),
            Snapshot.taken_at.label("snapshot_taken_at"),
        )
        .join(ZoneVisit, ZoneVisit.id == RestrictedAreaAlert.zone_visit_id)
        .join(ZoneRow, ZoneRow.id == ZoneVisit.zone_id)
        .join(Camera, Camera.id == ZoneRow.camera_id)
        # A track has exactly one "started" event, which gives its run and number.
        .join(
            TrackingEvent,
            (TrackingEvent.person_id == ZoneVisit.person_id)
            & (TrackingEvent.camera_id == Camera.id)
            & (TrackingEvent.event_type == TrackingEventType.STARTED),
        )
        .outerjoin(Snapshot, Snapshot.alert_id == RestrictedAreaAlert.id)
        .order_by(RestrictedAreaAlert.triggered_at.desc(), RestrictedAreaAlert.id.desc())
    )
    if run_id is not None:
        query = query.where(TrackingEvent.run_id == run_id)
    if camera_id is not None:
        query = query.where(Camera.id == camera_id)
    if start is not None:
        query = query.where(RestrictedAreaAlert.triggered_at >= start)
    if end is not None:
        query = query.where(RestrictedAreaAlert.triggered_at <= end)
    return query


def list_alerts(session: Session, run_id: uuid.UUID | None = None) -> list[AlertDetails]:
    """Return alerts with their camera, zone, person, track and snapshot, newest first."""
    return [AlertDetails(*row) for row in session.execute(alerts_query(run_id))]


def add_tracking_event(
    session: Session,
    camera_id: int,
    person_id: int,
    run_id: uuid.UUID,
    video_start: datetime,
    event: TrackEvent,
    scale: float,
) -> None:
    """Add an event, converting its box to pixels of the original video."""
    x1, y1, x2, y2 = (value * scale for value in event.person.box)
    session.add(
        TrackingEvent(
            camera_id=camera_id,
            person_id=person_id,
            run_id=run_id,
            track_id=event.person.track_id,
            event_type=event.type,
            occurred_at=video_start + timedelta(seconds=event.offset),
            confidence=event.person.confidence,
            x1=x1,
            y1=y1,
            x2=x2,
            y2=y2,
        )
    )


def add_snapshot(
    session: Session,
    camera_id: int,
    person_id: int,
    file_path: str,
    taken_at: datetime,
    alert_id: int | None = None,
) -> None:
    session.add(
        Snapshot(
            camera_id=camera_id,
            person_id=person_id,
            alert_id=alert_id,
            file_path=file_path,
            taken_at=taken_at,
        )
    )
