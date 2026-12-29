"""Database queries for analysis jobs."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from models import ArtifactRow, JobRow, MatchRow

ACTIVE = ("queued", "running", "retry_scheduled")


def find_owned(
    db: Session, job_id: UUID, owner_id: UUID, *, lock: bool = False
) -> JobRow | None:
    query = (
        select(JobRow)
        .join(MatchRow, MatchRow.id == JobRow.match_id)
        .where(
            JobRow.id == job_id,
            MatchRow.owner_user_id == owner_id,
            MatchRow.deleted_at.is_(None),
        )
    )
    if lock:
        query = query.with_for_update(of=JobRow)
    return db.scalar(query)


def lock(db: Session, job_id: UUID) -> JobRow | None:
    return db.scalar(select(JobRow).where(JobRow.id == job_id).with_for_update())


def find_by_key(db: Session, match_id: UUID, key: str) -> JobRow | None:
    return db.scalar(
        select(JobRow).where(
            JobRow.match_id == match_id, JobRow.idempotency_key == key
        )
    )


def lock_active(db: Session, match_id: UUID) -> JobRow | None:
    return db.scalar(
        select(JobRow)
        .where(JobRow.match_id == match_id, JobRow.status.in_(ACTIVE))
        .with_for_update()
    )


def finished_stages(db: Session, job_id: UUID) -> dict[str, str]:
    """Stage name -> where its output is stored."""
    rows = db.execute(
        select(ArtifactRow.stage, ArtifactRow.storage_key).where(
            ArtifactRow.job_id == job_id
        )
    )
    return {stage: key for stage, key in rows}


def stuck(db: Session, silent_since: datetime, waiting_since: datetime) -> list[JobRow]:
    """Jobs whose worker went silent, or whose message seems to be lost."""
    return list(
        db.scalars(
            select(JobRow)
            .where(
                JobRow.status.in_(ACTIVE),
                or_(
                    JobRow.waiting_since.is_(None)
                    & (JobRow.heartbeat_at < silent_since),
                    JobRow.waiting_since < waiting_since,
                ),
            )
            .with_for_update(skip_locked=True)
        )
    )
