"""Tests of cross-camera matching.

What these tests show: the rules work, results are saved and served, and the sample
videos (which show different people) give no match.

What they do NOT show: how accurate matching is on real cameras. That needs videos in
which the same people walk past two cameras, with the true identities written down.
"""

import json
from datetime import datetime, timedelta, timezone

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.analytics.matching import CameraRoute, Track, find_matches, load_routes, similarity
from app.api import routes as api_routes
from app.cameras import CameraConfig
from app.config import settings
from app.database.models import Person, PersonMatch
from app.database.queries import appearances_of_run
from app.main import app
from app.matching import configured_routes, match_run
from app.vision.appearance import MODEL_NAME, AppearanceModel
from tests.conftest import VIDEOS, needs_real_inputs, sample_cameras, temporary_sessions

START = datetime(2026, 1, 1, tzinfo=timezone.utc)
ROUTE = CameraRoute("a", "b", min_seconds=5, max_seconds=60)


# --- The rules. These use made-up numbers instead of people. ---


def track(person_id, camera, start, end, angle=0.0):
    """The similarity of two tracks is the cosine of the angle between them."""
    turn = np.radians(angle)
    return Track(
        person_id,
        camera,
        START + timedelta(seconds=start),
        START + timedelta(seconds=end),
        np.array([np.cos(turn), np.sin(turn)]),
    )


def matched(tracks, routes=(ROUTE,), threshold=0.7, margin=0.05):
    result = find_matches(tracks, list(routes), threshold, margin)
    return [(pair.earlier.person_id, pair.later.person_id) for pair in result.matches]


def test_similar_tracks_with_a_possible_travel_time_match():
    result = find_matches([track(1, "a", 0, 10), track(2, "b", 20, 30, 20)], [ROUTE], 0.7, 0.05)
    (pair,) = result.matches
    assert (pair.earlier.person_id, pair.later.person_id) == (1, 2)
    assert pair.similarity == pytest.approx(np.cos(np.radians(20)))


@pytest.mark.parametrize(
    ("entered", "expected"), [(14.9, []), (15, [(1, 2)]), (70, [(1, 2)]), (70.1, []), (5, [])]
)
def test_travel_time_limits(entered, expected):
    assert matched([track(1, "a", 0, 10), track(2, "b", entered, 100)]) == expected


def test_camera_order_is_respected():
    tracks = [track(1, "b", 0, 10), track(2, "a", 20, 30)]
    assert matched(tracks) == []
    assert matched(tracks, [CameraRoute("b", "a", 5, 60)]) == [(1, 2)]
    assert matched(tracks, []) == []


def test_tracks_on_one_camera_are_not_compared():
    assert matched([track(1, "a", 0, 10), track(2, "a", 20, 30)]) == []


def test_threshold():
    tracks = [track(1, "a", 0, 10), track(2, "b", 20, 30, 60)]  # similarity 0.5
    assert matched(tracks, threshold=0.7) == []
    assert matched(tracks, threshold=0.49) == [(1, 2)]


def test_most_similar_pairs_win_and_nobody_is_used_twice():
    tracks = [
        track(1, "a", 0, 10, 0),
        track(2, "a", 0, 10, 40),
        track(3, "b", 20, 30, 5),
        track(4, "b", 20, 30, 42),
    ]
    assert sorted(matched(tracks)) == [(1, 3), (2, 4)]
    assert matched(tracks[:1] + tracks[2:]) == [(1, 3)]


def test_two_people_who_look_alike_at_the_same_time_are_not_guessed():
    alike = [track(1, "a", 0, 10), track(2, "b", 20, 30, 3), track(3, "b", 25, 35, 6)]
    assert matched(alike) == []
    assert matched(alike, margin=0) == [(1, 2)]
    # The same holds for two lookalikes on the first camera.
    assert matched([track(1, "a", 0, 10), track(2, "a", 5, 12, 3), track(3, "b", 20, 30)]) == []


def test_later_track_of_the_same_look_is_no_rival():
    """Not in view together, so it can be the same person who was lost and found again."""
    assert matched([track(1, "a", 0, 10), track(2, "b", 20, 30, 3), track(3, "b", 40, 50, 6)]) == [
        (1, 2)
    ]


