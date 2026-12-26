"""Follows people from frame to frame with ByteTrack.

ByteTrack compares only the position and movement of boxes, so when two people cross it
can hand the ID of one to the other. The appearance model helps in the moments when that
can happen. The rest of the time position is enough, and more reliable: a change of light
can make everybody look different at once.
"""

import numpy as np
from ultralytics.engine.results import Boxes
from ultralytics.trackers import BOTSORT, BYTETracker
from ultralytics.trackers.basetrack import TrackState
from ultralytics.trackers.utils import matching
from ultralytics.utils import IterableSimpleNamespace

from app.vision.appearance import AppearanceModel
from app.vision.tracked_person import TrackedPerson

IMPOSSIBLE = 1.0  # the cost of a match that must not be made


class _AppearanceTracker(BOTSORT):
    """ByteTrack's steps (BoT-SORT is built on them) with an appearance check.

    BoT-SORT can use appearance too, but only to add matches. It never refuses one.
    """

    def __init__(self, options: dict, margin: float, hidden_min: float, refind_from: float):
        super().__init__(
            IterableSimpleNamespace(
                **options,
                gmc_method="none",
                with_reid=False,  # the embeddings are made by our own model
                model="auto",
                proximity_thresh=0.0,  # not used by get_dists below
                appearance_thresh=0.0,
            )
        )
        self._margin = margin
        self._hidden_min = hidden_min
        self._refind_from = refind_from
        # update() receives finished embeddings, one for each detection.
        self.encoder = lambda embeddings, boxes: embeddings

    def get_dists(self, tracks: list, detections: list) -> np.ndarray:
        """The cost of matching each track with each detection, from 0 (perfect) to 1."""
        distances = matching.iou_distance(tracks, detections)
        costs = matching.fuse_score(distances, detections)
        if costs.size == 0:
            return costs
        overlapping = distances < 1
        # NaN where a person is too small to judge. Comparing with NaN is always false, so
        # then only the position counts.
        alike = np.array([[_similarity(t, d) for d in detections] for t in tracks])
        for row, track in enumerate(tracks):
            for column, detection in enumerate(detections):
                value = alike[row, column]
                # Everyone else this could be: other people found where the track is, and
                # other tracks where this person was found.
                rivals = np.concatenate(
                    [
                        np.delete(alike[row], column)[np.delete(overlapping[row], column)],
                        np.delete(alike[:, column], row)[np.delete(overlapping[:, column], row)],
                    ]
                )
                if (rivals > value + self._margin).any():
                    costs[row, column] = IMPOSSIBLE  # someone else fits better
                elif track.state == TrackState.Lost and value < self._hidden_min:
                    costs[row, column] = IMPOSSIBLE  # someone else took the place
                elif value >= self._refind_from and _is_near(track.xywh, detection.xywh):
                    costs[row, column] = min(costs[row, column], 0.5 + (1 - value))
        return costs


def _similarity(track, detection) -> float:
    if track.smooth_feat is None or detection.curr_feat is None:
        return np.nan
    return float(track.smooth_feat @ detection.curr_feat)


def _is_near(one: np.ndarray, other: np.ndarray) -> bool:
    """Nobody moves further than a few body widths sideways while hidden for a moment."""
    return abs(one[0] - other[0]) < 2.5 * max(one[2], other[2])


class PersonTracker:
    """The tracker of one camera. Each camera needs its own and has its own IDs."""

    def __init__(
        self,
        high_confidence: float,
        low_confidence: float,
        lost_frames: int,
        appearance_model: AppearanceModel | None = None,
        margin: float = 0.05,
        hidden_min: float = 0.7,
        refind_from: float = 0.8,
    ):
        options = {
            "track_high_thresh": high_confidence,
            "track_low_thresh": low_confidence,
            "new_track_thresh": high_confidence,
            "track_buffer": lost_frames,  # how long a hidden person keeps their ID
            "match_thresh": 0.8,  # ByteTrack's default
            "fuse_score": True,  # ByteTrack's default
        }
        self._high_confidence = high_confidence
        self._appearance_model = appearance_model
        if appearance_model is None:
            self._tracker = BYTETracker(IterableSimpleNamespace(**options))
        else:
            self._tracker = _AppearanceTracker(options, margin, hidden_min, refind_from)

    def update(self, detections: Boxes, image: np.ndarray) -> list[TrackedPerson]:
        """Match new detections to known people. Must be called for every analysed frame."""
        height, width = image.shape[:2]

        def inside(x1: float, y1: float, x2: float, y2: float) -> tuple[float, ...]:
            """Boxes can be slightly off the picture, because ByteTrack smooths them."""
            x1, x2 = (min(max(x, 0.0), float(width)) for x in (x1, x2))
            y1, y2 = (min(max(y, 0.0), float(height)) for y in (y1, y2))
            return x1, y1, x2, y2

        embeddings = None
        if self._appearance_model is not None:
            embeddings = np.empty(len(detections), dtype=object)
            for index, (box, confidence) in enumerate(zip(detections.xyxy, detections.conf)):
                if confidence >= self._high_confidence:  # weaker ones are matched by position
                    embeddings[index] = self._appearance_model.embed(image, inside(*box.tolist()))
        return [
            TrackedPerson(int(track_id), confidence, inside(*box))
            for *box, track_id, confidence, _, _ in self._tracker.update(
                detections, feats=embeddings
            ).tolist()
        ]
