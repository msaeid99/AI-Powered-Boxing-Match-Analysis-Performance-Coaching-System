"""Scores on three levels that are never mixed:

1. the AI suggestion (written only by the worker, read-only here)
2. what a judge or coach thinks
3. the official score, copied from the official scorecard
"""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from errors import AppError
from models import (
    JudgeAssessmentRow,
    MatchRow,
    OfficialScoreRow,
    OfficiatingEventRow,
    UserRow,
)
from repositories import results as repo
from schemas import JudgeAssessmentIn, OfficialScoreIn, OfficiatingEventIn
from services import jobs, matches, results


def overview(db: Session, match_id: UUID, owner_id: UUID) -> dict:
    _, job, _ = results.latest(db, match_id, owner_id)
    suggestions = repo.round_assessments(db, job.id)
    referee = repo.officiating_events(db, match_id)
    derived = []
    for a in suggestions:
        if not a["suggested_score"]:
            continue
        deducted = {
            p: sum(
                e.points_deducted
                for e in referee
                if (e.round_number, e.player_id) == (a["round_number"], p)
            )
            for p in ("P1", "P2")
        }
        derived.append(
            {
                "round_number": a["round_number"],
                "score_p1": a["suggested_score"]["P1"] - deducted["P1"],
                "score_p2": a["suggested_score"]["P2"] - deducted["P2"],
                "deducted_p1": deducted["P1"],
                "deducted_p2": deducted["P2"],
            }
        )
    return {
        **results.info(job),
        "ai_round_assessments": suggestions,
        "judge_assessments": repo.judge_assessments(db, match_id),
        "official_scores": repo.official_scores(db, match_id),
        "officiating_events": referee,
        "derived_after_deductions": derived,
    }


def _open_round(
    db: Session, match_id: UUID, user: UserRow, round_number: int
) -> MatchRow:
    match = matches.get_match(db, match_id, user.id, lock=True)
    if user.role not in ("coach", "judge"):
        raise AppError(403, "role_not_allowed", "Only a coach or judge can do this")
    if not 1 <= round_number <= match.rounds_planned:
        raise AppError(
            422,
            "round_out_of_range",
            f"This match has {match.rounds_planned} planned rounds",
        )
    return match


def _save(db: Session, table, key: dict, values: dict):
    """Changes the existing row or adds a new one. The match is locked, so two
    requests cannot add the same row."""
    row = db.scalar(select(table).filter_by(**key))
    if row is None:
        row = table(**key)
        db.add(row)
    for name, value in values.items():
        setattr(row, name, value)
    db.commit()
    return row


def save_assessment(
    db: Session, match_id: UUID, user: UserRow, number: int, data: JudgeAssessmentIn
) -> JudgeAssessmentRow:
    _open_round(db, match_id, user, number)
    key = {"match_id": match_id, "round_number": number, "judge_user_id": user.id}
    return _save(db, JudgeAssessmentRow, key, data.model_dump())


def save_official(
    db: Session, match_id: UUID, user: UserRow, number: int, data: OfficialScoreIn
) -> OfficialScoreRow:
    _open_round(db, match_id, user, number)
    key = {
        "match_id": match_id,
        "round_number": number,
        "judge_label": data.judge_label,
    }
    values = data.model_dump(exclude={"judge_label", "notes"})
    return _save(db, OfficialScoreRow, key, {**values, "entered_by": user.id})


def add_event(
    db: Session, match_id: UUID, user: UserRow, number: int, data: OfficiatingEventIn
) -> tuple[OfficiatingEventRow, UUID | None]:
    match = _open_round(db, match_id, user, number)
    row = OfficiatingEventRow(
        match_id=match_id, round_number=number, entered_by=user.id, **data.model_dump()
    )
    db.add(row)
    rerun_job_id, message = jobs.inputs_changed(db, match)
    db.commit()
    jobs.send_later(message)
    return row, rerun_job_id


def delete_event(
    db: Session, match_id: UUID, user: UserRow, number: int, event_id: UUID
) -> None:
    match = _open_round(db, match_id, user, number)
    row = db.get(OfficiatingEventRow, event_id)
    if row is None or (row.match_id, row.round_number) != (match_id, number):
        raise AppError(404, "event_not_found", "Event not found")
    db.delete(row)
    _, message = jobs.inputs_changed(db, match)
    db.commit()
    jobs.send_later(message)
