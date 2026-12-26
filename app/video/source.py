"""Reads recorded videos. The original files are only ever opened for reading."""

import logging
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

logger = logging.getLogger(__name__)


class VideoError(Exception):
    """A video could not be opened."""


@dataclass(frozen=True)
class Frame:
    offset: float  # seconds from the start of the video
    image: np.ndarray


class VideoFile:
    """A recorded video, read at a reduced frame rate and size."""

    def __init__(self, path: Path, process_fps: float, max_width: int):
        self.path = path
        if not path.is_file():
            raise VideoError(f"Video not found: {path}")
        self._capture = cv2.VideoCapture(str(path))
        self.width = int(self._capture.get(cv2.CAP_PROP_FRAME_WIDTH))
        self.height = int(self._capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
        self.fps = self._capture.get(cv2.CAP_PROP_FPS)
        self.frame_count = int(self._capture.get(cv2.CAP_PROP_FRAME_COUNT))
        if not self._capture.isOpened() or self.width <= 0 or self.height <= 0 or self.fps <= 0:
            self._capture.release()
            raise VideoError(f"Not a readable video: {path}")
        self._interval = 1 / process_fps
        # Multiply positions in the smaller picture by this to get original pixels.
        self.scale = max(1.0, self.width / max_width)
        self._size = (round(self.width / self.scale), round(self.height / self.scale))

    def frames(self) -> Iterator[Frame]:
        """Yield the frames to analyse, in order."""
        next_due = 0.0
        read = 0
        # grab() moves to the next frame cheaply. Only the frames we need are then
        # converted to a picture by retrieve(), which matters for 4K video.
        while self._capture.grab():
            read += 1
            # The video's own timestamp also works for uneven frame rates (phones).
            offset = self._capture.get(cv2.CAP_PROP_POS_MSEC) / 1000
            if offset < next_due - 0.5 / self.fps:
                continue
            next_due += self._interval
            ok, image = self._capture.retrieve()
            if not ok:
                logger.warning("%s: skipped an unreadable frame at %.1fs", self.path.name, offset)
                continue
            if self.scale > 1:
                image = cv2.resize(image, self._size, interpolation=cv2.INTER_AREA)
            yield Frame(offset, image)
        if read < self.frame_count * 0.95:
            logger.warning(
                "%s: stopped after %d of %d frames; the file may be damaged",
                self.path.name,
                read,
                self.frame_count,
            )

    def close(self) -> None:
        self._capture.release()
