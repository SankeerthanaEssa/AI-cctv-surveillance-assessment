"""Make data/cam2.mp4 from data/cam1.mp4, as a stand-in for a second camera.

    python scripts/prepare_cam2.py

The picture is mirrored, cropped and made darker and warmer. The people in it are
real, and no detections or person IDs are added: the AI has to find them itself.

This is only good enough to test that two videos run together. The same moment
from nearly the same angle is much easier to match than two real cameras. For a
fair cross-camera test, record a second view:

    python scripts/record_webcam.py --output data/cam2.mp4
"""

import argparse
import os
import sys
from pathlib import Path

import cv2
import numpy as np

BASE_DIR = Path(__file__).resolve().parent.parent
CROP = 0.85  # part of the width and height that is kept
COLOUR_GAIN = np.array([0.75, 0.85, 0.95])  # blue, green, red


def second_view(frame: np.ndarray) -> np.ndarray:
    """Return the frame as our imitation second camera would show it."""
    height, width = frame.shape[:2]
    crop_height, crop_width = int(height * CROP), int(width * CROP)
    top, left = height - crop_height, (width - crop_width) // 2  # keep the feet in view
    view = frame[top : top + crop_height, left : left + crop_width]
    view = cv2.resize(cv2.flip(view, 1), (width, height), interpolation=cv2.INTER_LINEAR)
    return (view * COLOUR_GAIN).astype(np.uint8)


def convert(source: Path, target: Path) -> int:
    """Write the second view of source to target and return the number of frames."""
    video = cv2.VideoCapture(str(source))
    writer = None
    frames = 0
    try:
        fps = video.get(cv2.CAP_PROP_FPS)
        while True:
            ok, frame = video.read()
            if not ok:
                break
            if writer is None:
                size = (frame.shape[1], frame.shape[0])
                writer = cv2.VideoWriter(str(target), cv2.VideoWriter_fourcc(*"mp4v"), fps, size)
                if not writer.isOpened():
                    raise RuntimeError(f"Cannot create {target}")
            writer.write(second_view(frame))
            frames += 1
    finally:
        video.release()
        if writer is not None:
            writer.release()
    if frames == 0:
        raise RuntimeError(f"Cannot read any pictures from {source}")
    return frames


def main() -> int:
    parser = argparse.ArgumentParser(description="Make a stand-in second camera video.")
    parser.add_argument("--input", type=Path, default=BASE_DIR / "data" / "cam1.mp4")
    parser.add_argument("--output", type=Path, default=BASE_DIR / "data" / "cam2.mp4")
    parser.add_argument("--overwrite", action="store_true", help="replace an existing video")
    args = parser.parse_args()

    if args.output.suffix.lower() != ".mp4":
        parser.error("--output must end in .mp4")
    if args.input.resolve() == args.output.resolve():
        parser.error("--input and --output must be different files")
    if not args.input.exists():
        print(f"{args.input} not found. Record it first: python scripts/record_webcam.py")
        return 1
    if args.output.exists() and not args.overwrite:
        print(f"{args.output} already exists. Add --overwrite to replace it.")
        return 1

    args.output.parent.mkdir(parents=True, exist_ok=True)
    partial = args.output.with_suffix(".partial.mp4")
    try:
        frames = convert(args.input, partial)
        os.replace(partial, args.output)
    except RuntimeError as error:
        print(f"Failed: {error}")
        return 1
    finally:
        partial.unlink(missing_ok=True)

    print(f"Saved {args.output} ({frames} frames)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