def test_no_tracks():
    result = find_matches([], [ROUTE], 0.7, 0.05)
    assert (result.pairs, result.in_time, result.matches) == (0, [], [])


def test_similarity_stays_between_0_and_1():
    one = np.array([1.0, 0.0])
    assert similarity(one, -one) == 0
    assert similarity(one * 1.0001, one) == 1


def test_routes_in_the_project_are_valid():
    assert configured_routes()


@pytest.mark.parametrize(
    "change",
    [
        {"to": "cam9"},
        {"to": "cam1"},
        {"min_seconds": -1},
        {"min_seconds": 20},
        {"max_seconds": "soon"},
        {"max_seconds": float("inf")},
    ],
)
def test_bad_routes_are_explained(tmp_path, change):
    path = tmp_path / "routes.json"
    good = {"from": "cam1", "to": "cam2", "min_seconds": 2, "max_seconds": 10}
    path.write_text(json.dumps([good]))
    assert load_routes(path, ["cam1", "cam2"]) == [CameraRoute("cam1", "cam2", 2, 10)]
    path.write_text(json.dumps([good | change]))
    with pytest.raises(ValueError, match="routes"):
        load_routes(path, ["cam1", "cam2"])


def test_missing_model_is_explained(tmp_path):
    with pytest.raises(FileNotFoundError, match=MODEL_NAME):
        AppearanceModel(tmp_path)


# --- The real models, on the real videos ---

needs_reid = pytest.mark.skipif(
    not (settings.models_dir / f"{MODEL_NAME}.bin").exists(),
    reason="needs the Re-ID model: python -m scripts.download_models",
)


@pytest.fixture(scope="module")
def appearance_model():
    return AppearanceModel(settings.models_dir)


@needs_real_inputs
@needs_reid
def test_different_people_in_the_sample_videos_do_not_match(
    detector, appearance_model, tmp_path
):
    """The two videos show different people, so any match would be wrong."""
    from app.pipeline import Run, run_pipeline

    cameras, _ = sample_cameras("cam1", "cam2")
    with temporary_sessions() as sessions:
        run = Run(data_dir=tmp_path)
        run_pipeline(
            cameras, detector, sessions, run, max_seconds=8, appearance_model=appearance_model
        )
        with sessions.begin() as session:
            rows = appearances_of_run(session, run.id)
            tracks = {"cam1": [], "cam2": []}
            for row in rows:
                if row.embedding is not None:
                    assert len(row.embedding) == 256
                    assert np.linalg.norm(row.embedding) == pytest.approx(1, abs=1e-3)
                    tracks[row.camera_name].append(np.array(row.embedding))
            assert len(tracks["cam1"]) == 5 and len(tracks["cam2"]) >= 5
            # Compare every pair, even those that the travel time already rules out.
            scores = [similarity(one, two) for one in tracks["cam1"] for two in tracks["cam2"]]
            assert max(scores) < settings.reid_similarity_threshold

            assert match_run(session, run.id, configured_routes()).matches == []
            assert session.scalar(select(func.count()).select_from(PersonMatch)) == 0


