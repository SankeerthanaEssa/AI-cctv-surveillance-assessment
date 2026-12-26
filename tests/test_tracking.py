"""Do track IDs stay with the same person, and do only feet in a zone raise alerts?

The first part uses simple coloured boxes. The second part runs the real pipeline on the
three sample videos and compares cam2 with labels made by hand: cam2_people.json says
where each of its 12 people is, five times a second. The numbers in it are not names.
"""

import json
from collections import defaultdict
from pathlib import Path

import numpy as np
import pytest
from sqlalchemy import select
from ultralytics.engine.results import Boxes

from app import pipeline
from app.analytics.zones import Zone as DrawnZone
from app.analytics.zones import ZoneCheck, ZoneMonitor
from app.config import settings
from app.database.models import Camera, RestrictedAreaAlert, Zone, ZoneVisit
from app.pipeline import Run, run_pipeline
from app.vision.appearance import MODEL_NAME, AppearanceModel
from app.vision.tracked_person import TrackedPerson
from app.vision.tracker import PersonTracker
from tests.conftest import needs_real_inputs, sample_cameras, temporary_sessions

RED, BLUE, GREY = (0, 0, 250), (250, 0, 0), (120, 120, 120)
SIZE = (100, 400)


class ColourModel:
    """Stands in for the Re-ID model: people look alike if their colour is alike."""

    def embed(self, image, box):
        x1, y1, x2, y2 = (int(value) for value in box)
        colour = image[y1:y2, x1:x2].reshape(-1, 3).mean(axis=0) + 1
        return colour / np.linalg.norm(colour)


def follow(frames, model):
    """Track people given as (left side, colour). Returns the track IDs of each colour."""
    tracker = PersonTracker(0.4, 0.1, lost_frames=14, appearance_model=model)
    ids = defaultdict(list)
    for people in frames:
        image = np.full((*SIZE, 3), 255, np.uint8)
        rows = []
        for left, colour in people:
            image[10:90, left : left + 30] = colour
            rows.append([left, 10, left + 30, 90, 0.9, 0])
        found = tracker.update(
            Boxes(np.array(rows, dtype=np.float32).reshape(-1, 6), SIZE), image
        )
        for left, colour in people:
            for person in found:
                if abs(person.box[0] - left) < 8:
                    ids[colour].append(person.track_id)
    return ids


# Two people walk towards each other, almost meet, and both turn back. Judged by movement
# alone, they seem to have walked past each other.
APART = [[(164 - 10 * i, RED), (176 + 10 * i, BLUE)] for i in range(7)]
TURN_BACK = APART[::-1] + APART[1:]


def test_id_switch_is_prevented_by_appearance():
    without = follow(TURN_BACK, None)
    assert set(without[RED]) & set(without[BLUE]), "this case must be hard for ByteTrack"
    ids = follow(TURN_BACK, ColourModel())
    assert len(set(ids[RED])) == len(set(ids[BLUE])) == 1
    assert set(ids[RED]) != set(ids[BLUE])


def test_someone_else_does_not_take_over_the_id_of_a_hidden_person():
    frames = [[(100, RED)]] * 5 + [[]] * 3 + [[(100, BLUE)]] * 5
    without = follow(frames, None)
    assert set(without[RED]) == set(without[BLUE])
    ids = follow(frames, ColourModel())
    assert not set(ids[RED]) & set(ids[BLUE])


def test_hidden_person_is_recognised_after_moving():
    frames = [[(100, RED)]] * 5 + [[]] * 5 + [[(150, RED)]] * 5
    assert len(set(follow(frames, None)[RED])) == 2
    assert len(set(follow(frames, ColourModel())[RED])) == 1


def test_change_of_light_does_not_break_a_track():
    """cam1 turns black and white: everyone looks different, but nobody else is near."""
    frames = [[(100, RED)]] * 5 + [[(100, BLUE)]] * 5
    ids = follow(frames, ColourModel())
    assert len(set(ids[RED] + ids[BLUE])) == 1


def test_people_too_small_to_judge_are_followed_by_position():
    class Unsure:
        def embed(self, image, box):
            return None

    assert len(set(follow([[(100 + 3 * i, GREY)] for i in range(8)], Unsure())[GREY])) == 1


def test_empty_pictures():
    assert follow([[], [], [(100, RED)], [(100, RED)], []], ColourModel())[RED]


# --- Noticing a zone that is not on the floor ---

WALL = DrawnZone("wall", ((0.3, 0.1), (0.7, 0.1), (0.7, 0.5), (0.3, 0.5)), True)


def check(monitor, foot_y, frames=5, track_id=1):
    person = TrackedPerson(track_id, 0.9, (40, foot_y - 60, 60, foot_y))
    events = []
    for number in range(frames):
        events += monitor.update(number / 5, [person], 100, 100, {track_id})
    return events


def test_passing_in_front_is_counted_but_is_not_an_entry():
    monitor = ZoneMonitor([WALL], confirm_frames=3)
    assert check(monitor, foot_y=90) == []
    assert monitor.intruders() == set()
    assert monitor.checks() == [ZoneCheck("wall", entered=0, passed_in_front=1)]
    assert monitor.checks()[0].looks_misplaced


def test_real_entry_is_not_called_misplaced():
    monitor = ZoneMonitor([WALL], confirm_frames=3)
    (event,) = check(monitor, foot_y=45)
    assert event.raises_alert
    check(monitor, foot_y=90, track_id=2)
    assert monitor.checks() == [ZoneCheck("wall", entered=1, passed_in_front=1)]
    assert not monitor.checks()[0].looks_misplaced


