"""Scores entered by people. The AI has no way to call these."""

from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from deps import get_current_user, get_db
from models import UserRow
from schemas import (
    JudgeAssessmentIn,
    JudgeAssessmentOut,
    OfficialScoreIn,
    OfficialScoreOut,
    OfficiatingEventCreated,
    OfficiatingEventIn,
    OfficiatingEventOut,
)
from services import scoring as service

router = APIRouter(prefix="/matches/{match_id}/rounds/{round_number}", tags=["scoring"])


@router.put("/judge-assessment", response_model=JudgeAssessmentOut)
def judge_assessment(
    match_id: UUID,
    round_number: int,
    data: JudgeAssessmentIn,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """Your own score for this round. Sending it again changes it."""
    return service.save_assessment(db, match_id, user, round_number, data)


@router.put("/official-score", response_model=OfficialScoreOut)
def official_score(
    match_id: UUID,
    round_number: int,
    data: OfficialScoreIn,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """Copied from the official scorecard, one for each judge J1 to J5."""
    return service.save_official(db, match_id, user, round_number, data)


@router.post(
    "/officiating-events", response_model=OfficiatingEventCreated, status_code=201
)
def add_officiating_event(
    match_id: UUID,
    round_number: int,
    data: OfficiatingEventIn,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """A decision of the referee. The results are calculated again after it."""
    row, rerun_job_id = service.add_event(db, match_id, user, round_number, data)
    fields = OfficiatingEventOut.model_validate(row).model_dump()
    return {**fields, "rerun_job_id": rerun_job_id}


@router.delete("/officiating-events/{event_id}", status_code=204)
def delete_officiating_event(
    match_id: UUID,
    round_number: int,
    event_id: UUID,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """For an event entered by mistake."""
    service.delete_event(db, match_id, user, round_number, event_id)
