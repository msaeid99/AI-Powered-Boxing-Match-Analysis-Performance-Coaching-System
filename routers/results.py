"""The results of the newest finished analysis of a match."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

import contracts
from deps import get_current_user, get_db
from models import UserRow
from schemas import (
    AnalyticsOut,
    CoachReportOut,
    EventsOut,
    MediaOut,
    RingMapOut,
    ScoringOut,
    SummaryOut,
)
from services import results as service
from services import ringmap, scoring

router = APIRouter(prefix="/matches/{match_id}/results", tags=["results"])


@router.get("/summary", response_model=SummaryOut)
def summary(
    match_id: UUID,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    return service.summary(db, match_id, user.id)


@router.get("/events", response_model=EventsOut)
def events(
    match_id: UUID,
    player_id: contracts.PlayerId | None = None,
    round_number: int | None = Query(default=None, ge=1, le=12),
    event_type: Literal["punch", "defense"] | None = None,
    punch_type: contracts.PunchType | None = None,
    outcome: contracts.Outcome | None = None,
    include: Literal["combinations"] | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    cursor: str | None = Query(default=None, max_length=300),
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """Punches and defenses, in the order they happened."""
    filters = {
        "player_id": player_id,
        "round_number": round_number,
        "event_type": event_type,
        "punch_type": punch_type,
        "outcome": outcome,
    }
    return service.events(
        db, match_id, user.id, filters, limit, cursor, include == "combinations"
    )


@router.get("/analytics", response_model=AnalyticsOut)
def analytics(
    match_id: UUID,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """The statistics M01 to M25, for the match and for every round."""
    return service.analytics(db, match_id, user.id)


@router.get("/scoring", response_model=ScoringOut)
def get_scoring(
    match_id: UUID,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """The AI suggestion, the judges and the official scores, in separate lists."""
    return scoring.overview(db, match_id, user.id)


@router.get("/coaching-report", response_model=CoachReportOut)
def coaching_report(
    match_id: UUID,
    player_id: contracts.PlayerId,
    lang: Literal["ar", "en"] = "ar",
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    return service.coach_report(db, match_id, user.id, player_id, lang)


@router.get("/ring-map", response_model=RingMapOut)
def get_ring_map(
    match_id: UUID,
    every_ms: int = Query(default=200, ge=40, le=5000),
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """The ring from above: where both boxers stood, one position every every_ms, and
    who held the centre. The numbers always use all positions."""
    return ringmap.ring_map(db, match_id, user.id, every_ms)


@router.get("/media", response_model=MediaOut)
def media(
    match_id: UUID,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """Links for watching the video. They work for 60 minutes."""
    return service.media(db, match_id, user.id)
