"""Application settings, kept in one place.

Other modules use them like this:

    from app.config import settings
    print(settings.detection_confidence)

Camera and zone definitions will live in the config/ folder, not here.
"""

from dataclasses import dataclass
from pathlib import Path

# This file is app/config.py, so the project root is two levels up.
# Building paths from here means they work from any starting folder.
BASE_DIR = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)  # frozen: settings cannot be changed by accident at runtime
class Settings:
    app_name: str = "AI CCTV Surveillance"

    # Folders
    config_dir: Path = BASE_DIR / "config"
    data_dir: Path = BASE_DIR / "data"
    models_dir: Path = BASE_DIR / "models"
    dashboard_dir: Path = BASE_DIR / "dashboard"

    # Database: a single SQLite file inside data/
    database_url: str = f"sqlite:///{(BASE_DIR / 'data' / 'surveillance.db').as_posix()}"

    # API: 127.0.0.1 means only this computer can open it
    api_host: str = "127.0.0.1"
    api_port: int = 8000

    # The values below are starting points, to be tuned with the demo videos.

    # Frames analysed per second for each camera. Low because there is no NVIDIA GPU.
    process_fps: int = 5

    # Ignore detections the model is less sure about than this (0 to 1).
    detection_confidence: float = 0.4

    # Seconds a person must be missing before we record an exit.
    exit_timeout_seconds: float = 3.0

    # How alike two people must look to count as the same person (0 to 1).
    reid_similarity_threshold: float = 0.7


settings = Settings()
