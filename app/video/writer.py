"""Writes marked videos, in a format that web browsers can play when possible."""

import logging
import os
import sys
from pathlib import Path

import cv2
import numpy as np

logger = logging.getLogger(__name__)


class MarkedVideoWriter:
    """Writes an MP4 file. The file gets its final name only once it is complete."""

    def __init__(self, path: Path, fps: float, width: int, height: int):
        self._path = path
        self._partial = path.with_suffix(".partial.mp4")
        # H.264 needs an even width and height, so up to one pixel is cut off.
        self._size = (width - width % 2, height - height % 2)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._writer = None
        if sys.platform == "win32":  # the H.264 encoder that is part of Windows
            self._writer = self._open(cv2.CAP_MSMF, "H264", fps)
        if self._writer is None or not self._writer.isOpened():
            logger.warning("%s: no H.264 encoder, so web browsers cannot play it", path.name)
            self._writer = self._open(cv2.CAP_FFMPEG, "mp4v", fps)
        if not self._writer.isOpened():
            raise OSError(f"Cannot create {path}")

    def _open(self, backend: int, codec: str, fps: float) -> cv2.VideoWriter:
        code = cv2.VideoWriter_fourcc(*codec)
        return cv2.VideoWriter(str(self._partial), backend, code, fps, self._size)

    def write(self, picture: np.ndarray) -> None:
        width, height = self._size
        # The encoder needs the pixels in one continuous block of memory.
        self._writer.write(np.ascontiguousarray(picture[:height, :width]))

    def close(self) -> None:
        self._writer.release()
        os.replace(self._partial, self._path)
