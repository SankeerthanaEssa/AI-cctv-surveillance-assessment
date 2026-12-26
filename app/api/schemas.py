"""The shape of the API's answers."""

import enum
import uuid
from datetime import datetime
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from app.database.models import TrackingEventType

T = TypeVar("T")


class Schema(BaseModel):
    model_config = ConfigDict(from_attributes=True)  # allows building from database rows


class Page(BaseModel, Generic[T]):
    """One page of a longer list."""

    items: list[T]
    total: int = Field(description="Number of matching records on all pages")
    limit: int
    offset: int


class Health(BaseModel):
    status: Literal["ok", "unavailable"]
    application: str
    database: str


class CameraOut(Schema):
    id: int
    name: str
    source: str
    location: str | None
    is_active: bool
    created_at: datetime


class TrackOut(Schema):
    run_id: uuid.UUID
    track_id: int = Field(description="ByteTrack number; only unique within a camera and run")
    camera_id: int
    camera_name: str


class PersonOut(Schema):
    """One tracked appearance. The same real person can have several of these records."""

    id: int
    first_seen_at: datetime
    last_seen_at: datetime
    in_view: bool = Field(description="True while the person has not left yet")
    tracks: list[TrackOut]


class RunOut(Schema):
    """One run of the pipeline."""

    run_id: uuid.UUID
    started_at: datetime = Field(description="Time of the first event")
    ended_at: datetime = Field(description="Time of the last event")
    tracks: int
    cameras: list[str] = Field(description="Cameras on which someone was tracked")


class VideoOut(BaseModel):
    """The marked recording of one camera in one run."""

    run_id: uuid.UUID
    camera_name: str
    url: str | None = Field(description="Empty if there is no video that a browser can play")


class BoundingBox(BaseModel):
    """Corners in pixels of the original video."""

    x1: float
    y1: float
    x2: float
    y2: float


class EventOut(BaseModel):
    id: int
    camera_id: int
    camera_name: str
    person_id: int | None = Field(description="Empty for events saved before persons were recorded")
    run_id: uuid.UUID
    track_id: int
    event_type: TrackingEventType
    occurred_at: datetime
    confidence: float
    box: BoundingBox


class EntryExitOut(Schema):
    id: int
    camera_id: int
    camera_name: str
    entered_at: datetime
    exited_at: datetime | None
    duration_seconds: float | None


class ZoneVisitOut(Schema):
    id: int
    zone_id: int
    zone_name: str
    camera_id: int
    camera_name: str
    entered_at: datetime
    exited_at: datetime | None
    duration_seconds: float | None
    alert_id: int | None
    person_id: int
    run_id: uuid.UUID
    track_id: int


class TimelineItemType(enum.Enum):
    # In the order to show things that happened at the same moment.
    CAMERA_ENTRY = "camera_entry"
    ZONE_ENTRY = "zone_entry"
    ALERT = "alert"
    ZONE_EXIT = "zone_exit"
    CAMERA_EXIT = "camera_exit"


class TimelineItem(BaseModel):
    time: datetime
    type: TimelineItemType
    camera_name: str
    zone_name: str | None = None


class PersonTimeline(BaseModel):
    person: PersonOut
    entry_exit_records: list[EntryExitOut]
    zone_visits: list[ZoneVisitOut]
    timeline: list[TimelineItem] = Field(description="Everything above in order of time")


class ZoneStatus(enum.Enum):
    IN_SYNC = "in_sync"  # the same in config/zones.json and the database
    CONFIG_CHANGED = "config_changed"  # the file was edited; the next run updates the database
    CONFIG_ONLY = "config_only"  # new in the file; the next run adds it
    DATABASE_ONLY = "database_only"  # removed from the file; kept for its old visits


class ZoneOut(BaseModel):
    id: int | None = Field(description="Empty until the zone is in the database")
    camera_name: str
    name: str
    polygon: list[tuple[float, float]] = Field(description="Corners as fractions of the picture")
    is_restricted: bool
    is_active: bool
    status: ZoneStatus


class MatchSide(BaseModel):
    """One of the two tracks of a match."""

    person_id: int
    camera_name: str
    track_id: int
    entered_at: datetime
    exited_at: datetime
    snapshot_url: str | None


class MatchOut(BaseModel):
    """Two tracks that may be the same person. This is a suggestion, not a proven identity."""

    id: int
    run_id: uuid.UUID
    similarity: float = Field(
        description="Confidence score from 0 to 1: how alike they look. Not a probability"
    )
    threshold: float = Field(description="The lowest similarity accepted when this was matched")
    travel_seconds: float
    departed: MatchSide = Field(description="The track on the first camera")
    arrived: MatchSide = Field(description="The track on the second camera")


class RouteOut(Schema):
    from_camera: str
    to_camera: str
    min_seconds: float
    max_seconds: float


class MatchingSummary(BaseModel):
    """How the tracks of one run compare with the current settings."""

    run_id: uuid.UUID
    routes: list[RouteOut]
    threshold: float
    min_margin: float
    tracks: int
    tracks_with_appearance: int = Field(description="0 if the run was made without Re-ID")
    pairs: int = Field(description="Pairs of tracks on cameras joined by a route")
    pairs_in_time: int = Field(description="Pairs that also have a possible travel time")
    pairs_alike: int = Field(description="Pairs that also reach the threshold")
    best_similarity: float | None = Field(description="Highest score with a possible travel time")


class SnapshotOut(BaseModel):
    id: int
    path: str = Field(description="Relative to the data folder")
    url: str
    taken_at: datetime


class AlertOut(BaseModel):
    id: int
    triggered_at: datetime
    acknowledged_at: datetime | None
    camera_id: int
    camera_name: str
    zone_id: int
    zone_name: str
    person_id: int
    run_id: uuid.UUID
    track_id: int
    snapshot: SnapshotOut | None


class Stats(BaseModel):
    cameras: int
    persons: int
    tracks: int
    events: int
    entry_exit_records: int
    zone_visits: int
    alerts: int
    unacknowledged_alerts: int
