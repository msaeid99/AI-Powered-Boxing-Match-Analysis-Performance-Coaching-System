"""The coach corrects the AI. The AI result itself is never changed: a correction is
saved next to it, and becomes training data if the user allowed that."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from errors import AppError
from models import CorrectionRow, EventRow, UserRow
from schemas import CorrectionIn, MissedEventIn
from services import matches, results


def _allowed(user: UserRow) -> None:
    if user.role not in ("coach", "judge"):
        raise AppError(403, "role_not_allowed", "Only a coach or judge can do this")


def _save(db: Session, key: dict, values: dict) -> CorrectionRow:
    """One correction per moment: a second one replaces the first. The match is
    locked, so two requests cannot both add a row."""
    row = db.scalar(select(CorrectionRow).filter_by(**key))
    if row is None:
        row = CorrectionRow(**key)
        db.add(row)
    for name, value in values.items():
        setattr(row, name, value)
    db.commit()
    return row


def correct(
    db: Session, match_id: UUID, user: UserRow, event_id: UUID, data: CorrectionIn
) -> CorrectionRow:
    matches.get_match(db, match_id, user.id, lock=True)
    _allowed(user)
    _, job, _ = results.latest(db, match_id, user.id)
    event = db.get(EventRow, event_id)
    if event is None or event.job_id != job.id:
        raise AppError(404, "event_not_found", "This is not in the newest results")

    given = data.changes()
    wrong_kind = given.keys() - {"player_id"} - FIELDS[event.event_type]
    if wrong_kind:
        raise AppError(
            422,
            "field_not_allowed",
            f"A {event.event_type} has no {', '.join(sorted(wrong_kind))}",
        )
    changed = {k: v for k, v in given.items() if event.document[k] != v}
    if data.verdict == "wrong" and not changed:
        raise AppError(422, "nothing_changed", "Say what is different")
    key = {
        "match_id": match_id,
        "event_type": event.event_type,
        "player_id": event.player_id,
        "time_ms": event.peak_ms,
    }
    values = {
        "verdict": data.verdict,
        "original": event.document,
        "correct": changed,
        "note": data.note,
        "pipeline_release": job.pipeline_release,
        "corrected_by": user.id,
    }
    return _save(db, key, values)


FIELDS = {
    "punch": {"punch_type", "outcome", "target_zone"},
    "defense": {"defense_type"},
}


def add_missed(
    db: Session, match_id: UUID, user: UserRow, data: MissedEventIn
) -> CorrectionRow:
    """Something that happened but that the AI did not see."""
    matches.get_match(db, match_id, user.id, lock=True)
    _allowed(user)
    key = {
        "match_id": match_id,
        "event_type": data.event_type,
        "player_id": data.player_id,
        "time_ms": data.time_ms,
    }
    found = db.scalar(select(CorrectionRow).filter_by(**key))
    if found and found.verdict != "missed":
        raise AppError(
            409, "already_corrected", "The AI saw this one. Correct that event instead"
        )
    values = {
        "verdict": "missed",
        "original": None,
        "correct": data.model_dump(include=FIELDS[data.event_type], exclude_none=True),
        "note": data.note,
        "pipeline_release": None,
        "corrected_by": user.id,
    }
    return _save(db, key, values)


def list_all(db: Session, match_id: UUID, owner_id: UUID) -> list[CorrectionRow]:
    matches.get_match(db, match_id, owner_id)
    return list(
        db.scalars(
            select(CorrectionRow)
            .where(CorrectionRow.match_id == match_id)
            .order_by(CorrectionRow.time_ms, CorrectionRow.id)
        )
    )


def undo(db: Session, match_id: UUID, user: UserRow, correction_id: UUID) -> None:
    matches.get_match(db, match_id, user.id, lock=True)
    _allowed(user)
    row = db.get(CorrectionRow, correction_id)
    if row is None or row.match_id != match_id:
        raise AppError(404, "correction_not_found", "Correction not found")
    db.delete(row)
    db.commit()
