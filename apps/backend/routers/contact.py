"""Questions and complaints. Works without an account."""

from fastapi import APIRouter, BackgroundTasks, Depends
from sqlalchemy.orm import Session

import config
import mailer
from deps import get_db, get_user_if_logged_in
from models import UserRow
from routers.auth import address_of
from schemas import ContactIn
from services import contact as service

router = APIRouter(tags=["contact"])


@router.post("/contact", status_code=202)
def send_message(
    data: ContactIn,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    user: UserRow | None = Depends(get_user_if_logged_in),
    address: str = Depends(address_of),
) -> None:
    """Saved in the database, and sent to SUPPORT_EMAIL."""
    email = service.save(db, user, data, address)
    if config.SUPPORT_EMAIL or not config.SMTP_HOST:
        background.add_task(mailer.send, *email)
