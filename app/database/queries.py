"""Reads saved results for the API. Nothing here changes the database."""

import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import Row, Select, exists, func, select
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.orm import Session, aliased

from app.database.models import (
    Camera,
    EntryExitRecord,
    Person,
    PersonMatch,
    RestrictedAreaAlert,
    Snapshot,
    TrackingEvent,
    TrackingEventType,
    Zone,
    ZoneVisit,
)


def fetch_page(
    session: Session, query: Select, limit: int, offset: int
) -> tuple[Sequence[Row], int]:
    """Return one page of a query, and how many rows there are in total."""
    total = session.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
    return session.execute(query.limit(limit).offset(offset)).all(), total


def cameras_query() -> Select:
    return select(*Camera.__table__.columns).order_by(Camera.id)


def runs_query() -> Select:
    """Select pipeline runs, newest first."""
    started = func.min(TrackingEvent.occurred_at)
    return (
        select(
            TrackingEvent.run_id,
            started.label("started_at"),
            func.max(TrackingEvent.occurred_at).label("ended_at"),
            func.count()
            .filter(TrackingEvent.event_type == TrackingEventType.STARTED)
            .label("tracks"),
            func.array_agg(aggregate_order_by(Camera.name.distinct(), Camera.name)).label(
                "cameras"
            ),
        )
        .join(Camera, Camera.id == TrackingEvent.camera_id)
        .group_by(TrackingEvent.run_id)
        .order_by(started.desc())
    )


def persons_of_run(run_id: uuid.UUID) -> Select:
    """Select the IDs of the persons recorded in one run."""
    return select(TrackingEvent.person_id).where(
        TrackingEvent.run_id == run_id,
        TrackingEvent.event_type == TrackingEventType.STARTED,
        TrackingEvent.person_id.is_not(None),
    )


def persons_query(camera_id: int | None = None, run_id: uuid.UUID | None = None) -> Select:
    """Select persons, newest first. The appearance data (embedding) is left out."""
    in_view = exists().where(
        EntryExitRecord.person_id == Person.id, EntryExitRecord.exited_at.is_(None)
    )
    query = select(
        Person.id, Person.first_seen_at, Person.last_seen_at, in_view.label("in_view")
    ).order_by(Person.first_seen_at.desc(), Person.id.desc())
    if run_id is not None:
        query = query.where(Person.id.in_(persons_of_run(run_id)))
    if camera_id is not None:
        query = query.where(
            Person.id.in_(
                select(EntryExitRecord.person_id).where(EntryExitRecord.camera_id == camera_id)
            )
        )
    return query


def tracks_of(session: Session, person_ids: list[int]) -> dict[int, list[Row]]:
    """Return the tracks of each person."""
    query = (
        select(
            TrackingEvent.person_id,
            TrackingEvent.run_id,
            TrackingEvent.track_id,
            Camera.id.label("camera_id"),
            Camera.name.label("camera_name"),
        )
        .join(Camera)
        # A track has exactly one "started" event.
        .where(
            TrackingEvent.person_id.in_(person_ids),
            TrackingEvent.event_type == TrackingEventType.STARTED,
        )
        .order_by(TrackingEvent.occurred_at, TrackingEvent.id)
    )
    tracks = defaultdict(list)
    for row in session.execute(query):
        tracks[row.person_id].append(row)
    return tracks


def events_query(
    camera_id: int | None = None,
    person_id: int | None = None,
    run_id: uuid.UUID | None = None,
    event_type: TrackingEventType | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
) -> Select:
    """Select tracking events, newest first."""
    query = (
        select(*TrackingEvent.__table__.columns, Camera.name.label("camera_name"))
        .join(Camera, Camera.id == TrackingEvent.camera_id)
        .order_by(TrackingEvent.occurred_at.desc(), TrackingEvent.id.desc())
    )
    if camera_id is not None:
        query = query.where(TrackingEvent.camera_id == camera_id)
    if person_id is not None:
        query = query.where(TrackingEvent.person_id == person_id)
    if run_id is not None:
        query = query.where(TrackingEvent.run_id == run_id)
    if event_type is not None:
        query = query.where(TrackingEvent.event_type == event_type)
    if start is not None:
        query = query.where(TrackingEvent.occurred_at >= start)
    if end is not None:
        query = query.where(TrackingEvent.occurred_at <= end)
    return query


def entry_exit_records_of(session: Session, person_id: int) -> Sequence[Row]:
    return session.execute(
        select(*EntryExitRecord.__table__.columns, Camera.name.label("camera_name"))
        .join(Camera, Camera.id == EntryExitRecord.camera_id)
        .where(EntryExitRecord.person_id == person_id)
        .order_by(EntryExitRecord.entered_at, EntryExitRecord.id)
    ).all()


