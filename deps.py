"""Things endpoints ask for with Depends(...)."""

from uuid import UUID

import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

import config
from db import SessionLocal
from errors import AppError
from models import UserRow
from security import decode_access_token
from services import ratelimit

bearer = HTTPBearer()
maybe_bearer = HTTPBearer(auto_error=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_current_user(
    creds: HTTPAuthorizationCredentials = Depends(bearer),
    db: Session = Depends(get_db),
) -> UserRow:
    try:
        payload = decode_access_token(creds.credentials)
        user_id = UUID(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise AppError(401, "invalid_token", "Invalid or expired token") from None
    ratelimit.check(f"user:{user_id}", config.REQUESTS_PER_MINUTE)
    user = db.get(UserRow, user_id)
    if user is None:
        raise AppError(401, "invalid_token", "Invalid or expired token")
    return user


def get_user_if_logged_in(
    creds: HTTPAuthorizationCredentials | None = Depends(maybe_bearer),
    db: Session = Depends(get_db),
) -> UserRow | None:
    return get_current_user(creds, db) if creds else None
