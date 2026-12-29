"""Database queries for uploads and videos."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from models import MatchRow, UploadRow, VideoRow


def _owned(row_type, row_id: UUID, owner_id: UUID):
    return (
        select(row_type)
        .join(MatchRow, MatchRow.id == row_type.match_id)
        .where(
            row_type.id == row_id,
            MatchRow.owner_user_id == owner_id,
            MatchRow.deleted_at.is_(None),
        )
    )


def find_upload(
    db: Session, upload_id: UUID, owner_id: UUID, *, lock: bool = False
) -> UploadRow | None:
    query = _owned(UploadRow, upload_id, owner_id)
    if lock:
        query = query.with_for_update(of=UploadRow)
    return db.scalar(query)


def find_upload_by_key(db: Session, match_id: UUID, key: str) -> UploadRow | None:
    return db.scalar(
        select(UploadRow).where(
            UploadRow.match_id == match_id, UploadRow.idempotency_key == key
        )
    )


def find_original(db: Session, match_id: UUID) -> VideoRow | None:
    return db.scalar(
        select(VideoRow).where(
            VideoRow.match_id == match_id, VideoRow.kind == "original"
        )
    )


def find_video(db: Session, video_id: UUID, owner_id: UUID) -> VideoRow | None:
    return db.scalar(_owned(VideoRow, video_id, owner_id))


def expired_uploads(db: Session, now: datetime) -> list[UploadRow]:
    return list(
        db.scalars(
            select(UploadRow)
            .where(UploadRow.status == "active", UploadRow.expires_at < now)
            .with_for_update(skip_locked=True)
        )
    )
