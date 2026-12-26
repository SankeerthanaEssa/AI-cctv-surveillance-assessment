"""Make browser-playable copies of marked videos saved by earlier versions.

    python -m scripts.convert_videos

For each data/output/<run>/cam1.mp4 in the old format, this adds cam1_h264.mp4 next
to it. Existing files are not changed. New pipeline runs do not need this.
"""

import sys

import cv2

from app.config import settings
from app.video.playback import is_browser_playable
from app.video.writer import MarkedVideoWriter


def main() -> int:
    for path in sorted((settings.data_dir / "output").glob("*/*.mp4")):
        target = path.with_name(f"{path.stem}_h264.mp4")
        if ".partial" in path.name or target.exists() or is_browser_playable(path):
            continue
        video = cv2.VideoCapture(str(path))
        writer = None
        frames = 0
        while True:
            ok, picture = video.read()
            if not ok:
                break
            if writer is None:
                height, width = picture.shape[:2]
                writer = MarkedVideoWriter(target, video.get(cv2.CAP_PROP_FPS), width, height)
            writer.write(picture)
            frames += 1
        video.release()
        if writer is None:
            print(f"Cannot read {path}")
            continue
        writer.close()
        print(f"Saved {target} ({frames} frames)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
