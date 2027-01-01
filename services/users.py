"""The rules for accounts and login."""

import hashlib
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import config
from errors import AppError
from models import PasswordResetRow, RefreshTokenRow, UserRow
from schemas import LoginIn, UserChange, UserCreate
from security import (
    DUMMY_HASH,
    create_access_token,
    hash_password,
    hash_token,
    new_token,
    verify_password,
)
from services import ratelimit

# What a user tells about himself. All of it is optional for the API.
ABOUT = ("birth_date", "gender", "nationality", "gym", "favorite_boxer")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def find_by_email(db: Session, email: str) -> UserRow | None:
    return db.scalar(select(UserRow).where(UserRow.email == email.lower()))


def register(db: Session, data: UserCreate, address: str) -> UserRow:
    ratelimit.check(f"register:{address}", config.REGISTRATIONS_PER_MINUTE)
    if data.role == "judge" and not config.ALLOW_JUDGE_SIGNUP:
        raise AppError(
            403, "role_not_allowed", "Judge accounts are created by an administrator"
        )
    taken = AppError(409, "email_taken", "Email already registered")
    if find_by_email(db, data.email):
        raise taken
    row = UserRow(
        email=data.email.lower(),
        password_hash=hash_password(data.password),
        role=data.role,
        **data.model_dump(include={"display_name", *ABOUT}),
        terms_version=data.terms_version,
        terms_accepted_at=_now() if data.terms_version else None,
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        # Two requests with the same email at the same moment: the database
        # unique index lets only one through.
        db.rollback()
        raise taken from None
    db.refresh(row)
    return row


def login(db: Session, data: LoginIn, address: str) -> dict:
    # The email is hashed so that Valkey does not hold a list of emails.
    email = hashlib.sha256(data.email.lower().encode()).hexdigest()
    ratelimit.check(f"login:{address}", config.LOGINS_PER_ADDRESS)
    ratelimit.check(f"login:{address}:{email}", config.LOGINS_PER_MINUTE)

    user = find_by_email(db, data.email)
    # Always run one password check, even for an unknown email (same timing).
    password_ok = verify_password(
        data.password, user.password_hash if user else DUMMY_HASH
    )
    if user is None or not password_ok:
        raise AppError(401, "invalid_credentials", "Invalid email or password")
    db.execute(  # tidy up: tokens that ended long ago
        delete(RefreshTokenRow).where(
            RefreshTokenRow.user_id == user.id, RefreshTokenRow.expires_at < _now()
        )
    )
    tokens = _new_tokens(db, user, family_id=uuid4())
    db.commit()
    return tokens


def _new_tokens(db: Session, user: UserRow, family_id: UUID) -> dict:
    refresh_token = new_token()
    db.add(
        RefreshTokenRow(
            user_id=user.id,
            family_id=family_id,
            token_hash=hash_token(refresh_token),
            expires_at=_now() + timedelta(days=config.REFRESH_TOKEN_DAYS),
        )
    )
    return {
        "access_token": create_access_token(str(user.id), user.role),
        "refresh_token": refresh_token,
        "expires_in": config.ACCESS_TOKEN_MINUTES * 60,
    }


def _find_token(db: Session, token: str) -> RefreshTokenRow | None:
    return db.scalar(
        select(RefreshTokenRow)
        .where(RefreshTokenRow.token_hash == hash_token(token))
        .with_for_update()
    )


def _revoke(db: Session, condition) -> None:
    db.execute(
        update(RefreshTokenRow)
        .where(condition, RefreshTokenRow.revoked_at.is_(None))
        .values(revoked_at=_now())
    )


def refresh(db: Session, token: str) -> dict:
    row = _find_token(db, token)
    if row is None:
        raise AppError(401, "invalid_token", "Log in again")
    if row.revoked_at:
        # An old token came back. Either the thief or the owner has the new one,
        # and we cannot know who, so this login ends for both.
        _revoke(db, RefreshTokenRow.family_id == row.family_id)
        db.commit()
        raise AppError(401, "token_reuse_detected", "Log in again")
    expires_at = row.expires_at
    if expires_at.tzinfo is None:  # SQLite (used in tests) forgets the time zone
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at < _now():
        raise AppError(401, "invalid_token", "Log in again")
    row.revoked_at = _now()
    tokens = _new_tokens(db, db.get_one(UserRow, row.user_id), row.family_id)
    db.commit()
    return tokens


def logout(db: Session, token: str) -> None:
    row = _find_token(db, token)
    if row:
        _revoke(db, RefreshTokenRow.family_id == row.family_id)
        db.commit()


def end_all_logins(db: Session, user: UserRow) -> None:
    """After a new password: every device must log in again, and links to choose a
    password that are still on their way stop working."""
    _revoke(db, RefreshTokenRow.user_id == user.id)
    db.execute(delete(PasswordResetRow).where(PasswordResetRow.user_id == user.id))


def change(db: Session, user: UserRow, data: UserChange) -> UserRow:
    if data.new_password:
        ratelimit.check(f"password:{user.id}", config.LOGINS_PER_MINUTE)
        if not verify_password(data.current_password or "", user.password_hash):
            raise AppError(403, "wrong_password", "The current password is wrong")
        user.password_hash = hash_password(data.new_password)
        end_all_logins(db, user)
    if data.display_name:
        user.display_name = data.display_name
    for name in ABOUT:
        value = getattr(data, name)
        if value is not None:
            setattr(user, name, value or None)  # "" clears a text
    if data.terms_version and data.terms_version != user.terms_version:
        user.terms_version, user.terms_accepted_at = data.terms_version, _now()
    if data.allow_training is not None:
        user.allow_training = data.allow_training
    db.commit()
    return user
