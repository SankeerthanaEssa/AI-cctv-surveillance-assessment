"""Checks the zone geometry and the entry/exit rules. Nothing here is saved anywhere."""

import json

import pytest

from app.analytics.zones import Zone, ZoneEventType, ZoneMonitor, load_zones
from app.cameras import load_cameras
from app.config import settings
from app.vision.tracked_person import TrackedPerson

IN, OUT = ZoneEventType.ENTERED, ZoneEventType.EXITED
SQUARE = Zone("square", ((0.2, 0.2), (0.8, 0.2), (0.8, 0.8), (0.2, 0.8)))
# An L shape: the top-right quarter is not part of the zone.
L_SHAPE = Zone("l", ((0.0, 0.0), (0.5, 0.0), (0.5, 0.5), (1.0, 0.5), (1.0, 1.0), (0.0, 1.0)))


def person(foot_x, foot_y, track_id=1):
    """A box in a 100x100 picture with its foot-point at the given place."""
    return TrackedPerson(track_id, 0.9, (foot_x - 5, foot_y - 20, foot_x + 5, foot_y))


INSIDE, OUTSIDE = person(50, 50), person(50, 95)


def play(steps, confirmed={1}, monitor=None):
    """Feed one entry per frame at 5 frames per second. None means not visible."""
    monitor = monitor or ZoneMonitor([SQUARE], confirm_frames=3)
    events = []
    for number, step in enumerate(steps):
        people = [] if step is None else [step]
        events += monitor.update(number / 5, people, 100, 100, confirmed)
    return monitor, [(event.type, event.offset) for event in events]


@pytest.mark.parametrize(
    ("x", "y", "expected"),
    [
        (0.5, 0.5, True),
        (0.2, 0.5, True),  # on an edge
        (0.8, 0.8, True),  # on a corner
        (0.199, 0.5, False),
        (0.5, 0.801, False),
        (0.0, 0.0, False),
    ],
)
def test_square_border_belongs_to_the_zone(x, y, expected):
    assert SQUARE.contains(x, y) is expected


def test_dented_shape_and_sloping_edge():
    assert L_SHAPE.contains(0.25, 0.25) and L_SHAPE.contains(0.75, 0.75)
    assert not L_SHAPE.contains(0.75, 0.25)
    triangle = Zone("t", ((0.0, 0.0), (1.0, 0.0), (0.0, 1.0)))
    assert triangle.contains(0.3, 0.7)  # exactly on the slope
    assert not triangle.contains(0.31, 0.7)


def test_foot_point_is_the_bottom_centre_of_the_box():
    assert TrackedPerson(1, 0.9, (10.0, 20.0, 30.0, 80.0)).foot_point == (20.0, 80.0)


def test_only_the_feet_count():
    # The body covers the zone but the feet are below it.
    tall = TrackedPerson(1, 0.9, (40.0, 10.0, 60.0, 95.0))
    assert play([tall] * 10)[1] == []


def test_entry_then_exit_use_the_first_frame_on_the_new_side():
    _, events = play([OUTSIDE] * 5 + [INSIDE] * 10 + [OUTSIDE] * 5)
    assert events == [(IN, 1.0), (OUT, 3.0)]  # 2 seconds inside


def test_repeated_frames_give_one_entry():
    monitor, events = play([INSIDE] * 100)
    assert events == [(IN, 0.0)]
    assert monitor.occupancy() == {"square": 1}


def test_shaking_on_the_border_gives_no_extra_visits():
    assert play([INSIDE] * 5 + [OUTSIDE, OUTSIDE, INSIDE] * 5)[1] == [
        (IN, 0.0)
    ]
    assert play([OUTSIDE, OUTSIDE, INSIDE, INSIDE] * 5)[1] == []


def test_returning_starts_a_second_visit():
    _, events = play([INSIDE] * 5 + [OUTSIDE] * 5 + [INSIDE] * 5)
    assert events == [(IN, 0.0), (OUT, 1.0), (IN, 2.0)]


def test_hidden_person_stays_in_the_zone():
    assert play([INSIDE] * 5 + [None] * 5 + [INSIDE] * 5)[1] == [(IN, 0.0)]


def test_ended_track_leaves_when_last_seen():
    monitor, _ = play([INSIDE] * 6 + [None] * 5)
    assert monitor.end_missing({1}) == []  # still active
    events = monitor.end_missing(set())
    assert [(e.type, e.zone, e.track_id, e.offset) for e in events] == [(OUT, "square", 1, 1.0)]
    assert monitor.end_missing(set()) == []  # reported only once
    assert monitor.occupancy() == {"square": 0}


def test_track_that_ends_just_after_stepping_out_leaves_at_that_step():
    monitor, _ = play([INSIDE] * 5 + [OUTSIDE] * 2)
    assert [e.offset for e in monitor.end_missing(set())] == [1.0]


