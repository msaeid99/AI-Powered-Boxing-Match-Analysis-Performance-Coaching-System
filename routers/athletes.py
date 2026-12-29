"""Your boxers, their numbers over time, and comparing two of your matches."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from deps import get_current_user, get_db
from models import UserRow
from repositories import athletes as repo
from schemas import AthleteIn, AthleteOut, CompareOut, HistoryOut
from services import athletes as service

router = APIRouter(tags=["athletes"])


@router.post("/athletes", response_model=AthleteOut, status_code=201)
def create_athlete(
    data: AthleteIn,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    return service.create(db, user.id, data.display_name)


@router.get("/athletes", response_model=list[AthleteOut])
def list_athletes(
    db: Session = Depends(get_db), user: UserRow = Depends(get_current_user)
):
    """In alphabetical order."""
    return repo.list_owned(db, user.id)


@router.patch("/athletes/{athlete_id}", response_model=AthleteOut)
def rename_athlete(
    athlete_id: UUID,
    data: AthleteIn,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    return service.rename(db, athlete_id, user.id, data.display_name)


@router.delete("/athletes/{athlete_id}", status_code=204)
def delete_athlete(
    athlete_id: UUID,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """The matches stay, only without the connection to this athlete."""
    service.delete(db, athlete_id, user.id)


@router.get("/athletes/{athlete_id}/history", response_model=HistoryOut)
def athlete_history(
    athlete_id: UUID,
    metric_key: str = Query(pattern=r"^M(0[1-9]|1\d|2[0-5])$", examples=["M01"]),
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """One statistic (M01 to M25) in every analyzed match of this boxer, for a
    chart. Always show the warnings to the user."""
    return service.history(db, athlete_id, user.id, metric_key)


@router.get("/matches/compare", response_model=CompareOut)
def compare_matches(
    a: UUID = Query(description="The earlier match"),
    b: UUID = Query(description="The later match"),
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """How the boxer changed from match a to match b. The same athlete must be
    connected to both. Always show the warnings to the user."""
    return service.compare(db, a, b, user.id)
