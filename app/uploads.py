"""Videos uploaded through the dashboard, and the program that processes them.

Each upload has its own folder, data/uploads/<ID>/, with the video, the zones drawn by
the user and job.json, which holds the status. Each upload is also its own camera in the
database, so its zones and results never mix with those of another video.

The pipeline runs as a separate program. It reports back through job.json, so its status
survives a restart of the web server.
"""

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np
import psutil

from app.analytics.zones import Zone, ZoneCheck, load_zones, read_zones
from app.cameras import UPLOAD_PREFIX
from app.config import BASE_DIR, settings

MEGABYTE = 1024 * 1024
MAX_ZONES = 20
MAX_CORNERS = 50
CRASHED = (
    "Processing stopped unexpectedly. The computer may have run out of memory. "
    "Close other programs and try again."
)


class UploadError(Exception):
    """Something the user should know about. The status is the HTTP status code."""

    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Upload:
    id: str
    file_name: str  # as named by the user; only shown, never used as a path
    camera: str
    size_bytes: int
    duration_seconds: float
    width: int
    height: int
    created_at: str
    # uploaded -> starting -> processing -> finished or failed
    state: str = "uploaded"
    progress: int = 0  # percent
    error: str | None = None
    run_id: str | None = None
    # The program that processes it. The start time tells a reused process ID apart.
    pid: int | None = None
    pid_started: float | None = None
    # For each zone, how many tracks entered it or only passed in front of it.
    # None: not known, because the video was processed before this was added.
    zone_checks: list[dict] | None = None

    @property
    def folder(self) -> Path:
        return _folder(self.id)

    @property
    def video(self) -> Path:
        return self.folder / "video.mp4"

    @property
    def active(self) -> bool:
        return self.state in ("starting", "processing")

    @property
    def locked(self) -> bool:
        """Zones cannot change once results may refer to them."""
        return self.run_id is not None


# --- Status file ---


def _root() -> Path:
    return settings.data_dir / "uploads"


def _folder(upload_id: str) -> Path:
    # uuid.UUID refuses anything that is not an ID, such as "../..".
    return _root() / str(uuid.UUID(str(upload_id)))


def _retry(action):
    """Windows refuses to replace a file while another program reads it, so try again."""
    for attempt in range(20):
        try:
            return action()
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.05)


def _write(upload: Upload) -> None:
    path = upload.folder / "job.json"
    partial = path.with_name(f"job.{os.getpid()}.partial")
    partial.write_text(json.dumps(asdict(upload), indent=2), encoding="utf-8")
    _retry(lambda: os.replace(partial, path))


def load(upload_id: str) -> Upload:
    try:
        text = _retry(lambda: (_folder(upload_id) / "job.json").read_text(encoding="utf-8"))
        return Upload(**json.loads(text))
    except (FileNotFoundError, ValueError, TypeError) as error:
        raise UploadError(f"Upload {upload_id} not found", 404) from error


def update(upload_id: str, **changes) -> Upload:
    upload = replace(load(upload_id), **changes)
    _write(upload)
    return upload


def load_all() -> list[Upload]:
    """All uploads, newest first."""
    uploads = []
    for path in _root().glob("*/job.json"):
        try:
            uploads.append(load(path.parent.name))
        except UploadError:
            continue  # a damaged folder must not hide the others
    return sorted(uploads, key=lambda upload: upload.created_at, reverse=True)


# --- Receiving a video ---


def check_disk(extra_bytes: int = 0) -> None:
    settings.data_dir.mkdir(exist_ok=True)
    free = shutil.disk_usage(settings.data_dir).free
    if free < extra_bytes + settings.min_free_disk_mb * MEGABYTE:
        raise UploadError(
            f"Not enough free disk space. Free at least "
            f"{extra_bytes // MEGABYTE + settings.min_free_disk_mb} MB and try again.",
            507,
        )


