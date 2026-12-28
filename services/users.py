"""The rules for accounts and login."""

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import config
from errors import AppError
from models import UserRow
from schemas import LoginIn, UserCreate
from security import DUMMY_HASH, hash_password, verify_password


def _find_by_email(db: Session, email: str) -> UserRow | None:
    return db.scalar(select(UserRow).where(UserRow.email == email.lower()))


def register(db: Session, data: UserCreate) -> UserRow:
    if data.role == "judge" and not config.ALLOW_JUDGE_SIGNUP:
        raise AppError(
            403, "role_not_allowed", "Judge accounts are created by an administrator"
        )
    taken = AppError(409, "email_taken", "Email already registered")
    if _find_by_email(db, data.email):
        raise taken
    row = UserRow(
        email=data.email.lower(),
        password_hash=hash_password(data.password),
        role=data.role,
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        # Two requests with the same email at the same moment: the database
        # unique index lets only one through.
        db.rollback()
        raise taken
    db.refresh(row)
    return row


def check_login(db: Session, data: LoginIn) -> UserRow:
    user = _find_by_email(db, data.email)
    # Always run one password check, even for an unknown email (same timing).
    password_ok = verify_password(
        data.password, user.password_hash if user else DUMMY_HASH
    )
    if user is None or not password_ok:
        raise AppError(401, "invalid_credentials", "Invalid email or password")
    return user
