"""Reads the list of cameras."""

import json
from dataclasses import dataclass
from pathlib import Path


# Every uploaded video gets its own camera, named like "upload-3f2a91c0".
UPLOAD_PREFIX = "upload-"


@dataclass(frozen=True)
class CameraConfig:
    name: str
    source: str  # video path, relative to the project folder


def choose_cameras(cameras: list[CameraConfig], names: list[str] | None) -> list[CameraConfig]:
    """Return only the named cameras, or all of them if no names are given."""
    if names is None:
        return cameras
    known = [camera.name for camera in cameras]
    if unknown := sorted(set(names) - set(known)):
        raise ValueError(f"Unknown camera: {', '.join(unknown)}. Choose from: {', '.join(known)}")
    return [camera for camera in cameras if camera.name in names]


def load_cameras(path: Path) -> list[CameraConfig]:
    """Read config/cameras.json."""
    try:
        cameras = [
            CameraConfig(str(item["name"]), str(item["source"]))
            for item in json.loads(path.read_text(encoding="utf-8-sig"))
        ]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ValueError(f"Cannot read camera list {path}: {error!r}") from error
    names = [camera.name for camera in cameras]
    if not names or len(set(names)) != len(names):
        raise ValueError(f"{path} must list at least one camera, each with a different name")
    # Names are used in file names, so keep them simple.
    if not all(name.replace("_", "").replace("-", "").isalnum() for name in names):
        raise ValueError("Camera names may contain only letters, numbers, - and _")
    if any(name.startswith(UPLOAD_PREFIX) for name in names):
        raise ValueError(f"Camera names cannot start with '{UPLOAD_PREFIX}', used for uploads")
    return cameras
