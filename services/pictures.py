"""The profile picture of a user."""

import io
from datetime import datetime, timezone
from uuid import UUID

from PIL import Image, ImageOps
from sqlalchemy.orm import Session

import config
import storage
from errors import AppError
from models import UserRow
from services import ratelimit

SIZE = 512
# A small file can hold a huge picture that fills the memory. Phones make up to
# 200 megapixels, but the pictures they send are far smaller.
MAX_PIXELS = 50_000_000


def _path(user_id: UUID) -> str:
    return f"users/{user_id}/picture.jpg"


def _clean(data: bytes) -> bytes:
    """A square JPEG. Drawing it again leaves out everything else in the file, also
    the place where the phone took it."""
    try:
        with Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as picture:
            if picture.width * picture.height > MAX_PIXELS:
                raise AppError(413, "picture_too_large", "The picture is too large")
            picture.draft("RGB", (SIZE * 2, SIZE * 2))  # reads a big JPEG faster
            turned = ImageOps.exif_transpose(picture).convert("RGBA")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise AppError(
            415, "not_a_picture", "Send a JPEG, PNG or WebP picture"
        ) from None
    # Faces are usually a little above the middle.
    square = ImageOps.fit(turned, (SIZE, SIZE), centering=(0.5, 0.35))
    page = Image.new("RGB", square.size, "white")  # behind see-through parts
    page.paste(square, mask=square.getchannel("A"))
    out = io.BytesIO()
    page.save(out, "JPEG", quality=88)
    return out.getvalue()


def save(db: Session, user: UserRow, data: bytes) -> UserRow:
    ratelimit.check(f"picture:{user.id}", config.PICTURES_PER_MINUTE)
    storage.write(_path(user.id), _clean(data), "image/jpeg")
    user.picture_at = datetime.now(timezone.utc)
    db.commit()
    return user


def read(user: UserRow) -> bytes:
    picture = storage.read(_path(user.id)) if user.picture_at else None
    if picture is None:
        raise AppError(404, "picture_not_found", "There is no picture")
    return picture


def remove(db: Session, user: UserRow) -> UserRow:
    storage.delete(_path(user.id))
    user.picture_at = None
    db.commit()
    return user
