"""Person detection with YOLO, run by OpenVINO on Intel hardware."""

import logging
import os
from pathlib import Path

import numpy as np

# Stop Ultralytics from installing packages by itself. Must be set before the import.
os.environ.setdefault("YOLO_AUTOINSTALL", "False")

from ultralytics import YOLO  # noqa: E402
from ultralytics.engine.results import Boxes  # noqa: E402

logger = logging.getLogger(__name__)

PERSON_CLASS = 0  # "person" in the list of objects YOLO was trained on


def openvino_model(weights: Path) -> Path:
    """Return the OpenVINO version of the weights, converting them the first time."""
    converted = weights.with_name(f"{weights.stem}_openvino_model")
    if not any(converted.glob("*.xml")):
        if not weights.is_file():
            raise FileNotFoundError(
                f"YOLO model not found: {weights}. Run: python -m scripts.download_models"
            )
        logger.info("Converting %s to OpenVINO format (first run only)", weights.name)
        YOLO(weights).export(format="openvino", verbose=False)
    return converted


class PersonDetector:
    """Finds people in a picture. One detector is shared by all cameras."""

    def __init__(self, weights: Path, device: str, min_confidence: float):
        self._model = YOLO(openvino_model(weights), task="detect")
        self._device = device
        self._min_confidence = min_confidence

    def detect(self, image: np.ndarray) -> Boxes:
        result = self._model.predict(
            image,
            classes=[PERSON_CLASS],
            conf=self._min_confidence,
            device=self._device,
            verbose=False,
        )[0]
        return result.boxes.cpu().numpy()
