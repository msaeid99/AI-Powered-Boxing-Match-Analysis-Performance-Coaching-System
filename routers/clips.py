"""The key moments of a match, and short videos of them."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from deps import get_current_user, get_db
from models import UserRow
from schemas import ClipIn, ClipOut, MomentsOut
from services import clips, ringmap

router = APIRouter(prefix="/matches/{match_id}", tags=["clips"])


@router.get("/results/moments", response_model=MomentsOut)
def get_moments(
    match_id: UUID,
    limit: int = Query(default=8, ge=1, le=50),
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """The clearest moments, found in the ring map: a boxer is stuck near the ropes,
    or pushes the other one back. In the order of the fight."""
    return ringmap.moments(db, match_id, user.id, limit)


@router.post("/clips", response_model=ClipOut)
def make_clip(
    match_id: UUID,
    data: ClipIn,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """A short video to watch or save, for example of a moment (send its clip_start_ms
    and clip_end_ms). The first time takes a few seconds."""
    return clips.make(db, match_id, user.id, data.start_ms, data.end_ms)
