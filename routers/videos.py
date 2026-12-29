from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from deps import get_current_user, get_db
from models import UserRow
from services import videos as service

router = APIRouter(prefix="/videos", tags=["videos"])


@router.get(
    "/{video_id}/thumbnail",
    response_class=Response,
    responses={200: {"content": {"image/jpeg": {}}}},
)
def thumbnail(
    video_id: UUID,
    timestamp_ms: Annotated[int, Query(ge=0, le=86_400_000)] = 0,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """One picture from the video, 640 pixels wide."""
    picture = service.thumbnail(db, video_id, user.id, timestamp_ms)
    return Response(
        picture,
        media_type="image/jpeg",
        headers={"Cache-Control": "private, max-age=3600"},
    )
