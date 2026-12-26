"""Decides which tracks on different cameras could be the same person.

A match needs all of these:
1. Route: config/camera_routes.json allows walking from the first camera to the second.
2. Time: the person appeared on the second camera after a possible travel time.
3. Appearance: their embeddings are at least as similar as the threshold.
4. No rival: nobody else who was in view at the same time looks almost as similar.
5. One to one: a track has at most one next track and one previous track.

This only needs NumPy, not the Re-ID model.
"""

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np


@dataclass(frozen=True)
class CameraRoute:
    """People can walk from one camera to another in this time."""

    from_camera: str
    to_camera: str
    min_seconds: float  # the fastest possible walk
    max_seconds: float


def load_routes(path: Path, camera_names: list[str]) -> list[CameraRoute]:
    """Read config/camera_routes.json."""
    try:
        routes = [
            CameraRoute(
                item["from"], item["to"], float(item["min_seconds"]), float(item["max_seconds"])
            )
            for item in json.loads(path.read_text(encoding="utf-8-sig"))
        ]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ValueError(f"Cannot read camera routes {path}: {error!r}") from error
    for route in routes:
        if not {route.from_camera, route.to_camera} <= set(camera_names):
            raise ValueError(f"{path} has an unknown camera: {route}")
        if route.from_camera == route.to_camera:
            raise ValueError(f"{path}: a route needs two different cameras: {route}")
        if not 0 <= route.min_seconds <= route.max_seconds < float("inf"):
            raise ValueError(f"{path}: needs 0 <= min_seconds <= max_seconds: {route}")
    if len({(route.from_camera, route.to_camera) for route in routes}) != len(routes):
        raise ValueError(f"{path} lists the same route twice")
    return routes


@dataclass(frozen=True, eq=False)
class Track:
    """One finished track with its average appearance."""

    person_id: int
    camera: str
    entered_at: datetime
    exited_at: datetime
    embedding: np.ndarray  # length 1

    def in_view_with(self, other: "Track") -> bool:
        """Two tracks in view at the same moment on one camera are two people."""
        return (
            self is not other
            and self.camera == other.camera
            and self.entered_at <= other.exited_at
            and other.entered_at <= self.exited_at
        )


@dataclass(frozen=True)
class Pair:
    earlier: Track
    later: Track
    similarity: float  # 0 to 1


@dataclass(frozen=True)
class MatchResult:
    pairs: int  # pairs of tracks on cameras joined by a route
    in_time: list[Pair]  # those with a possible travel time
    alike: list[Pair]  # those that also reach the threshold
    matches: list[Pair]


def similarity(first: np.ndarray, second: np.ndarray) -> float:
    """Cosine similarity, limited to the range 0 to 1."""
    return min(1.0, max(0.0, float(first @ second)))


def find_matches(
    tracks: list[Track], routes: list[CameraRoute], threshold: float, min_margin: float
) -> MatchResult:
    pairs = 0
    in_time = []
    for route in routes:
        for earlier in tracks:
            for later in tracks:
                if (earlier.camera, later.camera) != (route.from_camera, route.to_camera):
                    continue
                pairs += 1
                travel = (later.entered_at - earlier.exited_at).total_seconds()
                if route.min_seconds <= travel <= route.max_seconds:
                    score = similarity(earlier.embedding, later.embedding)
                    in_time.append(Pair(earlier, later, score))

    in_time.sort(key=lambda pair: (-pair.similarity, pair.earlier.person_id, pair.later.person_id))
    alike = [pair for pair in in_time if pair.similarity >= threshold]

    matches: list[Pair] = []
    left: set[int] = set()  # persons who already have a next track
    arrived: set[int] = set()  # persons who already have a previous track
    for pair in alike:  # the most similar pairs choose first
        if pair.earlier.person_id in left or pair.later.person_id in arrived:
            continue
        if _has_rival(pair, in_time, min_margin):
            continue
        matches.append(pair)
        left.add(pair.earlier.person_id)
        arrived.add(pair.later.person_id)
    return MatchResult(pairs, in_time, alike, matches)


def _has_rival(pair: Pair, others: list[Pair], min_margin: float) -> bool:
    """Is someone else, seen at the same time as one of the two, almost as similar?"""
    return any(
        other.similarity > pair.similarity - min_margin
        and (
            (other.earlier is pair.earlier and other.later.in_view_with(pair.later))
            or (other.later is pair.later and other.earlier.in_view_with(pair.earlier))
        )
        for other in others
    )
