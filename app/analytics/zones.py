"""Works out who is inside which zone, and when they entered and left.

A zone is a fixed shape on the picture. It only marks the same piece of floor while
the camera stays still, so zone results from a moving camera are not reliable.
"""

import enum
import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from app.vision.tracked_person import TrackedPerson

Point = tuple[float, float]


@dataclass(frozen=True)
class Zone:
    name: str
    polygon: tuple[Point, ...]  # corners as fractions of the picture, from 0 to 1
    restricted: bool = False

    def contains(self, x: float, y: float) -> bool:
        """Is this point inside the zone? A point on the border counts as inside."""
        corners = np.array(self.polygon, dtype=np.float32)
        # The result is the distance to the border, negative when outside. The tiny
        # allowance absorbs rounding for points exactly on the border.
        return cv2.pointPolygonTest(corners, (x, y), measureDist=True) >= -1e-6


def _body_crosses(zone: Zone, person: TrackedPerson, width: int, height: int) -> bool:
    """Is any part of the body's middle line, from head to above the feet, inside the zone?"""
    x, bottom = person.foot_point
    top = person.box[1]
    heights = (top + (bottom - top) * part / 10 for part in range(10))
    return any(zone.contains(x / width, y / height) for y in heights)


def _read_zone(item: dict) -> Zone:
    name, polygon, restricted = item["name"], item["polygon"], item.get("restricted", False)
    if not isinstance(name, str) or not 1 <= len(name) <= 100:
        raise ValueError("a zone name must have 1 to 100 characters")
    if not isinstance(restricted, bool):
        raise ValueError(f"zone '{name}': restricted must be true or false")
    corners = tuple((float(x), float(y)) for x, y in polygon)
    if len(corners) < 3:
        raise ValueError(f"zone '{name}' needs at least 3 corners")
    if not all(0 <= value <= 1 for corner in corners for value in corner):
        raise ValueError(f"zone '{name}': corners must be fractions from 0 to 1, not pixels")
    if cv2.contourArea(np.array(corners, dtype=np.float32)) < 1e-6:
        raise ValueError(f"zone '{name}' has no area")
    return Zone(name, corners, restricted)


def read_zones(items: list[dict]) -> list[Zone]:
    """Check the zones of one camera. Raises a ValueError that explains any mistake."""
    zones = [_read_zone(item) for item in items]
    if len({zone.name for zone in zones}) != len(zones):
        raise ValueError("two zones have the same name")
    return zones


def load_zones(path: Path, camera_names: list[str]) -> dict[str, list[Zone]]:
    """Read the zones of each camera. Without a file there are simply no zones."""
    if not path.exists():
        return {}
    try:
        zones = {
            camera: [_read_zone(item) for item in items]
            for camera, items in json.loads(path.read_text(encoding="utf-8-sig")).items()
        }
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise ValueError(f"Cannot read zones from {path}: {error!r}") from error
    if unknown := set(zones) - set(camera_names):
        raise ValueError(f"{path} has zones for unknown cameras: {', '.join(sorted(unknown))}")
    for camera, items in zones.items():
        if len({zone.name for zone in items}) != len(items):
            raise ValueError(f"{path}: two zones of {camera} have the same name")
    return zones


class ZoneEventType(enum.Enum):
    ENTERED = "zone entries"
    EXITED = "zone exits"


@dataclass(frozen=True)
class ZoneEvent:
    type: ZoneEventType
    zone: str
    track_id: int
    offset: float  # seconds from the start of the video
    # True only for an entry to a restricted zone, so each visit raises one alert:
    # staying inside creates no new entry, and leaving and returning does.
    raises_alert: bool = False


@dataclass
class _Presence:
    """Whether one track is inside one zone."""

    inside: bool = False
    # A possible change that is waiting to be confirmed by more frames.
    changed_at: float | None = None
    changed_frames: int = 0