def zone_visits_query(
    run_id: uuid.UUID | None = None,
    camera_id: int | None = None,
    zone_id: int | None = None,
    person_id: int | None = None,
) -> Select:
    """Select zone visits with their zone, camera, track and alert, newest first."""
    query = (
        select(
            *ZoneVisit.__table__.columns,
            Zone.name.label("zone_name"),
            Camera.id.label("camera_id"),
            Camera.name.label("camera_name"),
            RestrictedAreaAlert.id.label("alert_id"),
            RestrictedAreaAlert.triggered_at.label("alert_triggered_at"),
            TrackingEvent.run_id,
            TrackingEvent.track_id,
        )
        .join(Zone, Zone.id == ZoneVisit.zone_id)
        .join(Camera, Camera.id == Zone.camera_id)
        .outerjoin(RestrictedAreaAlert, RestrictedAreaAlert.zone_visit_id == ZoneVisit.id)
        # A track has exactly one "started" event, which gives its run and number.
        .join(
            TrackingEvent,
            (TrackingEvent.person_id == ZoneVisit.person_id)
            & (TrackingEvent.camera_id == Camera.id)
            & (TrackingEvent.event_type == TrackingEventType.STARTED),
        )
        .order_by(ZoneVisit.entered_at.desc(), ZoneVisit.id.desc())
    )
    if run_id is not None:
        query = query.where(TrackingEvent.run_id == run_id)
    if camera_id is not None:
        query = query.where(Camera.id == camera_id)
    if zone_id is not None:
        query = query.where(Zone.id == zone_id)
    if person_id is not None:
        query = query.where(ZoneVisit.person_id == person_id)
    return query


def appearances_of_run(session: Session, run_id: uuid.UUID) -> Sequence[Row]:
    """Return the tracks of a run with their times and embedding (which can be empty)."""
    return session.execute(
        select(
            Person.id.label("person_id"),
            Camera.name.label("camera_name"),
            EntryExitRecord.entered_at,
            EntryExitRecord.exited_at,
            Person.embedding,
        )
        .join(EntryExitRecord, EntryExitRecord.person_id == Person.id)
        .join(Camera, Camera.id == EntryExitRecord.camera_id)
        .where(Person.id.in_(persons_of_run(run_id)))
        .order_by(Person.id)
    ).all()


def matches_query(run_id: uuid.UUID | None = None, person_id: int | None = None) -> Select:
    """Select possible cross-camera matches with both tracks, most similar first."""
    query = select(
        PersonMatch.id, PersonMatch.similarity, PersonMatch.threshold, PersonMatch.created_at
    ).order_by(PersonMatch.similarity.desc(), PersonMatch.id)
    for side, column in (("from", PersonMatch.from_person_id), ("to", PersonMatch.to_person_id)):
        # A track has exactly one "started" event and one entry/exit record.
        track, record, camera = aliased(TrackingEvent), aliased(EntryExitRecord), aliased(Camera)
        picture = (
            select(func.min(Snapshot.id))
            .where(Snapshot.person_id == column, Snapshot.alert_id.is_(None))
            .correlate(PersonMatch)
            .scalar_subquery()
        )
        query = (
            query.add_columns(
                column.label(f"{side}_person_id"),
                camera.name.label(f"{side}_camera_name"),
                track.run_id.label(f"{side}_run_id"),
                track.track_id.label(f"{side}_track_id"),
                record.entered_at.label(f"{side}_entered_at"),
                record.exited_at.label(f"{side}_exited_at"),
                picture.label(f"{side}_snapshot_id"),
            )
            .join(
                track,
                (track.person_id == column) & (track.event_type == TrackingEventType.STARTED),
            )
            .join(record, record.person_id == column)
            .join(camera, camera.id == record.camera_id)
        )
    if run_id is not None:
        query = query.where(PersonMatch.from_person_id.in_(persons_of_run(run_id)))
    if person_id is not None:
        query = query.where(
            (PersonMatch.from_person_id == person_id) | (PersonMatch.to_person_id == person_id)
        )
    return query


def all_zones(session: Session) -> Sequence[Row]:
    return session.execute(
        select(*Zone.__table__.columns, Camera.name.label("camera_name"))
        .join(Camera, Camera.id == Zone.camera_id)
        .order_by(Camera.name, Zone.name)
    ).all()


def count_records(session: Session, run_id: uuid.UUID | None = None) -> dict[str, int]:
    """Return the number of each kind of record, in total or for one run."""

    def count(table) -> Select:
        return select(func.count()).select_from(table)

    counts = {
        "cameras": count(Camera),
        "persons": count(Person),
        "tracks": count(TrackingEvent).where(
            TrackingEvent.event_type == TrackingEventType.STARTED
        ),
        "events": count(TrackingEvent),
        "entry_exit_records": count(EntryExitRecord),
        "zone_visits": count(ZoneVisit),
        "alerts": count(RestrictedAreaAlert),
        "unacknowledged_alerts": count(RestrictedAreaAlert).where(
            RestrictedAreaAlert.acknowledged_at.is_(None)
        ),
    }
    if run_id is not None:
        persons = persons_of_run(run_id)
        visits = select(ZoneVisit.id).where(ZoneVisit.person_id.in_(persons))
        conditions = {
            "persons": Person.id.in_(persons),
            "tracks": TrackingEvent.run_id == run_id,
            "events": TrackingEvent.run_id == run_id,
            "entry_exit_records": EntryExitRecord.person_id.in_(persons),
            "zone_visits": ZoneVisit.person_id.in_(persons),
            "alerts": RestrictedAreaAlert.zone_visit_id.in_(visits),
            "unacknowledged_alerts": RestrictedAreaAlert.zone_visit_id.in_(visits),
        }
        for name, condition in conditions.items():
            counts[name] = counts[name].where(condition)
    # One query, so that all numbers are from the same moment.
    row = session.execute(
        select(*(query.scalar_subquery().label(name) for name, query in counts.items()))
    ).one()
    return dict(row._mapping)
