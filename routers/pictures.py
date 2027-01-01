"""Your profile picture."""

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

import config
from deps import get_current_user, get_db
from errors import AppError
from models import UserRow
from schemas import UserOut
from services import pictures as service

router = APIRouter(prefix="/users/me/picture", tags=["auth"])


async def picture_in(request: Request) -> bytes:
    """Reads the file, and stops as soon as it is too large."""
    data = bytearray()
    async for piece in request.stream():
        data += piece
        if len(data) > config.MAX_PICTURE_SIZE:
            raise AppError(413, "picture_too_large", "The picture is larger than 10 MB")
    return bytes(data)


FILE = {"schema": {"type": "string", "format": "binary"}}


@router.put(
    "",
    response_model=UserOut,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {f"image/{kind}": FILE for kind in ("jpeg", "png", "webp")},
        }
    },
)
def save_picture(
    user: UserRow = Depends(get_current_user),
    data: bytes = Depends(picture_in),
    db: Session = Depends(get_db),
):
    """The body is the file itself, not JSON. It is cut to a square."""
    return service.save(db, user, data)


@router.get(
    "",
    response_class=Response,
    responses={200: {"content": {"image/jpeg": {}}}},
)
def my_picture(user: UserRow = Depends(get_current_user)):
    """512 x 512 pixels."""
    return Response(
        service.read(user),
        media_type="image/jpeg",
        headers={"Cache-Control": "private, no-cache"},
    )


@router.delete("", response_model=UserOut)
def remove_picture(
    user: UserRow = Depends(get_current_user), db: Session = Depends(get_db)
):
    return service.remove(db, user)
