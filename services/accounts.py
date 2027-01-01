"""Deleting an account with everything in it. This cannot be undone."""

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

import config
import storage
from errors import AppError
from models import AthleteRow, MatchRow, UploadRow, UserRow
from security import verify_password
from services import ratelimit


def delete_account(db: Session, user: UserRow, password: str) -> None:
    ratelimit.check(f"password:{user.id}", config.LOGINS_PER_MINUTE)
    if not verify_password(password, user.password_hash):
        raise AppError(403, "wrong_password", "The password is wrong")
    user_id = user.id
    # Also the matches the user deleted before: their videos are still stored.
    matches = list(
        db.scalars(
            select(MatchRow.id)
            .where(MatchRow.owner_user_id == user_id)
            .with_for_update()
        )
    )
    unfinished = db.execute(
        select(UploadRow.storage_key, UploadRow.storage_upload_id).where(
            UploadRow.match_id.in_(matches), UploadRow.status == "active"
        )
    )
    # Files first. If storage does not answer, nothing in the database has changed
    # and the user can simply try again.
    for key, upload_id in unfinished:
        storage.cancel_upload(key, upload_id)
    for match_id in matches:
        storage.delete_folder(f"matches/{match_id}/")

    storage.delete_folder(f"users/{user_id}/")  # his picture

    # The database removes the rest of each match by itself (videos, jobs, results,
    # scores, corrections, share links). A worker that is busy with one stops.
    db.execute(delete(MatchRow).where(MatchRow.owner_user_id == user_id))
    db.execute(delete(AthleteRow).where(AthleteRow.owner_user_id == user_id))
    db.execute(delete(UserRow).where(UserRow.id == user_id))
    db.commit()
