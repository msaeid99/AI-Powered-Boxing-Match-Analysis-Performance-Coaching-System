"""Questions and complaints from the website."""

from sqlalchemy.orm import Session

import config
from models import ContactMessageRow, UserRow
from schemas import ContactIn
from services import ratelimit


def save(
    db: Session, user: UserRow | None, data: ContactIn, address: str
) -> tuple[str, str, str, str]:
    """Saves it first, so nothing is lost if the email does not arrive. Returns
    the email to send: to, subject, text, and whom to answer."""
    ratelimit.check(f"contact:{address}", config.CONTACT_PER_MINUTE)
    row = ContactMessageRow(user_id=user.id if user else None, **data.model_dump())
    db.add(row)
    db.commit()
    to = config.SUPPORT_EMAIL or "SUPPORT_EMAIL is not set in .env"
    text = f"From: {row.name} <{row.email}>\nNumber: {row.id}\n\n{row.message}\n"
    return to, f"Boxing Analysis: {row.topic}", text, row.email
