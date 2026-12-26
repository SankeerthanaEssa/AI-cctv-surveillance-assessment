"""Finds people who may have walked from one camera to another during a run.

    python -m app.matching              match the latest run again
    python -m app.matching --run ID     match another run again

The pipeline does this by itself at the end of a run. Use this command after changing
the threshold or the camera routes. It replaces the earlier matches of that run and
does not need the videos or the Re-ID model.
"""

import argparse
import logging
import sys
import uuid

import numpy as np
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.analytics.matching import CameraRoute, MatchResult, Track, find_matches, load_routes
from app.cameras import load_cameras
from app.config import settings
from app.database.connection import SessionLocal
from app.database.queries import appearances_of_run, runs_query
from app.database.repository import replace_matches

logger = logging.getLogger(__name__)


def configured_routes() -> list[CameraRoute]:
    cameras = load_cameras(settings.config_dir / "cameras.json")
    return load_routes(settings.config_dir / "camera_routes.json", [c.name for c in cameras])


def compare_run(session: Session, run_id: uuid.UUID, routes: list[CameraRoute]) -> MatchResult:
    """Compare the tracks of a run without saving anything."""
    tracks = [
        Track(
            row.person_id,
            row.camera_name,
            row.entered_at,
            row.exited_at,
            np.array(row.embedding, dtype=np.float32),
        )
        for row in appearances_of_run(session, run_id)
        if row.embedding is not None and row.exited_at is not None
    ]
    return find_matches(
        tracks, routes, settings.reid_similarity_threshold, settings.reid_min_margin
    )


def match_run(session: Session, run_id: uuid.UUID, routes: list[CameraRoute]) -> MatchResult:
    """Compare the tracks of a run and save the matches, replacing earlier ones."""
    result = compare_run(session, run_id, routes)
    replace_matches(session, run_id, result.matches, settings.reid_similarity_threshold)
    best = f"{result.in_time[0].similarity:.2f}" if result.in_time else "none"
    logger.info(
        "Cross-camera: %d pairs, %d with a possible travel time, %d alike, %d possible matches "
        "(highest similarity %s, threshold %.2f)",
        result.pairs,
        len(result.in_time),
        len(result.alike),
        len(result.matches),
        best,
        settings.reid_similarity_threshold,
    )
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Match people between cameras again.")
    parser.add_argument("--run", type=uuid.UUID, help="run ID (default: the latest run)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        routes = configured_routes()
        with SessionLocal.begin() as session:
            runs = [row.run_id for row in session.execute(runs_query())]
            run_id = args.run or (runs[0] if runs else None)
            if run_id not in runs:
                logger.error("Run not found")
                return 1
            logger.info("Run %s", run_id)
            if not any(row.embedding for row in appearances_of_run(session, run_id)):
                logger.error("This run has no appearance data. Run the pipeline again.")
                return 1
            match_run(session, run_id, routes)
    except (ValueError, SQLAlchemyError) as error:
        logger.error("%s", error)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