@pytest.fixture(scope="module")
def replayed(detector, appearance_model, tmp_path_factory):
    """The first 3 seconds of cam1 as one camera, and a darker, later copy as another.

    Both show the same recording, so the same five people really are in both. This is an
    easy case that checks the whole chain. It says nothing about accuracy between two
    real cameras, where the angle, light and pose differ.
    """
    from app.pipeline import Run, run_pipeline

    folder = tmp_path_factory.mktemp("replayed")
    video = cv2.VideoCapture(str(VIDEOS[0]))
    fps = video.get(cv2.CAP_PROP_FPS)
    pictures = [video.read()[1] for _ in range(round(3 * fps))]
    video.release()
    height, width = pictures[0].shape[:2]
    empty = [np.zeros_like(pictures[0])] * round(7 * fps)
    darker = [cv2.convertScaleAbs(picture, alpha=0.7) for picture in pictures]
    for name, content in (("first", pictures), ("second", empty + darker)):
        writer = cv2.VideoWriter(
            str(folder / f"{name}.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), fps, (width, height)
        )
        for picture in content:
            writer.write(picture)
        writer.release()

    cameras = [CameraConfig(name, str(folder / f"{name}.mp4")) for name in ("first", "second")]
    with temporary_sessions() as sessions:
        run = Run(data_dir=folder)
        run_pipeline(cameras, detector, sessions, run, appearance_model=appearance_model)
        with sessions.begin() as session:
            match_run(session, run.id, [CameraRoute("first", "second", 2, 60)])
        yield sessions, run


@needs_real_inputs
@needs_reid
def test_same_recording_on_two_cameras_matches_the_right_people(replayed):
    sessions, run = replayed
    with sessions() as session:
        matches = session.scalars(select(PersonMatch)).all()
        assert len(matches) == 5
        assert session.scalar(select(func.count()).select_from(Person)) == 10  # nobody is merged

        # In both copies a person stands in the same place, which shows who is who.
        from app.database.models import TrackingEvent
        from app.database.models import TrackingEventType as T

        place = {
            event.person_id: (event.x1 + event.x2) / 2
            for event in session.scalars(
                select(TrackingEvent).where(TrackingEvent.event_type == T.STARTED)
            )
        }
        for match in matches:
            assert place[match.from_person_id] == pytest.approx(place[match.to_person_id], abs=25)
            assert match.threshold == settings.reid_similarity_threshold <= match.similarity <= 1


@needs_real_inputs
@needs_reid
def test_matching_again_replaces_the_matches(replayed):
    sessions, run = replayed
    with sessions() as session:
        for routes, expected in (
            ([CameraRoute("first", "second", 2, 60)], 5),
            ([CameraRoute("first", "second", 30, 60)], 0),  # too far for this travel time
            ([CameraRoute("second", "first", 0, 60)], 0),  # wrong order
        ):
            match_run(session, run.id, routes)
            session.flush()
            assert session.scalar(select(func.count()).select_from(PersonMatch)) == expected
        session.rollback()


@needs_real_inputs
@needs_reid
def test_matches_in_the_api(replayed, monkeypatch):
    sessions, run = replayed

    def session():
        with sessions() as current:
            yield current

    monkeypatch.setitem(app.dependency_overrides, api_routes.get_session, session)
    monkeypatch.setattr(api_routes, "settings", settings.__class__(data_dir=run.data_dir))
    monkeypatch.setattr(
        api_routes, "configured_routes", lambda: [CameraRoute("first", "second", 2, 60)]
    )
    client = TestClient(app)

    page = client.get("/api/matches", params={"run_id": str(run.id), "limit": 3}).json()
    assert (page["total"], len(page["items"])) == (5, 3)
    scores = [item["similarity"] for item in page["items"]]
    assert scores == sorted(scores, reverse=True)
    for item in page["items"]:
        assert item["run_id"] == str(run.id)
        assert (item["departed"]["camera_name"], item["arrived"]["camera_name"]) == (
            "first",
            "second",
        )
        assert 2 <= item["travel_seconds"] <= 60
        for side in (item["departed"], item["arrived"]):
            assert client.get(side["snapshot_url"]).headers["content-type"] == "image/jpeg"

    person = page["items"][0]["arrived"]["person_id"]
    own = client.get("/api/matches", params={"person_id": person}).json()
    assert own["items"] == page["items"][:1]
    other = "00000000-0000-0000-0000-000000000000"
    assert client.get("/api/matches", params={"run_id": other}).json()["total"] == 0

    summary = client.get("/api/matches/summary", params={"run_id": str(run.id)}).json()
    assert (summary["tracks"], summary["tracks_with_appearance"]) == (10, 10)
    assert summary["pairs"] == summary["pairs_in_time"] == 25
    assert summary["pairs_alike"] >= 5
    assert summary["best_similarity"] == pytest.approx(scores[0])
    empty = client.get("/api/matches/summary", params={"run_id": other}).json()
    assert (empty["tracks"], empty["pairs"], empty["best_similarity"]) == (0, 0, None)
