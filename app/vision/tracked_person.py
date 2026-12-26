"""The result of tracking. Kept apart from the tracker, so that code which only needs
this class (such as the API) does not have to load YOLO and PyTorch."""

from dataclasses import dataclass

Box = tuple[float, float, float, float]  # x1, y1, x2, y2


@dataclass(frozen=True)
class TrackedPerson:
    track_id: int
    confidence: float
    box: Box

    @property
    def foot_point(self) -> tuple[float, float]:
        """Bottom-centre of the box: roughly where the person stands."""
        x1, _, x2, y2 = self.box
        return (x1 + x2) / 2, y2
