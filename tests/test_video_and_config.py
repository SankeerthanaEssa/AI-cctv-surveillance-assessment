"""Checks video reading and the camera list. The test videos are plain grey pictures."""

import cv2
import numpy as np
import pytest

from app.cameras import load_cameras
from app.video.source import VideoError, VideoFile


def make_video(path, fps, frames, size):
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, size)
    for _ in range(frames):
        writer.write(np.full((size[1], size[0], 3), 128, np.uint8))
    writer.release()


@pytest.mark.parametrize("fps", [25, 30])
def test_video_is_read_at_five_frames_per_second(tmp_path, fps):
    make_video(tmp_path / "a.mp4", fps, fps * 2, (320, 240))
    video = VideoFile(tmp_path / "a.mp4", process_fps=5, max_width=1280)
    offsets = [frame.offset for frame in video.frames()]
    video.close()
    assert offsets == pytest.approx([step / 5 for step in range(10)], abs=0.02)
    assert video.scale == 1


def test_large_video_is_shrunk_and_scale_restores_original_size(tmp_path):
    make_video(tmp_path / "a.mp4", 10, 5, (1920, 1080))
    video = VideoFile(tmp_path / "a.mp4", process_fps=5, max_width=1280)
    frame = next(video.frames())
    video.close()
    assert frame.image.shape == (720, 1280, 3)
    assert 1280 * video.scale == 1920


def test_missing_and_damaged_videos_give_clear_errors(tmp_path):
    with pytest.raises(VideoError, match="not found"):
        VideoFile(tmp_path / "none.mp4", 5, 1280)
    (tmp_path / "bad.mp4").write_bytes(b"this is not a video")
    with pytest.raises(VideoError, match="Not a readable video"):
        VideoFile(tmp_path / "bad.mp4", 5, 1280)


@pytest.mark.parametrize(
    "content",
    [
        "not json",
        "[]",
        '[{"name": "a"}]',
        '[{"name": "a", "source": "x"}, {"name": "a", "source": "y"}]',
        '[{"name": "../a", "source": "x"}]',
    ],
)
def test_bad_camera_lists_are_rejected(tmp_path, content):
    path = tmp_path / "cameras.json"
    path.write_text(content)
    with pytest.raises(ValueError):
        load_cameras(path)