def test_brief_or_distant_passing_is_not_counted():
    monitor = ZoneMonitor([WALL], confirm_frames=3)
    check(monitor, foot_y=90, frames=2)
    far = TrackedPerson(3, 0.9, (0, 30, 20, 90))
    for number in range(5):
        monitor.update(number, [far], 100, 100, {3})
    assert monitor.checks() == [ZoneCheck("wall", entered=0, passed_in_front=0)]


# --- The real videos ---

needs_everything = pytest.mark.skipif(
    not (
        (settings.models_dir / f"{MODEL_NAME}.xml").exists()
        and (settings.data_dir / "warehouse.mp4").exists()
    ),
    reason="needs the Re-ID model and data/warehouse.mp4",
)
LABELS = {
    int(frame): people
    for frame, people in json.loads(
        (Path(__file__).parent / "cam2_people.json").read_text()
    ).items()
}
# The zone that a user drew on the back wall, and one on the floor below it.
CAM2_ZONES = [
    DrawnZone(
        "wall",
        ((0.7048, 0.4161), (0.8326, 0.3898), (0.8456, 0.7164), (0.7243, 0.762), (0.7002, 0.453)),
        True,
    ),
    DrawnZone("floor", ((0.70, 0.77), (0.85, 0.73), (0.92, 0.92), (0.70, 0.95)), True),
    DrawnZone("free floor", ((0.70, 0.77), (0.85, 0.73), (0.92, 0.92), (0.70, 0.95)), False),
]


@pytest.fixture(scope="module")
def results(detector, tmp_path_factory):
    """One run of the real pipeline, which also records what ByteTrack alone would do."""
    trackers = []

    class Recorder(PersonTracker):
        def __init__(self, *args, **options):
            super().__init__(*args, **options)
            self.plain = PersonTracker(*args, lost_frames=options["lost_frames"])
            self.frames, self.plain_frames = [], []
            trackers.append(self)

        def update(self, detections, image):
            self.plain_frames.append(self.plain.update(detections, image))
            self.frames.append(super().update(detections, image))
            return self.frames[-1]

    names = ["cam1", "cam2", "warehouse"]
    cameras, _ = sample_cameras(*names)
    with pytest.MonkeyPatch.context() as patch, temporary_sessions() as sessions:
        patch.setattr(pipeline, "PersonTracker", Recorder)
        run = run_pipeline(
            cameras,
            detector,
            sessions,
            Run(data_dir=tmp_path_factory.mktemp("tracking")),
            zones={"cam2": CAM2_ZONES},
            appearance_model=AppearanceModel(settings.models_dir),
        )
        yield dict(zip(names, trackers)), run, sessions


def overlap(a, b):
    width = min(a[2], b[2]) - max(a[0], b[0])
    height = min(a[3], b[3]) - max(a[1], b[1])
    if width <= 0 or height <= 0:
        return 0
    both = width * height
    return both / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - both)


def saved_tracks(frames):
    counts = defaultdict(int)
    for people in frames:
        for person in people:
            counts[person.track_id] += 1
    return {key: count for key, count in counts.items() if count >= settings.min_track_frames}


def id_switches(frames):
    """How often a track ID in cam2 moves from one labelled person to another."""
    followed = defaultdict(list)
    for number, people in enumerate(frames):
        for name, box in LABELS.get(number * 5, {}).items():
            best = max(people, key=lambda person: overlap(person.box, box), default=None)
            if best is not None and overlap(best.box, box) >= 0.5:
                followed[best.track_id].append(name)
    return sum(a != b for names in followed.values() for a, b in zip(names, names[1:]))


@needs_real_inputs
@needs_everything
def test_cam2_has_far_fewer_id_switches(results):
    cam2 = results[0]["cam2"]
    before, after = id_switches(cam2.plain_frames), id_switches(cam2.frames)
    print(f"ID switches in cam2: {before} with ByteTrack alone, {after} now")
    assert before >= 10
    assert after <= 4  # 2 when this was written; not 0, see "Known limitations"
    assert len(saved_tracks(cam2.frames)) <= len(saved_tracks(cam2.plain_frames))


@needs_real_inputs
@needs_everything
def test_easy_videos_keep_one_id_per_person(results):
    trackers = results[0]
    # cam1: five people, visible all the time, while the picture turns black and white.
    assert set(saved_tracks(trackers["cam1"].frames).values()) == {len(trackers["cam1"].frames)}
    assert len(saved_tracks(trackers["cam1"].frames)) == 5
    # warehouse: three people. ByteTrack alone gives one of them a second ID.
    assert len(saved_tracks(trackers["warehouse"].frames)) == 3


@needs_real_inputs
@needs_everything
def test_only_feet_on_the_floor_raise_alerts(results):
    _, run, sessions = results
    checks = {item.zone: item for item in run.zone_checks["cam2"]}
    assert checks["wall"].looks_misplaced and checks["wall"].passed_in_front >= 4
    assert not checks["floor"].looks_misplaced and checks["floor"].entered >= 3
    with sessions() as session:
        saved = defaultdict(lambda: [0, 0])
        query = (
            select(Zone.name, RestrictedAreaAlert.id)
            .select_from(ZoneVisit)
            .join(Zone)
            .join(Camera)
            .outerjoin(RestrictedAreaAlert, RestrictedAreaAlert.zone_visit_id == ZoneVisit.id)
            .where(Camera.name == "cam2")
        )
        for name, alert in session.execute(query):
            saved[name][0] += 1
            saved[name][1] += alert is not None
    print("zones in cam2 [visits, alerts]:", dict(saved), run.zone_checks["cam2"])
    assert "wall" not in saved
    visits, alerts = saved["floor"]
    assert visits == alerts >= 3  # one alert for each visit
    assert saved["free floor"] == [visits, 0]
