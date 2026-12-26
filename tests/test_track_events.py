"""Checks the rules that turn tracks into events. Nothing here is saved anywhere."""

from app.analytics.track_events import TrackEvents
from app.database.models import TrackingEventType as T
from app.vision.tracked_person import TrackedPerson


def person(track_id=1, x=0.0):
    return TrackedPerson(track_id, 0.9, (x, 0.0, x + 10.0, 20.0))


def make():
    return TrackEvents(min_frames=3, sample_seconds=1.0, exit_timeout=3.0)


def summary(events):
    return [(event.type, event.person.track_id, event.offset) for event in events]


def test_start_is_saved_after_three_frames_with_the_first_time_and_box():
    tracks = make()
    assert tracks.update(0.0, [person(x=1.0)]) == []
    assert tracks.update(0.2, [person(x=2.0)]) == []
    events = tracks.update(0.4, [person(x=3.0)])
    assert summary(events) == [(T.STARTED, 1, 0.0)]
    assert events[0].person.box[0] == 1.0


def test_position_is_saved_once_per_second():
    tracks = make()
    events = []
    for step in range(16):  # 0.0 to 3.0 seconds
        events += tracks.update(step / 5, [person()])
    assert summary(events) == [
        (T.STARTED, 1, 0.0),
        (T.UPDATED, 1, 1.0),
        (T.UPDATED, 1, 2.0),
        (T.UPDATED, 1, 3.0),
    ]


def test_brief_false_track_is_never_saved():
    tracks = make()
    events = tracks.update(0.0, [person()]) + tracks.update(0.2, [person()])
    events += tracks.update(5.0, []) + tracks.finish()
    assert events == []


def test_hidden_person_does_not_end_but_missing_person_does():
    tracks = make()
    for offset in (0.0, 0.2, 0.4):
        tracks.update(offset, [person()])
    assert tracks.update(3.4, []) == []  # missing for exactly 3 seconds
    assert summary(tracks.update(3.6, [])) == [(T.ENDED, 1, 0.4)]  # time last seen
    assert tracks.finish() == []


def test_finish_ends_open_tracks():
    tracks = make()
    for offset in (0.0, 0.2, 0.4):
        tracks.update(offset, [person(1), person(2)])
    assert summary(tracks.finish()) == [(T.ENDED, 1, 0.4), (T.ENDED, 2, 0.4)]
