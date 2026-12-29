"""Database queries for athletes."""

from typing import NamedTuple
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from models import AthleteRow, JobRow, MatchRow, ParticipantRow, ResultRow

HISTORY_LIMIT = 100


class Analyzed(NamedTuple):
    """One boxer in one match, with the newest results of that match."""

    match: MatchRow
    player_id: str
    job: JobRow
    result: ResultRow


def find_owned(db: Session, athlete_id: UUID, owner_id: UUID) -> AthleteRow | None:
    return db.scalar(
        select(AthleteRow).where(
            AthleteRow.id == athlete_id, AthleteRow.owner_user_id == owner_id
        )
    )


def list_owned(db: Session, owner_id: UUID) -> list[AthleteRow]:
    return list(
        db.scalars(
            select(AthleteRow)
            .where(AthleteRow.owner_user_id == owner_id)
            .order_by(func.lower(AthleteRow.display_name), AthleteRow.id)
        )
    )


def analyzed_matches(db: Session, owner_id: UUID, athlete_id: UUID) -> list[Analyzed]:
    """The matches of this boxer that have results, the newest 100."""
    newest = (
        select(
            JobRow.id,
            func.row_number()
            .over(partition_by=JobRow.match_id, order_by=JobRow.finished_at.desc())
            .label("place"),
        )
        .join(ResultRow, ResultRow.job_id == JobRow.id)
        .join(ParticipantRow, ParticipantRow.match_id == JobRow.match_id)
        .where(ParticipantRow.athlete_id == athlete_id, JobRow.status == "succeeded")
        .subquery()
    )
    rows = db.execute(
        select(MatchRow, ParticipantRow.player_id, JobRow, ResultRow)
        .join(ParticipantRow, ParticipantRow.match_id == MatchRow.id)
        .join(JobRow, JobRow.match_id == MatchRow.id)
        .join(ResultRow, ResultRow.job_id == JobRow.id)
        .join(newest, newest.c.id == JobRow.id)
        .where(
            newest.c.place == 1,
            ParticipantRow.athlete_id == athlete_id,
            MatchRow.owner_user_id == owner_id,
            MatchRow.deleted_at.is_(None),
        )
        .order_by(MatchRow.created_at.desc(), MatchRow.id)
        .limit(HISTORY_LIMIT)
    )
    return [Analyzed(*row) for row in rows]
