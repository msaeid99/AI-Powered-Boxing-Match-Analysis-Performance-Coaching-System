"""The rules for uploading a video.

The video never passes through this server. The browser cuts it into parts and
sends them straight to storage, using links that we sign:

    start -> sign links -> (browser sends parts) -> complete

If the connection drops, the browser asks which parts arrived and sends the rest.
"""

from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import config
import storage
from errors import AppError
from models import MatchRow, UploadRow, VideoRow
from repositories import uploads as repo
from schemas import FinishedPart, UploadCreate
from services import matches

EXTENSIONS = {"video/mp4": "mp4", "video/quicktime": "mov"}
# Every MP4 or MOV file has one of these words at bytes 5 to 8.
VIDEO_MARKS = {b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _is_expired(upload: UploadRow) -> bool:
    expires_at = upload.expires_at
    if expires_at.tzinfo is None:  # SQLite (used in tests) forgets the time zone
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    return expires_at < _now()


def _already_has_video() -> AppError:
    return AppError(409, "video_already_uploaded", "This match already has a video")


def start(
    db: Session, match_id: UUID, owner_id: UUID, key: str, data: UploadCreate
) -> UploadRow:
    matches.get_match(db, match_id, owner_id)
    if data.content_type not in EXTENSIONS:
        raise AppError(
            415, "unsupported_media_type", "Only MP4 and MOV videos are accepted"
        )
    if data.size_bytes > config.UPLOAD_MAX_BYTES:
        raise AppError(413, "too_large", "The video is larger than 4 GiB")

    earlier = repo.find_upload_by_key(db, match_id, key)
    if earlier:
        return _same_request(earlier, data)
    if repo.find_original(db, match_id):
        raise _already_has_video()

    upload_id = uuid4()
    # The user's file name is never used as a path.
    path = f"matches/{match_id}/original/{upload_id}.{EXTENSIONS[data.content_type]}"
    storage_upload_id = storage.start_upload(path, data.content_type)
    row = UploadRow(
        id=upload_id,
        match_id=match_id,
        idempotency_key=key,
        **data.model_dump(),
        part_size=config.UPLOAD_PART_SIZE,
        parts_total=-(-data.size_bytes // config.UPLOAD_PART_SIZE),  # round up
        storage_key=path,
        storage_upload_id=storage_upload_id,
        expires_at=_now() + timedelta(hours=config.UPLOAD_LIFETIME_HOURS),
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        # The same request arrived twice at the same moment. Use the first one.
        db.rollback()
        storage.cancel_upload(path, storage_upload_id)
        earlier = repo.find_upload_by_key(db, match_id, key)
        if earlier is None:
            raise
        return _same_request(earlier, data)
    return row


def _same_request(earlier: UploadRow, data: UploadCreate) -> UploadRow:
    if any(getattr(earlier, k) != v for k, v in data.model_dump().items()):
        raise AppError(
            409,
            "idempotency_key_reused",
            "This Idempotency-Key was already used for a different file",
        )
    return earlier


def get(
    db: Session, upload_id: UUID, owner_id: UUID, *, lock: bool = False
) -> UploadRow:
    row = repo.find_upload(db, upload_id, owner_id, lock=lock)
    if row is None:
        raise AppError(404, "upload_not_found", "Upload not found")
    return row


def _check_active(upload: UploadRow) -> None:
    if upload.status != "active":
        raise AppError(
            409, "upload_not_active", f"This upload is already {upload.status}"
        )
    if _is_expired(upload):
        raise AppError(410, "upload_expired", "Start a new upload")


def sign_parts(
    db: Session, upload_id: UUID, owner_id: UUID, numbers: list[int]
) -> list[dict]:
    upload = get(db, upload_id, owner_id)
    _check_active(upload)
    if max(numbers) > upload.parts_total:
        raise AppError(
            422, "part_out_of_range", f"This upload has {upload.parts_total} parts"
        )
    expires_at = _now() + timedelta(seconds=config.SIGNED_URL_SECONDS)
    return [
        {
            "part_number": n,
            "url": storage.sign_part(upload.storage_key, upload.storage_upload_id, n),
            "expires_at": expires_at,
        }
        for n in sorted(set(numbers))
    ]


def state(db: Session, upload_id: UUID, owner_id: UUID) -> dict:
    upload = get(db, upload_id, owner_id)
    uploaded: list[dict] | None = None
    video = None
    if upload.status == "active":
        uploaded = storage.list_parts(upload.storage_key, upload.storage_upload_id)
    elif upload.status == "completed":
        video = repo.find_original(db, upload.match_id)
    return {
        "upload_id": upload.id,
        "status": upload.status,
        "part_size": upload.part_size,
        "parts_total": upload.parts_total,
        "expires_at": upload.expires_at,
        "uploaded": uploaded or [],
        "video_id": video.id if video else None,
    }


def cancel(db: Session, upload_id: UUID, owner_id: UUID) -> None:
    upload = get(db, upload_id, owner_id, lock=True)
    if upload.status == "completed":
        raise AppError(409, "upload_not_active", "This upload is already completed")
    if upload.status == "active":
        storage.cancel_upload(upload.storage_key, upload.storage_upload_id)
        upload.status = "aborted"
        db.commit()


def _check_parts(
    upload: UploadRow, arrived: list[dict], sent: list[FinishedPart]
) -> None:
    """Compare what the browser says it sent with what storage really has."""
    in_storage = {p["part_number"]: p for p in arrived}
    claimed = {p.part_number: p.etag.strip('"') for p in sent}
    wrong = []
    for n in range(1, upload.parts_total + 1):
        is_last = n == upload.parts_total
        size = (
            upload.size_bytes - upload.part_size * (n - 1)
            if is_last
            else upload.part_size
        )
        part = in_storage.get(n)
        if part is None or part["size"] != size or part["etag"] != claimed.get(n):
            wrong.append(n)
    if wrong or len(claimed) != upload.parts_total or len(sent) != len(claimed):
        detail = "Missing or different parts: " + ", ".join(map(str, wrong[:20]))
        raise AppError(409, "part_mismatch", detail if wrong else "Unexpected parts")


def _reject(db: Session, upload: UploadRow, error: AppError) -> AppError:
    storage.delete(upload.storage_key)
    upload.status = "failed"
    db.commit()
    return error


def complete(
    db: Session, upload_id: UUID, owner_id: UUID, sent: list[FinishedPart]
) -> VideoRow:
    upload = get(db, upload_id, owner_id, lock=True)
    existing = repo.find_original(db, upload.match_id)
    if existing and upload.status == "completed":
        # The first answer got lost on the way, so the browser asked again.
        return existing
    _check_active(upload)
    if existing:
        raise _already_has_video()

    arrived = storage.list_parts(upload.storage_key, upload.storage_upload_id)
    if arrived is not None:
        _check_parts(upload, arrived, sent)
        storage.finish_upload(
            upload.storage_key,
            upload.storage_upload_id,
            sorted(arrived, key=lambda p: p["part_number"])[: upload.parts_total],
        )
    # If "arrived" is None, storage already joined the parts but the server
    # stopped before saving that. The size check below decides.
    size = storage.size_of(upload.storage_key)
    if size is None:
        raise AppError(409, "part_mismatch", "Storage has no parts for this upload")
    if size != upload.size_bytes:
        raise _reject(
            db, upload, AppError(409, "size_mismatch", "The file size is different")
        )
    start_of_file = storage.read(upload.storage_key, first_bytes=8) or b""
    if start_of_file[4:8] not in VIDEO_MARKS:
        raise _reject(
            db, upload, AppError(422, "not_a_video", "This file is not a video")
        )

    video = VideoRow(
        match_id=upload.match_id,
        filename=upload.filename,
        content_type=upload.content_type,
        size_bytes=size,
        storage_key=upload.storage_key,
    )
    db.add(video)
    upload.status = "completed"
    db.get_one(MatchRow, upload.match_id).status = "uploaded"
    try:
        db.commit()
    except IntegrityError:
        # Two different uploads for one match finished at the same moment.
        db.rollback()
        upload = get(db, upload_id, owner_id, lock=True)
        raise _reject(db, upload, _already_has_video()) from None
    return video


def cancel_expired(db: Session) -> int:
    """Frees the space of uploads that nobody finished."""
    expired = repo.expired_uploads(db, _now())
    for upload in expired:
        storage.cancel_upload(upload.storage_key, upload.storage_upload_id)
        upload.status = "aborted"
    db.commit()
    return len(expired)
