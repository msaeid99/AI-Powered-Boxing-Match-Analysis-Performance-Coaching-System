"""Database queries for analysis jobs."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from models import ArtifactRow, JobRow, MatchRow, ResultRow

ACTIVE = ("queued", "running", "retry_scheduled")


def find_owned(
    db: Session, job_id: UUID, owner_id: UUID, *, lock: bool = False
) -> JobRow | None:
    job = db.scalar(
        select(JobRow)
        .join(MatchRow, MatchRow.id == JobRow.match_id)
        .where(
            JobRow.id == job_id,
            MatchRow.owner_user_id == owner_id,
            MatchRow.deleted_at.is_(None),
        )
    )
    return lock_job(db, job_id) if job and lock else job


def lock_match(db: Session, match_id: UUID) -> MatchRow | None:
    return db.scalar(
        select(MatchRow)
        .where(MatchRow.id == match_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def lock_job(db: Session, job_id: UUID) -> JobRow | None:
    """Always the match first, then the job. Two programs that lock in different
    orders could wait for each other forever."""
    match_id = db.scalar(select(JobRow.match_id).where(JobRow.id == job_id))
    if match_id is None:
        return None
    lock_match(db, match_id)
    return db.scalar(
        select(JobRow)
        .where(JobRow.id == job_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def latest_with_results(db: Session, match_id: UUID) -> JobRow | None:
    return db.scalar(
        select(JobRow)
        .join(ResultRow, ResultRow.job_id == JobRow.id)
        .where(JobRow.match_id == match_id, JobRow.status == "succeeded")
        .order_by(JobRow.finished_at.desc())
        .limit(1)
    )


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


def artifacts(db: Session, job_id: UUID) -> list[ArtifactRow]:
    return list(db.scalars(select(ArtifactRow).where(ArtifactRow.job_id == job_id)))


def stuck(db: Session, silent_since: datetime, waiting_since: datetime) -> list[UUID]:
    """Jobs whose worker went silent, or whose message seems to be lost."""
    return list(
        db.scalars(
            select(JobRow.id).where(
                JobRow.status.in_(ACTIVE),
                or_(
                    JobRow.waiting_since.is_(None)
                    & (JobRow.heartbeat_at < silent_since),
                    JobRow.waiting_since < waiting_since,
                ),
            )
        )
    )
