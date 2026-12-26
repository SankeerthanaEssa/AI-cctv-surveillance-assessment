"""Record a short video from the webcam. No sound is recorded.

    python scripts/record_webcam.py                             saves data/cam1.mp4
    python scripts/record_webcam.py --output data/cam2.mp4      records a second view

Press Q or Esc in the preview window to stop early.
"""

import argparse
import os
import sys
import time
from pathlib import Path

import cv2

BASE_DIR = Path(__file__).resolve().parent.parent
WIDTH, HEIGHT, FPS = 1280, 720, 30
WINDOW = "Recording - press Q to stop"


def show(frame, message: str) -> bool:
    """Show the preview with a message. Returns False when the user wants to stop."""
    preview = frame.copy()  # the message must not appear in the saved video
    cv2.putText(preview, message, (20, 50), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 0, 255), 3)
    cv2.imshow(WINDOW, preview)
    return cv2.waitKey(1) & 0xFF not in (ord("q"), 27)


def record(camera, path: Path, seconds: float, countdown: float) -> float:
    """Record to path and return the length of the video in seconds."""
    start = time.monotonic()
    while (left := countdown - (time.monotonic() - start)) > 0:
        ok, frame = camera.read()
        if not ok:
            raise RuntimeError("The webcam stopped sending pictures.")
        if not show(frame, f"Starting in {int(left) + 1}"):
            return 0.0

    height, width = frame.shape[:2]
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), FPS, (width, height))
    if not writer.isOpened():
        raise RuntimeError(f"Cannot create {path}")

    written = 0
    start = time.monotonic()
    try:
        while (elapsed := time.monotonic() - start) < seconds:
            ok, frame = camera.read()
            if not ok:
                raise RuntimeError("The webcam stopped sending pictures.")
            # Webcams speed up and slow down, but a video file has a fixed frame rate.
            # Repeating or skipping frames keeps video time equal to real time, which
            # the entry, exit and zone durations depend on.
            due = int(min(time.monotonic() - start, seconds) * FPS)
            while written < due:
                writer.write(frame)
                written += 1
            if not show(frame, f"REC {elapsed:.0f}s / {seconds:.0f}s"):
                break
    finally:
        writer.release()
    return written / FPS


def main() -> int:
    parser = argparse.ArgumentParser(description="Record a short video from the webcam.")
    parser.add_argument("--output", type=Path, default=BASE_DIR / "data" / "cam1.mp4")
    parser.add_argument("--seconds", type=float, default=30)
    parser.add_argument("--countdown", type=float, default=5, help="seconds before recording")
    parser.add_argument("--camera", type=int, default=0, help="webcam number")
    parser.add_argument("--overwrite", action="store_true", help="replace an existing video")
    args = parser.parse_args()

    if args.seconds <= 0 or args.countdown <= 0:
        parser.error("--seconds and --countdown must be more than 0")
    if args.output.suffix.lower() != ".mp4":
        parser.error("--output must end in .mp4")
    if args.output.exists() and not args.overwrite:
        print(f"{args.output} already exists. Add --overwrite to replace it.")
        return 1

    # DirectShow opens webcams quickly on Windows.
    camera = cv2.VideoCapture(args.camera, cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY)
    camera.set(cv2.CAP_PROP_FRAME_WIDTH, WIDTH)
    camera.set(cv2.CAP_PROP_FRAME_HEIGHT, HEIGHT)
    if not camera.isOpened():
        print("Cannot open the webcam. Close other apps that use it, and check")
        print("Windows Settings > Privacy & security > Camera.")
        return 1

    # Write to a temporary name first, so a failure never damages an existing video.
    args.output.parent.mkdir(parents=True, exist_ok=True)
    partial = args.output.with_suffix(".partial.mp4")
    try:
        length = record(camera, partial, args.seconds, args.countdown)
        if length == 0:
            print("Stopped before anything was recorded.")
            return 1
        os.replace(partial, args.output)
    except RuntimeError as error:
        print(f"Recording failed: {error}")
        return 1
    finally:
        camera.release()
        cv2.destroyAllWindows()
        partial.unlink(missing_ok=True)

    print(f"Saved {args.output} ({length:.1f} seconds)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