class Receiver:
    """Saves the parts of a video as they arrive, and checks them."""

    def __init__(self, file_name: str, expected_bytes: int | None):
        self._name = file_name.replace("\\", "/").rsplit("/", 1)[-1].strip()[:200]
        if not self._name.lower().endswith(".mp4"):
            raise UploadError("Choose an MP4 video", 415)
        self._limit = settings.max_upload_mb * MEGABYTE
        if expected_bytes is not None:
            self._check_size(expected_bytes)
        check_disk(expected_bytes or 0)
        self._id = str(uuid.uuid4())
        self._path = _folder(self._id) / "video.mp4"
        self._path.parent.mkdir(parents=True)
        self._file = self._path.open("xb")  # "x" never overwrites
        self._size = 0

    def _check_size(self, size: int) -> None:
        if size > self._limit:
            raise UploadError(f"The video is larger than {settings.max_upload_mb} MB", 413)

    def write(self, part: bytes) -> None:
        self._check_size(self._size + len(part))
        if self._size // (64 * MEGABYTE) != (self._size + len(part)) // (64 * MEGABYTE):
            check_disk()
        self._file.write(part)
        self._size += len(part)

    def finish(self) -> Upload:
        self._file.close()
        with self._path.open("rb") as file:
            if file.read(12)[4:8] != b"ftyp":  # every MP4 file starts like this
                raise UploadError("This file is not an MP4 video", 415)
        duration, width, height = _inspect(self._path)
        upload = Upload(
            id=self._id,
            file_name=self._name,
            camera=f"{UPLOAD_PREFIX}{self._id[:8]}",
            size_bytes=self._size,
            duration_seconds=round(duration, 2),
            width=width,
            height=height,
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        _write(upload)
        return upload

    def discard(self) -> None:
        """Remove what was received. The folder was made by this object."""
        self._file.close()
        shutil.rmtree(self._path.parent, ignore_errors=True)


def _inspect(path: Path) -> tuple[float, int, int]:
    """Return the duration and size of a video, or explain what is wrong with it."""
    video = cv2.VideoCapture(str(path))
    try:
        fps = video.get(cv2.CAP_PROP_FPS)
        frames = video.get(cv2.CAP_PROP_FRAME_COUNT)
        ok, picture = video.read() if video.isOpened() else (False, None)
    finally:
        video.release()
    if not ok or not fps > 0 or not frames > 0:
        raise UploadError("The video is damaged or cannot be read", 422)
    if frames / fps > settings.max_upload_minutes * 60 + 1:
        raise UploadError(f"The video is longer than {settings.max_upload_minutes} minutes", 422)
    height, width = picture.shape[:2]
    return frames / fps, width, height


def preview(upload: Upload, seconds: float) -> bytes:
    """Return one picture of the video as JPEG, for drawing zones on."""
    video = cv2.VideoCapture(str(upload.video))
    try:
        # The last moments of a video often cannot be reached exactly.
        latest = max(0.0, upload.duration_seconds - 0.5)
        video.set(cv2.CAP_PROP_POS_MSEC, min(max(seconds, 0.0), latest) * 1000)
        ok, picture = video.read()
        if not ok:
            video.set(cv2.CAP_PROP_POS_MSEC, 0)
            ok, picture = video.read()
    finally:
        video.release()
    if not ok:
        raise UploadError("The picture cannot be read", 422)
    height, width = picture.shape[:2]
    scale = min(1.0, settings.process_width / width)
    picture = cv2.resize(
        picture, (round(width * scale), round(height * scale)), interpolation=cv2.INTER_AREA
    )
    return cv2.imencode(".jpg", picture)[1].tobytes()


# --- Zones ---


def _crosses_itself(corners: tuple[tuple[float, float], ...]) -> bool:
    """Do two sides of the shape that are not neighbours touch or cross?"""

    def turn(a, b, c) -> float:
        return float(np.sign(np.round((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]), 12)))

    def between(a, b, c) -> bool:  # c is on the line through a and b: is it on the side?
        return min(a[0], b[0]) <= c[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= c[1] <= max(a[1], b[1])

    sides = [(corners[i - 1], corners[i]) for i in range(len(corners))]
    for i, (a, b) in enumerate(sides):
        for j in range(i + 2, len(sides)):
            if i == 0 and j == len(sides) - 1:
                continue  # the first and last side are neighbours
            c, d = sides[j]
            turns = turn(a, b, c), turn(a, b, d), turn(c, d, a), turn(c, d, b)
            if turns[0] != turns[1] and turns[2] != turns[3]:
                return True
            touching = zip(turns, ((a, b, c), (a, b, d), (c, d, a), (c, d, b)))
            if any(value == 0 and between(*points) for value, points in touching):
                return True
    return False


def zones_of(upload: Upload) -> list[Zone]:
    return load_zones(upload.folder / "zones.json", [upload.camera]).get(upload.camera, [])


def save_zones(upload_id: str, items: list[dict]) -> Upload:
    """Save the restricted zones drawn by the user, replacing the earlier ones."""
    with _lock:
        upload = load(upload_id)
        if upload.locked:
            raise UploadError("Zones cannot be changed after processing has started", 409)
        if len(items) > MAX_ZONES:
            raise UploadError(f"Draw at most {MAX_ZONES} zones", 422)
        items = [item | {"name": item["name"].strip(), "restricted": True} for item in items]
        try:
            zones = read_zones(items)
        except ValueError as error:
            raise UploadError(f"{error}"[:1].upper() + f"{error}"[1:], 422) from error
        for zone in zones:
            if len(zone.polygon) > MAX_CORNERS:
                raise UploadError(f"Zone '{zone.name}' has more than {MAX_CORNERS} corners", 422)
            if _crosses_itself(zone.polygon):
                raise UploadError(f"The lines of zone '{zone.name}' cross each other", 422)
        path = upload.folder / "zones.json"
        partial = path.with_suffix(".partial")
        partial.write_text(json.dumps({upload.camera: items}, indent=2), encoding="utf-8")
        _retry(lambda: os.replace(partial, path))
        return upload


def save_zone_checks(upload_id: str, checks: list[ZoneCheck]) -> None:
    items = [asdict(check) | {"looks_misplaced": check.looks_misplaced} for check in checks]
    update(upload_id, zone_checks=items)


# --- Processing ---

# Only one request at a time may start a video or decide that one has crashed.
_lock = threading.RLock()


def _is_running(upload: Upload) -> bool:
    try:
        return psutil.Process(upload.pid).create_time() == upload.pid_started
    except (psutil.Error, TypeError):  # TypeError: no process ID was saved
        return False


def refresh(upload_id: str) -> tuple[Upload, bool]:
    """Return an upload, and whether we have just found out that it crashed."""
    with _lock:
        upload = load(upload_id)
        if not upload.active or _is_running(upload):
            return upload, False
        upload = load(upload_id)  # it may have finished a moment ago
        if not upload.active:
            return upload, False
        return update(upload_id, state="failed", error=CRASHED), True


def command(upload_id: str) -> list[str]:
    return [sys.executable, "-m", "app.pipeline", "--upload", upload_id]


def check_ready() -> None:
    """Can a video be processed now?"""
    if not (settings.models_dir / "yolo26n.pt").is_file():
        raise UploadError(
            "The AI model is missing. Run: python -m scripts.download_models", 503
        )
    check_disk()
    free = psutil.virtual_memory().available // MEGABYTE
    if free < settings.min_free_memory_mb:
        raise UploadError(
            f"Not enough free memory: {free} MB free, {settings.min_free_memory_mb} MB needed. "
            "Close other programs and try again.",
            503,
        )


def start(upload_id: str) -> Upload:
    """Start the pipeline for an upload. After a failure this makes a new run."""
    with _lock:
        upload = load(upload_id)
        if upload.state == "finished":
            raise UploadError("This video has already been processed", 409)
        if any(other.active for other in load_all()):
            raise UploadError("Another video is being processed. Wait until it is finished.", 409)
        check_ready()
        update(
            upload_id, state="starting", progress=0, error=None, run_id=str(uuid.uuid4()), zone_checks=None
        )
        try:
            with (upload.folder / "output.log").open("ab") as log:
                process = subprocess.Popen(
                    command(upload_id),
                    cwd=BASE_DIR,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=log,
                    # On Windows: no extra window, not stopped by Ctrl+C in the window of the
                    # web server, and the computer stays usable.
                    creationflags=(
                        subprocess.CREATE_NO_WINDOW
                        | subprocess.CREATE_NEW_PROCESS_GROUP
                        | subprocess.BELOW_NORMAL_PRIORITY_CLASS
                    )
                    if sys.platform == "win32"
                    else 0,
                )
        except OSError as error:
            update(upload_id, state="failed", error="The pipeline could not be started")
            raise UploadError("The pipeline could not be started", 500) from error
        try:
            started = psutil.Process(process.pid).create_time()
        except psutil.Error:
            started = None  # it has already stopped, which refresh() will notice
        return update(upload_id, pid=process.pid, pid_started=started)


# --- Deleting ---


def delete(upload_id: str, delete_records: Callable[[str], None]) -> None:
    """Delete one upload: its video, its results and, with the given function, its records."""
    with _lock:
        upload = load(upload_id)
        if any(other.active for other in load_all()):
            raise UploadError("Wait until processing is finished, then delete the upload", 409)
        # The names of the result files start with the camera, which belongs to this upload.
        results = [
            path.parent
            for kind in ("output", "snapshots")
            for path in (settings.data_dir / kind).glob(f"*/{upload.camera}[._]*")
        ]
        # Move everything aside first. If a file is in use or the database fails, it can be
        # put back, so an upload is never half deleted.
        moved: list[tuple[Path, Path]] = []
        try:
            for folder in dict.fromkeys([upload.folder, *results]):
                aside = folder.with_name(f"{folder.name}.deleted")
                _retry(lambda: os.rename(folder, aside))  # the pipeline may just be closing
                moved.append((folder, aside))
            delete_records(upload.camera)
        except BaseException as error:
            for folder, aside in reversed(moved):
                os.rename(aside, folder)
            if isinstance(error, OSError):
                raise UploadError("The video is in use. Close it and try again.", 409) from error
            raise
        for _, aside in moved:
            shutil.rmtree(aside, ignore_errors=True)
