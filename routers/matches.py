"""Match endpoints. Every one works only on the logged-in user's own matches."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from deps import get_current_user, get_db
from models import UserRow
from schemas import (
    AthleteLink,
    MatchCreate,
    MatchOut,
    MatchPage,
    PlayerId,
    RingCorners,
    RoundsIn,
    RoundsOut,
    SeedsIn,
    SeedsOut,
)
from services import matches as service
from services import ringmap

router = APIRouter(prefix="/matches", tags=["matches"])


@router.post("", response_model=MatchOut, status_code=201)
def create_match(
    data: MatchCreate,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    return service.create_match(db, user.id, data)


@router.get("", response_model=MatchPage)
def list_matches(
    limit: int = Query(default=50, ge=1, le=100),
    cursor: str | None = Query(default=None, max_length=200),
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """Newest first."""
    items, next_cursor = service.list_matches(db, user.id, limit, cursor)
    return {"items": items, "next_cursor": next_cursor}


@router.get("/{match_id}", response_model=MatchOut)
def get_match(
    match_id: UUID,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    return service.get_match(db, match_id, user.id)


@router.delete("/{match_id}", status_code=204)
def delete_match(
    match_id: UUID,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """Soft delete: the match disappears for the user but is still stored."""
    service.delete_match(db, match_id, user.id)


@router.put("/{match_id}/rounds", response_model=RoundsOut)
def replace_rounds(
    match_id: UUID,
    data: RoundsIn,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """Replaces all round times. If the match was already analyzed, the results are
    calculated again: follow rerun_job_id."""
    rounds, rerun_job_id = service.replace_rounds(db, match_id, user.id, data)
    return {"rounds": rounds, "rerun_job_id": rerun_job_id}


@router.put("/{match_id}/identity-seeds", response_model=SeedsOut)
def replace_seeds(
    match_id: UUID,
    data: SeedsIn,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """Where each boxer is on a video frame. Replaces earlier seeds."""
    return {"seeds": service.replace_seeds(db, match_id, user.id, data)}


@router.put("/{match_id}/participants/{player_id}/athlete", response_model=MatchOut)
def link_athlete(
    match_id: UUID,
    player_id: PlayerId,
    data: AthleteLink,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """Says who this boxer is in your athletes list. Works before and after the
    analysis."""
    return service.link_athlete(db, match_id, user.id, player_id, data.athlete_id)


@router.put("/{match_id}/ring-corners", response_model=RingCorners)
def save_ring_corners(
    match_id: UUID,
    data: RingCorners,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """The four floor corners of the ring on a video frame, from 0 to 1. The AI needs
    them for the ring map. A corner outside the picture may be below 0 or above 1."""
    return ringmap.save_corners(db, match_id, user.id, data)


@router.get("/{match_id}/ring-corners", response_model=RingCorners)
def get_ring_corners(
    match_id: UUID,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    return ringmap.read_corners(db, match_id, user.id)


@router.get("/{match_id}/identity-seeds", response_model=SeedsOut)
def get_seeds(
    match_id: UUID,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    return {"seeds": service.read_seeds(service.get_match(db, match_id, user.id))}
