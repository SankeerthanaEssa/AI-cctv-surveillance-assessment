"""Describes what a person looks like as a list of 256 numbers (an "embedding").

Pictures of the same person should give similar numbers. The numbers depend mostly on
clothing, so different people in similar clothes also look alike to the model.
"""

from pathlib import Path

import cv2
import numpy as np
import openvino

from app.vision.tracked_person import Box

MODEL_NAME = "person-reidentification-retail-0277"
MIN_WIDTH, MIN_HEIGHT = 24, 80  # smaller people have too little detail to compare


class AppearanceModel:
    """The Re-ID model. One model is shared by all cameras."""

    def __init__(self, models_dir: Path):
        path = models_dir / f"{MODEL_NAME}.xml"
        if not (path.is_file() and path.with_suffix(".bin").is_file()):
            raise FileNotFoundError(f"Re-ID model not found: {path}")
        # The processor is fast enough for this small model, and starts it in under a
        # second. The Intel GPU needs about 10 seconds to prepare it.
        self._model = openvino.Core().compile_model(path, "CPU")

    def embed(self, image: np.ndarray, box: Box) -> np.ndarray | None:
        """Return the embedding (length 1) of a person, or None if they are too small."""
        x1, y1, x2, y2 = (int(value) for value in box)
        if x2 - x1 < MIN_WIDTH or y2 - y1 < MIN_HEIGHT:
            return None
        person = cv2.resize(image[y1:y2, x1:x2], (128, 256))
        # The model expects colours first (BGR), then rows, then columns.
        batch = person.transpose(2, 0, 1)[np.newaxis].astype(np.float32)
        numbers = self._model(batch)[0].ravel()
        return numbers / np.linalg.norm(numbers)