@dataclass(frozen=True)
class ZoneCheck:
    """Helps to notice a zone that was not drawn on the floor. It never raises alerts."""

    zone: str
    entered: int  # tracks that visited the zone
    passed_in_front: int  # tracks whose body crossed it in the picture, but never their feet

    @property
    def looks_misplaced(self) -> bool:
        return self.passed_in_front > 0 and self.entered == 0


class ZoneMonitor:
    """Follows the tracks of one camera in and out of its zones."""

    def __init__(self, zones: list[Zone], confirm_frames: int):
        self.zones = zones
        self._confirm_frames = confirm_frames
        self._tracks: dict[int, dict[str, _Presence]] = {}
        self._last_seen: dict[int, float] = {}
        # Only for checks(): frames in which a body crossed the zone, and whose feet did.
        self._body_frames: dict[str, Counter[int]] = {zone.name: Counter() for zone in zones}
        self._feet_inside: dict[str, set[int]] = {zone.name: set() for zone in zones}
        self._entered: dict[str, set[int]] = {zone.name: set() for zone in zones}

    def update(
        self, offset: float, people: list[TrackedPerson], width: int, height: int, confirmed: set[int]
    ) -> list[ZoneEvent]:
        """Take the people seen in one frame and return any entries and exits.

        A change counts only after several frames in a row, so a box that shakes on
        the border does not create many visits. The time saved is the first of those
        frames. Tracks that are not confirmed yet are followed but not reported.
        """
        events = []
        for person in people:
            self._last_seen[person.track_id] = offset
            x, y = person.foot_point
            presences = self._tracks.setdefault(person.track_id, {})
            for zone in self.zones:
                presence = presences.setdefault(zone.name, _Presence())
                inside = zone.contains(x / width, y / height)
                if inside:
                    self._feet_inside[zone.name].add(person.track_id)
                elif _body_crosses(zone, person, width, height):
                    self._body_frames[zone.name][person.track_id] += 1
                if inside == presence.inside:
                    presence.changed_at, presence.changed_frames = None, 0
                    continue
                if presence.changed_at is None:
                    presence.changed_at = offset
                presence.changed_frames += 1
                if presence.changed_frames >= self._confirm_frames and person.track_id in confirmed:
                    kind = ZoneEventType.ENTERED if inside else ZoneEventType.EXITED
                    if inside:
                        self._entered[zone.name].add(person.track_id)
                    events.append(
                        ZoneEvent(
                            kind,
                            zone.name,
                            person.track_id,
                            presence.changed_at,
                            raises_alert=inside and zone.restricted,
                        )
                    )
                    presences[zone.name] = _Presence(inside=inside)
        return events

    def end_missing(self, active: set[int]) -> list[ZoneEvent]:
        """Close the visits of tracks that have ended (are no longer active)."""
        events = []
        for track_id in set(self._tracks) - active:
            last_seen = self._last_seen.pop(track_id)
            for zone, presence in self._tracks.pop(track_id).items():
                if presence.inside:
                    # They left when first seen outside, or else when last seen at all.
                    left = last_seen if presence.changed_at is None else presence.changed_at
                    events.append(ZoneEvent(ZoneEventType.EXITED, zone, track_id, left))
        return events

    def checks(self) -> list[ZoneCheck]:
        """For each zone, how many tracks entered it and how many only passed in front."""
        return [
            ZoneCheck(
                zone.name,
                entered=len(self._entered[zone.name]),
                passed_in_front=sum(
                    frames >= self._confirm_frames and track_id not in self._feet_inside[zone.name]
                    for track_id, frames in self._body_frames[zone.name].items()
                ),
            )
            for zone in self.zones
        ]

    def intruders(self) -> set[int]:
        """Tracks that are inside a restricted zone now."""
        restricted = [zone.name for zone in self.zones if zone.restricted]
        return {
            track_id
            for track_id, presences in self._tracks.items()
            if any(name in presences and presences[name].inside for name in restricted)
        }

    def occupancy(self) -> dict[str, int]:
        """How many tracks are inside each zone now."""
        return {
            zone.name: sum(
                zone.name in presences and presences[zone.name].inside
                for presences in self._tracks.values()
            )
            for zone in self.zones
        }
