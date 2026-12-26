"""Draws boxes, track IDs, confidence scores, zones and alerts."""

import cv2
import numpy as np

from app.analytics.zones import Zone
from app.vision.tracked_person import TrackedPerson

# Colours are blue, green, red. Red is kept for restricted zones and alerts.
ALERT_COLOUR = (0, 0, 255)
COLOURS = [(255, 128, 0), (0, 160, 0), (160, 60, 60), (200, 0, 200), (0, 140, 255), (160, 120, 0)]


def draw_zones(image: np.ndarray, zones: list[Zone], occupancy: dict[str, int]) -> np.ndarray:
    """Return a copy of the picture with the zones and the number of people in them."""
    image = image.copy()
    height, width = image.shape[:2]
    for zone in zones:
        corners = np.array([(x * (width - 1), y * (height - 1)) for x, y in zone.polygon])
        corners = corners.round().astype(np.int32)
        colour = ALERT_COLOUR if zone.restricted else (0, 200, 200)
        if zone.restricted:  # light red tint
            tinted = cv2.fillPoly(image.copy(), [corners], colour)
            image = cv2.addWeighted(tinted, 0.2, image, 0.8, 0)
        cv2.polylines(image, [corners], isClosed=True, color=colour, thickness=2)
        x, y = corners.min(axis=0).tolist()
        cv2.putText(
            image,
            f"{zone.name}{' (RESTRICTED)' if zone.restricted else ''}: {occupancy[zone.name]}",
            (x + 6, y + 20),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.6,
            colour,
            2,
        )
    return image


def draw_people(
    image: np.ndarray, people: list[TrackedPerson], title: str, intruders: set[int] = frozenset()
) -> np.ndarray:
    """Return a copy of the picture with the people marked on it.

    Intruders are the tracks inside a restricted zone. They are marked in red.
    """
    image = image.copy()
    for person in people:
        x1, y1, x2, y2 = (round(value) for value in person.box)
        alert = person.track_id in intruders
        colour = ALERT_COLOUR if alert else COLOURS[person.track_id % len(COLOURS)]
        cv2.rectangle(image, (x1, y1), (x2, y2), colour, 2)
        foot_x, foot_y = person.foot_point
        cv2.circle(image, (round(foot_x), round(foot_y)), 5, colour, -1)
        label = f"{'ALERT ' if alert else ''}ID {person.track_id}  {person.confidence:.2f}"
        (width, height), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.6, 2)
        top = max(y1 - height - 8, 0)  # keep the label inside the picture
        cv2.rectangle(image, (x1, top), (x1 + width + 6, top + height + 8), colour, -1)
        cv2.putText(
            image,
            label,
            (x1 + 3, top + height + 3),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.6,
            (255, 255, 255),
            2,
        )
    if intruders:
        ids = ", ".join(str(track_id) for track_id in sorted(intruders))
        cv2.rectangle(image, (0, 0), (image.shape[1], 34), ALERT_COLOUR, -1)
        cv2.putText(
            image,
            f"RESTRICTED AREA - ID {ids}",
            (10, 25),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.8,
            (255, 255, 255),
            2,
        )
    cv2.putText(
        image,
        title,
        (10, image.shape[0] - 12),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.7,
        (0, 255, 255),
        2,
    )
    return image
