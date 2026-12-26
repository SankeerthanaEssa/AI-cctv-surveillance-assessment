"""Database tables, written as Python classes.

All times include a time zone. For recorded videos they must be the time in the
video, not the time at which the frame happened to be processed.
"""

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    REAL,
    CheckConstraint,
    Computed,
    DateTime,
    Double,
    Enum,
    ForeignKey,
    Index,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    # Predictable constraint names make error messages and later changes easier.
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map = {datetime: DateTime(timezone=True), float: Double}


class Camera(Base):
    """A camera, whose pictures come from a recorded video file."""

    __tablename__ = "cameras"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    # Path of the video file, relative to the project folder.
    source: Mapped[str] = mapped_column(Text)
    location: Mapped[str | None] = mapped_column(String(200))
    is_active: Mapped[bool] = mapped_column(server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Person(Base):
    """One anonymous person, shared by all cameras (the "global ID")."""

    __tablename__ = "persons"
    __table_args__ = (CheckConstraint("last_seen_at >= first_seen_at", name="seen_order"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    first_seen_at: Mapped[datetime]
    last_seen_at: Mapped[datetime]
    # Appearance numbers from the Re-ID model, used for cross-camera matching.
    embedding: Mapped[list[float] | None] = mapped_column(ARRAY(REAL))


class TrackingEventType(enum.Enum):
    STARTED = "started"  # a new track appeared
    UPDATED = "updated"  # an occasional position sample, not every frame
    MATCHED = "matched"  # the track was linked to a person
    ENDED = "ended"  # the track was lost


class TrackingEvent(Base):
    """Something that happened to a track on one camera."""

    __tablename__ = "tracking_events"
    __table_args__ = (
        CheckConstraint("confidence BETWEEN 0 AND 1", name="confidence_range"),
        CheckConstraint("x2 >= x1 AND y2 >= y1", name="box_order"),
        Index(None, "camera_id", "run_id", "track_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    camera_id: Mapped[int] = mapped_column(ForeignKey("cameras.id"))
    # Empty until the track has been matched to a person.
    person_id: Mapped[int | None] = mapped_column(ForeignKey("persons.id"), index=True)
    # ByteTrack numbers restart with the program, so run_id tells the runs apart.
    run_id: Mapped[uuid.UUID]
    track_id: Mapped[int]
    event_type: Mapped[TrackingEventType] = mapped_column(
        Enum(
            TrackingEventType,
            name="event_type",
            native_enum=False,
            create_constraint=True,
            length=20,
            values_callable=lambda members: [member.value for member in members],
        )
    )
    occurred_at: Mapped[datetime] = mapped_column(index=True)
    confidence: Mapped[float]
    # Box corners in pixels: (x1, y1) is top-left and (x2, y2) is bottom-right.
    x1: Mapped[float]
    y1: Mapped[float]
    x2: Mapped[float]
    y2: Mapped[float]


# PostgreSQL works this out itself. It stays empty until the person leaves.
DURATION_SQL = "EXTRACT(EPOCH FROM (exited_at - entered_at))"


class EntryExitRecord(Base):
    """One appearance of a person on a camera, from entry to exit."""

    __tablename__ = "entry_exit_records"
    __table_args__ = (
        CheckConstraint("exited_at >= entered_at", name="time_order"),
        # A person can have only one unfinished record per camera.
        Index(
            "uq_entry_exit_records_open",
            "person_id",
            "camera_id",
            unique=True,
            postgresql_where=text("exited_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    camera_id: Mapped[int] = mapped_column(ForeignKey("cameras.id"), index=True)
    person_id: Mapped[int] = mapped_column(ForeignKey("persons.id"), index=True)
    entered_at: Mapped[datetime] = mapped_column(index=True)
    exited_at: Mapped[datetime | None]  # empty while the person is still in view
    duration_seconds: Mapped[float | None] = mapped_column(Computed(DURATION_SQL, persisted=True))


class Zone(Base):
    """An area drawn on one camera's picture."""

    __tablename__ = "zones"
    __table_args__ = (
        UniqueConstraint("camera_id", "name"),
        CheckConstraint(
            "CASE WHEN jsonb_typeof(polygon) = 'array' "
            "THEN jsonb_array_length(polygon) >= 3 ELSE false END",
            name="polygon_points",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    camera_id: Mapped[int] = mapped_column(ForeignKey("cameras.id"))
    name: Mapped[str] = mapped_column(String(100))
    # Corner points as fractions of the picture, e.g. [[0.1, 0.2], [0.5, 0.2], [0.5, 0.9]],
    # so a zone still fits if the video size changes.
    polygon: Mapped[list[list[float]]] = mapped_column(JSONB)
    is_restricted: Mapped[bool] = mapped_column(server_default=text("false"))
    is_active: Mapped[bool] = mapped_column(server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class ZoneVisit(Base):
    """One stay of a person inside a zone, with its duration."""

    __tablename__ = "zone_visits"
    __table_args__ = (
        CheckConstraint("exited_at >= entered_at", name="time_order"),
        # A person can have only one unfinished visit per zone.
        Index(
            "uq_zone_visits_open",
            "person_id",
            "zone_id",
            unique=True,
            postgresql_where=text("exited_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    zone_id: Mapped[int] = mapped_column(ForeignKey("zones.id"), index=True)
    person_id: Mapped[int] = mapped_column(ForeignKey("persons.id"), index=True)
    entered_at: Mapped[datetime] = mapped_column(index=True)
    exited_at: Mapped[datetime | None]  # empty while the person is still inside
    duration_seconds: Mapped[float | None] = mapped_column(Computed(DURATION_SQL, persisted=True))


class PersonMatch(Base):
    """Two tracks on different cameras that may be the same person.

    This is a suggestion by the Re-ID model, not a proven identity. The two persons
    are kept apart, so a wrong match never mixes up their records.
    """

    __tablename__ = "person_matches"
    __table_args__ = (
        CheckConstraint("similarity BETWEEN 0 AND 1", name="similarity_range"),
        CheckConstraint("from_person_id <> to_person_id", name="different_persons"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # unique=True: a track has at most one next track and one previous track.
    from_person_id: Mapped[int] = mapped_column(ForeignKey("persons.id"), unique=True)
    to_person_id: Mapped[int] = mapped_column(ForeignKey("persons.id"), unique=True)
    similarity: Mapped[float]  # confidence score: how alike they look, not a probability
    threshold: Mapped[float]  # the setting that was used
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class RestrictedAreaAlert(Base):
    """A warning that someone entered a restricted zone.

    The zone, camera and person are found through the zone visit.
    """

    __tablename__ = "restricted_area_alerts"

    id: Mapped[int] = mapped_column(primary_key=True)
    # unique=True: one alert per visit, not one per frame.
    zone_visit_id: Mapped[int] = mapped_column(ForeignKey("zone_visits.id"), unique=True)
    triggered_at: Mapped[datetime] = mapped_column(index=True)
    acknowledged_at: Mapped[datetime | None]  # when a user marked it as seen


class Snapshot(Base):
    """A saved picture. Only its location is stored here; the image is in data/."""

    __tablename__ = "snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)
    camera_id: Mapped[int] = mapped_column(ForeignKey("cameras.id"), index=True)
    person_id: Mapped[int | None] = mapped_column(ForeignKey("persons.id"), index=True)
    alert_id: Mapped[int | None] = mapped_column(
        ForeignKey("restricted_area_alerts.id"), index=True
    )
    file_path: Mapped[str] = mapped_column(Text, unique=True)  # relative to data/
    taken_at: Mapped[datetime] = mapped_column(index=True)
