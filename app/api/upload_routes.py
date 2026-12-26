"""API endpoints for uploading a video, drawing its zones, processing it and deleting it."""

import logging
import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app import uploads
from app.api.routes import SessionDep
from app.config import settings
from app.database.connection import pipeline_is_running
from app.database.repository import close_unfinished_of, delete_upload_records

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/uploads", tags=["uploads"])


class DrawnZone(BaseModel):
    """A restricted zone drawn by the user."""

    name: str = Field(min_length=1, max_length=100)
    polygon: list[tuple[float, float]] = Field(
        description="Corners as fractions of the picture, from 0 to 1"
    )


class Zones(BaseModel):
    zones: list[DrawnZone]


class ZoneCheckOut(BaseModel):
    zone: str
    entered: int = Field(description="Tracks whose feet entered the zone")
    passed_in_front: int = Field(
        description="Tracks whose body crossed the zone in the picture, but whose feet never did"
    )
    looks_misplaced: bool = Field(description="People passed, but nobody entered")


class UploadOut(BaseModel):
    id: uuid.UUID
    file_name: str
    camera_name: str = Field(description="The camera record that belongs to this upload")
    size_bytes: int
    duration_seconds: float
    width: int
    height: int
    created_at: datetime
    state: Literal["uploaded", "starting", "processing", "finished", "failed"]
    progress: int = Field(description="Percent of the video that has been processed")
    error: str | None
    run_id: uuid.UUID | None = Field(description="The run with the results")
    zones: list[DrawnZone]
    zone_checks: list[ZoneCheckOut] | None = Field(description="Empty until processed")
    zones_locked: bool = Field(description="True once processing has started")


class UploadLimits(BaseModel):
    max_megabytes: int
    max_minutes: int


class UploadList(BaseModel):
    limits: UploadLimits
    items: list[UploadOut]


def _failed(error: uploads.UploadError) -> HTTPException:
    return HTTPException(error.status, str(error))


def _show(upload: uploads.Upload) -> UploadOut:
    zones = [DrawnZone(name=z.name, polygon=list(z.polygon)) for z in uploads.zones_of(upload)]
    values = {name: getattr(upload, name) for name in UploadOut.model_fields if hasattr(upload, name)}
    return UploadOut(
        **values, camera_name=upload.camera, zones=zones, zones_locked=upload.locked
    )


def _refresh(upload_id: str, session) -> uploads.Upload:
    upload, crashed = uploads.refresh(upload_id)
    if crashed:
        logger.error("Processing of upload %s stopped unexpectedly", upload_id)
        close_unfinished_of(session, upload.camera)
        session.commit()
    return upload


@router.post("", status_code=201)
async def upload_video(
    request: Request,
    file_name: Annotated[str, Query(max_length=300, description="Name of the MP4 file")],
) -> UploadOut:
    """Send the MP4 file itself as the body, with Content-Type: video/mp4."""
    # Other websites cannot send this type here without asking the browser first.
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "video/mp4":
        raise HTTPException(415, "Choose an MP4 video")
    length = request.headers.get("content-length", "")
    try:
        receiver = await run_in_threadpool(
            uploads.Receiver, file_name, int(length) if length.isdigit() else None
        )
    except uploads.UploadError as error:
        raise _failed(error) from error
    try:
        async for part in request.stream():
            await run_in_threadpool(receiver.write, part)
        upload = await run_in_threadpool(receiver.finish)
    except uploads.UploadError as error:
        await run_in_threadpool(receiver.discard)
        raise _failed(error) from error
    except OSError as error:
        await run_in_threadpool(receiver.discard)
        logger.error("Cannot save an upload: %s", error)
        raise HTTPException(507, "The video could not be saved") from error
    except BaseException:  # for example, the user closed the page
        receiver.discard()
        raise
    return _show(upload)


@router.get("")
def list_uploads(session: SessionDep) -> UploadList:
    """All uploads, newest first."""
    items = [_show(_refresh(upload.id, session)) for upload in uploads.load_all()]
    limits = UploadLimits(
        max_megabytes=settings.max_upload_mb, max_minutes=settings.max_upload_minutes
    )
    return UploadList(limits=limits, items=items)


@router.get("/{upload_id}")
def get_upload(session: SessionDep, upload_id: uuid.UUID) -> UploadOut:
    """Status and progress of one upload."""
    try:
        return _show(_refresh(str(upload_id), session))
    except uploads.UploadError as error:
        raise _failed(error) from error


@router.get("/{upload_id}/frame", response_class=Response)
def preview_frame(
    upload_id: uuid.UUID, seconds: Annotated[float, Query(ge=0, le=86400)] = 0
) -> Response:
    """One picture of the video, for drawing zones on."""
    try:
        picture = uploads.preview(uploads.load(str(upload_id)), seconds)
    except uploads.UploadError as error:
        raise _failed(error) from error
    return Response(picture, media_type="image/jpeg")


@router.put("/{upload_id}/zones")
def save_zones(upload_id: uuid.UUID, body: Zones) -> UploadOut:
    """Save the restricted zones. Not possible after processing has started."""
    try:
        return _show(
            uploads.save_zones(str(upload_id), [zone.model_dump() for zone in body.zones])
        )
    except uploads.UploadError as error:
        raise _failed(error) from error


@router.post("/{upload_id}/start", status_code=202)
def start_processing(session: SessionDep, upload_id: uuid.UUID) -> UploadOut:
    """Start detection and tracking. Only one video is processed at a time."""
    try:
        for upload in uploads.load_all():
            _refresh(upload.id, session)  # a crashed one must not block this one
        if pipeline_is_running():
            raise uploads.UploadError(
                "Another video is being processed. Wait until it is finished.", 409
            )
        return _show(uploads.start(str(upload_id)))
    except uploads.UploadError as error:
        raise _failed(error) from error


class DeletedUpload(BaseModel):
    id: uuid.UUID


@router.delete("/{upload_id}")
def delete_upload(session: SessionDep, upload_id: uuid.UUID) -> DeletedUpload:
    """Delete one upload with its video and results. Not possible during processing."""

    def delete_records(camera_name: str) -> None:
        delete_upload_records(session, camera_name)
        session.commit()

    try:
        for upload in uploads.load_all():
            _refresh(upload.id, session)  # a crashed one must not block this one
        if pipeline_is_running():
            raise uploads.UploadError(
                "Wait until processing is finished, then delete the upload", 409
            )
        uploads.delete(str(upload_id), delete_records)
    except uploads.UploadError as error:
        raise _failed(error) from error
    return DeletedUpload(id=upload_id)