def test_unconfirmed_track_is_not_reported_until_confirmed():
    monitor, events = play([INSIDE] * 5, confirmed=set())
    assert events == []
    (event,) = monitor.update(1.0, [INSIDE], 100, 100, {1})
    assert (event.type, event.offset) == (IN, 0.0)  # keeps the real entry time


def test_overlapping_zones_and_people_are_independent():
    everything = Zone("all", ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)))
    monitor = ZoneMonitor([SQUARE, everything], confirm_frames=1)
    people = [person(50, 50, 1), person(50, 95, 2)]
    events = monitor.update(0.0, people, 100, 100, {1, 2})
    assert {(e.zone, e.track_id) for e in events} == {("square", 1), ("all", 1), ("all", 2)}
    assert monitor.occupancy() == {"square": 1, "all": 2}


RESTRICTED = Zone("vault", SQUARE.polygon, restricted=True)


def alert_times(steps):
    monitor = ZoneMonitor([RESTRICTED], confirm_frames=3)
    events = []
    for number, step in enumerate(steps):
        people = [] if step is None else [step]
        events += monitor.update(number / 5, people, 100, 100, {1})
    events += monitor.end_missing(set())
    return [event.offset for event in events if event.raises_alert]


@pytest.mark.parametrize(
    ("steps", "expected"),
    [
        ([OUTSIDE] * 5 + [INSIDE] * 5, [1.0]),  # entering
        ([OUTSIDE] * 5 + [INSIDE] * 100, [1.0]),  # staying inside
        ([INSIDE] * 5 + [OUTSIDE] * 5, [0.0]),  # leaving adds nothing
        ([INSIDE] * 5 + [OUTSIDE] * 5 + [INSIDE] * 5, [0.0, 2.0]),  # returning
        ([INSIDE] * 5 + [OUTSIDE] * 2 + [INSIDE] * 5, [0.0]),  # shaking on the border
        ([INSIDE] * 5 + [None] * 5 + [INSIDE] * 5, [0.0]),  # hidden for a moment
        ([OUTSIDE] * 20, []),
    ],
)
def test_alert_is_raised_once_for_each_visit(steps, expected):
    assert alert_times(steps) == expected


def test_ordinary_zone_raises_no_alert():
    monitor = ZoneMonitor([SQUARE], confirm_frames=1)
    (event,) = monitor.update(0.0, [INSIDE], 100, 100, {1})
    assert event.type is IN and not event.raises_alert


def test_intruders_are_only_people_inside_restricted_zones_now():
    free = Zone("free", ((0.0, 0.9), (1.0, 0.9), (1.0, 1.0), (0.0, 1.0)))
    monitor = ZoneMonitor([RESTRICTED, free], confirm_frames=1)
    monitor.update(0.0, [person(50, 50, 1), person(50, 95, 2)], 100, 100, {1, 2})
    assert monitor.intruders() == {1}
    monitor.update(0.2, [person(50, 95, 1), person(50, 95, 2)], 100, 100, {1, 2})
    assert monitor.intruders() == set()


def test_restricted_setting_is_read_from_the_file(tmp_path):
    path = tmp_path / "zones.json"
    path.write_text(
        json.dumps(
            {
                "cam1": [
                    {"name": "a", "polygon": GOOD, "restricted": True},
                    {"name": "b", "polygon": GOOD, "restricted": False},
                    {"name": "c", "polygon": GOOD},
                ]
            }
        )
    )
    assert [zone.restricted for zone in load_zones(path, ["cam1"])["cam1"]] == [True, False, False]


def test_project_zone_file_has_zones_for_every_camera():
    cameras = [camera.name for camera in load_cameras(settings.config_dir / "cameras.json")]
    zones = load_zones(settings.config_dir / "zones.json", cameras)
    assert all(zones[camera] for camera in cameras)


def test_missing_zone_file_means_no_zones(tmp_path):
    assert load_zones(tmp_path / "none.json", ["cam1"]) == {}


GOOD = [[0, 0], [1, 0], [1, 1]]


@pytest.mark.parametrize(
    "content",
    [
        "not json",
        "[]",
        json.dumps({"cam9": [{"name": "a", "polygon": GOOD}]}),  # unknown camera
        json.dumps({"cam1": [{"name": "a"}]}),
        json.dumps({"cam1": [{"name": "", "polygon": GOOD}]}),
        json.dumps({"cam1": [{"name": "a", "polygon": GOOD[:2]}]}),
        json.dumps({"cam1": [{"name": "a", "polygon": [[0, 0], [640, 0], [640, 360]]}]}),
        json.dumps({"cam1": [{"name": "a", "polygon": [[0, 0], [0.5, 0.5], [1, 1]]}]}),
        json.dumps({"cam1": [{"name": "a", "polygon": GOOD, "restricted": "no"}]}),
        json.dumps({"cam1": [{"name": "a", "polygon": GOOD}, {"name": "a", "polygon": GOOD}]}),
    ],
)
def test_bad_zone_files_are_rejected(tmp_path, content):
    path = tmp_path / "zones.json"
    path.write_text(content)
    with pytest.raises(ValueError):
        load_zones(path, ["cam1"])
