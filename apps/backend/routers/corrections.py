"""The coach corrects single punches and defenses of the AI."""

from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from deps import get_current_user, get_db
from models import UserRow
from schemas import CorrectionIn, CorrectionOut, MissedEventIn
from services import corrections as service

router = APIRouter(prefix="/matches/{match_id}", tags=["corrections"])


@router.put("/results/events/{event_id}/correction", response_model=CorrectionOut)
def correct_event(
    match_id: UUID,
    event_id: UUID,
    data: CorrectionIn,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """Says whether the AI was right about this event. Send it again to change it.
    The AI result and the statistics stay as they are."""
    return service.correct(db, match_id, user, event_id, data)


@router.post("/corrections", response_model=CorrectionOut, status_code=201)
def add_missed_event(
    match_id: UUID,
    data: MissedEventIn,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """Something the AI did not see."""
    return service.add_missed(db, match_id, user, data)


@router.get("/corrections", response_model=list[CorrectionOut])
def list_corrections(
    match_id: UUID,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """All corrections of this match, in the order of the fight."""
    return service.list_all(db, match_id, user.id)


@router.delete("/corrections/{correction_id}", status_code=204)
def undo_correction(
    match_id: UUID,
    correction_id: UUID,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    service.undo(db, match_id, user, correction_id)
