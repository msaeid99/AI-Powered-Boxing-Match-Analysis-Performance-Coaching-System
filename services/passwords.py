"""Forgot password: a link by email that works once and only for 30 minutes."""

import hashlib
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

import config
from errors import AppError
from models import PasswordResetRow, UserRow
from security import hash_password, hash_token, new_token
from services import ratelimit, users

SUBJECT = "Reset your password | تغيير كلمة المرور"
TEXT = """Somebody asked to change the password of your Boxing Analysis account.
Open this link within {minutes} minutes to choose a new one:

{link}

If this was not you, ignore this email. Your password stays the same.

طُلب تغيير كلمة المرور الخاصة بحسابك. افتح الرابط أعلاه خلال {minutes} دقيقة.
إذا لم تطلب ذلك، فتجاهل هذه الرسالة وستبقى كلمة المرور كما هي.
"""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def request(db: Session, email: str, address: str) -> tuple[str, str, str] | None:
    """Returns the email to send, or None. The caller must answer the same in both
    cases, otherwise this would tell strangers who has an account."""
    hashed = hashlib.sha256(email.lower().encode()).hexdigest()
    ratelimit.check(f"reset:{address}", config.RESET_REQUESTS_PER_MINUTE)
    ratelimit.check(f"reset-email:{hashed}", config.RESET_REQUESTS_PER_EMAIL)

    user = users.find_by_email(db, email)
    if user is None:
        return None
    db.execute(  # tidy up
        delete(PasswordResetRow).where(
            PasswordResetRow.user_id == user.id,
            PasswordResetRow.created_at < _now() - timedelta(days=1),
        )
    )
    recent = db.scalar(
        select(func.count())
        .select_from(PasswordResetRow)
        .where(
            PasswordResetRow.user_id == user.id,
            PasswordResetRow.created_at > _now() - timedelta(hours=1),
        )
    )
    if recent and recent >= config.RESET_EMAILS_PER_HOUR:
        db.commit()
        return None
    token = new_token()
    db.add(
        PasswordResetRow(
            user_id=user.id,
            token_hash=hash_token(token),
            expires_at=_now() + timedelta(minutes=config.RESET_MINUTES),
        )
    )
    db.commit()
    # After the "#", so browsers never send the token to any server or log.
    link = f"{config.WEB_APP_URL}/reset-password#token={token}"
    return user.email, SUBJECT, TEXT.format(link=link, minutes=config.RESET_MINUTES)


def confirm(db: Session, token: str, new_password: str, address: str) -> None:
    ratelimit.check(f"reset-confirm:{address}", config.RESET_CONFIRMS_PER_MINUTE)
    row = db.scalar(
        select(PasswordResetRow)
        .where(
            PasswordResetRow.token_hash == hash_token(token),
            PasswordResetRow.expires_at > _now(),
        )
        .with_for_update()
    )
    if row is None:
        raise AppError(
            400, "invalid_reset_token", "This link was used or is too old. Ask again"
        )
    user = db.get_one(UserRow, row.user_id)
    user.password_hash = hash_password(new_password)
    users.end_all_logins(db, user)  # also deletes this link, so it works once
    db.commit()
