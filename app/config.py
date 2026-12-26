"""Application settings, kept in one place.

Other modules use them like this:

    from app.config import settings
    print(settings.detection_confidence)

Camera, zone and camera route definitions are in the config/ folder, not here.
Database credentials come from the .env file, which is never uploaded to Git.
"""

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

# This file is app/config.py, so the project root is two levels up.
# Building paths from here means they work from any starting folder.
BASE_DIR = Path(__file__).resolve().parent.parent

# Copy the values in .env into environment variables. Variables that are already
# set win. "utf-8-sig" accepts files saved by Windows editors, and
# interpolate=False keeps a "$" in a password as a plain character.
load_dotenv(BASE_DIR / ".env", encoding="utf-8-sig", interpolate=False)


@dataclass(frozen=True)  # frozen: settings cannot be changed by accident at runtime
class Settings:
    app_name: str = "AI CCTV Surveillance"

    # Folders
    config_dir: Path = BASE_DIR / "config"
    data_dir: Path = BASE_DIR / "data"
    models_dir: Path = BASE_DIR / "models"
    dashboard_dir: Path = BASE_DIR / "dashboard"

    # PostgreSQL connection, read from .env
    db_host: str = os.getenv("DB_HOST", "localhost")
    db_port: int = int(os.getenv("DB_PORT", "5432"))
    db_name: str = os.getenv("DB_NAME", "ai_cctv_db")
    db_user: str = os.getenv("DB_USER", "postgres")
    # repr=False keeps the password out of print(settings) and log messages
    db_password: str = field(default=os.getenv("DB_PASSWORD", ""), repr=False)

    # API: 127.0.0.1 means only this computer can open it
    api_host: str = "127.0.0.1"
    # Port 8000 is often taken by other programs (here, by the Incredibuild Dashboard).
    api_port: int = 8001

    # The values below are starting points, to be tuned with the demo videos.

    # Frames analysed per second for each camera. Low because there is no NVIDIA GPU.
    process_fps: int = 5

    # Larger pictures (such as 4K) are shrunk to this width before analysis.
    process_width: int = 1280

    # "xpu" is the Intel GPU. YOLO falls back to the processor if there is none.
    inference_device: str = "xpu"

    # A new track needs at least this confidence (0 to 1).
    detection_confidence: float = 0.4

    # Weaker detections, down to this level, only help ByteTrack continue a track
    # that already exists, for example when someone is partly hidden.
    tracking_low_confidence: float = 0.1

    # Appearance also helps to keep track IDs (0: nothing alike, 1: identical).
    # When people overlap, a match is refused if someone else fits better by this much.
    tracking_margin: float = 0.05
    # Someone who was hidden must look at least this alike to get their ID back...
    tracking_hidden_min: float = 0.7
    # ...and from here they get it back even if they moved while hidden.
    tracking_refind_from: float = 0.8

    # A track must be seen in this many analysed frames before it is saved.
    # This removes brief false tracks.
    min_track_frames: int = 3

    # A person must be on the new side of a zone border for this many analysed
    # frames in a row before we record that they entered or left the zone.
    zone_confirm_frames: int = 3

    # Seconds between saved positions of the same track.
    track_sample_seconds: float = 1.0

    # Seconds a person must be missing before we record an exit.
    exit_timeout_seconds: float = 3.0

    # How alike two tracks on different cameras must look to be a possible match (0 to 1).
    # In the sample videos, two halves of one track usually score about 0.9 and people on
    # different cameras at most 0.4. People in similar clothes can score above 0.9.
    reid_similarity_threshold: float = 0.7

    # A match is dropped if someone else in view at the same time scores this close to it.
    reid_min_margin: float = 0.05

    # Videos uploaded through the dashboard
    max_upload_mb: int = 500
    max_upload_minutes: int = 10
    # Kept free on the disk for results and for Windows itself.
    min_free_disk_mb: int = 1024
    # Free memory needed to start processing.
    min_free_memory_mb: int = 700


settings = Settings()
