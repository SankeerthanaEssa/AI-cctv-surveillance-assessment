"""Finds the marked videos that the dashboard can play."""

import uuid
from pathlib import Path

import cv2


def is_browser_playable(path: Path) -> bool:
    """Is this an H.264 video? Browsers cannot play OpenCV's usual MP4 format."""
    video = cv2.VideoCapture(str(path))
    code = int(video.get(cv2.CAP_PROP_FOURCC)) if video.isOpened() else 0
    video.release()
    return code.to_bytes(4, "little").lower() in (b"h264", b"avc1")


def find_marked_video(data_dir: Path, run_id: uuid.UUID, camera_name: str) -> Path | None:
    """Return the playable marked video of one camera in one run, if there is one."""
    folder = data_dir / "output" / str(run_id)
    for name in (f"{camera_name}.mp4", f"{camera_name}_h264.mp4"):
        if (folder / name).is_file() and is_browser_playable(folder / name):
            return folder / name
    return None
