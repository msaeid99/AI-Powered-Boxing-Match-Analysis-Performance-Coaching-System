"""Database queries for results and scores."""

from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from models import (
    EventRow,
    JudgeAssessmentRow,
    OfficialScoreRow,
    OfficiatingEventRow,
    RoundAssessmentRow,
)


def events(
    db: Session, job_id: UUID, filters: dict, count: int, after: tuple | None
) -> list[EventRow]:
    query = select(EventRow).where(EventRow.job_id == job_id)
    for name, value in filters.items():
        if value is not None:
            query = query.where(getattr(EventRow, name) == value)
    if after:
        peak_ms, event_id = after
        query = query.where(
            or_(
                EventRow.peak_ms > peak_ms,
                and_(EventRow.peak_ms == peak_ms, EventRow.event_id > event_id),
            )
        )
    query = query.order_by(EventRow.peak_ms, EventRow.event_id).limit(count)
    return list(db.scalars(query))


def round_assessments(db: Session, job_id: UUID) -> list[dict]:
    return list(
        db.scalars(
            select(RoundAssessmentRow.document)
            .where(RoundAssessmentRow.job_id == job_id)
            .order_by(RoundAssessmentRow.round_number)
        )
    )


def _of_match(db: Session, table, match_id: UUID, *order):
    return list(
        db.scalars(select(table).where(table.match_id == match_id).order_by(*order))
    )


def judge_assessments(db: Session, match_id: UUID) -> list[JudgeAssessmentRow]:
    t = JudgeAssessmentRow
    return _of_match(db, t, match_id, t.round_number, t.created_at)


def official_scores(db: Session, match_id: UUID) -> list[OfficialScoreRow]:
    t = OfficialScoreRow
    return _of_match(db, t, match_id, t.round_number, t.judge_label)


def officiating_events(db: Session, match_id: UUID) -> list[OfficiatingEventRow]:
    t = OfficiatingEventRow
    return _of_match(db, t, match_id, t.time_ms, t.created_at)
