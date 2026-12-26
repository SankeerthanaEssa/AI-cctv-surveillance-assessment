"""Turns frame-by-frame tracking into a small number of events worth saving."""

from dataclasses import dataclass

from app.database.models import TrackingEventType
from app.vision.tracked_person import TrackedPerson


@dataclass(frozen=True)
class TrackEvent:
    type: TrackingEventType
    offset: float  # seconds from the start of the video
    person: TrackedPerson


@dataclass
class _Track:
    first: TrackEvent
    last: TrackEvent
    frames: int = 0
    saved_at: float | None = None  # stays None until the track has been confirmed


class TrackEvents:
    """Decides when the tracks of one camera have started, moved and ended."""

    def __init__(self, min_frames: int, sample_seconds: float, exit_timeout: float):
        self._min_frames = min_frames
        self._sample_seconds = sample_seconds
        self._exit_timeout = exit_timeout
        self._tracks: dict[int, _Track] = {}

    def update(self, offset: float, people: list[TrackedPerson]) -> list[TrackEvent]:
        """Take the people seen in one frame and return any new events."""
        events = []
        for person in people:
            seen = TrackEvent(TrackingEventType.UPDATED, offset, person)
            track = self._tracks.setdefault(person.track_id, _Track(first=seen, last=seen))
            track.last = seen
            track.frames += 1
            if track.saved_at is None:
                if track.frames >= self._min_frames:
                    # Report the moment the person first appeared, not the moment
                    # we became sure about them.
                    first = track.first
                    events.append(
                        TrackEvent(TrackingEventType.STARTED, first.offset, first.person)
                    )
                    track.saved_at = first.offset
            elif offset - track.saved_at >= self._sample_seconds:
                events.append(seen)
                track.saved_at = offset

        for track_id, track in list(self._tracks.items()):
            if offset - track.last.offset > self._exit_timeout:
                events += self._end(track_id)
        return events

    @property
    def active(self) -> set[int]:
        """Tracks that have not ended, including people hidden for a moment."""
        return set(self._tracks)

    @property
    def confirmed(self) -> set[int]:
        """Active tracks that have been reported as started."""
        return {key for key, track in self._tracks.items() if track.saved_at is not None}

    def finish(self) -> list[TrackEvent]:
        """End every remaining track, because the video has stopped."""
        return [event for track_id in list(self._tracks) for event in self._end(track_id)]

    def _end(self, track_id: int) -> list[TrackEvent]:
        track = self._tracks.pop(track_id)
        if track.saved_at is None:
            return []  # never confirmed, so nothing was saved about it
        # The track ended when the person was last seen, not when we gave up waiting.
        return [TrackEvent(TrackingEventType.ENDED, track.last.offset, track.last.person)]
