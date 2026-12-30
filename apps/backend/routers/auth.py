from fastapi import APIRouter, BackgroundTasks, Depends, Request
from sqlalchemy.orm import Session

import mailer
from deps import get_current_user, get_db
from models import UserRow
from schemas import (
    DeleteAccountIn,
    LoginIn,
    RefreshIn,
    ResetConfirmIn,
    ResetRequestIn,
    TokenOut,
    UserChange,
    UserCreate,
    UserOut,
)
from services import accounts, passwords
from services import users as service

router = APIRouter(tags=["auth"])


def address_of(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@router.post("/auth/register", response_model=UserOut, status_code=201)
def register(
    data: UserCreate,
    db: Session = Depends(get_db),
    address: str = Depends(address_of),
):
    return service.register(db, data, address)


@router.post("/auth/login", response_model=TokenOut)
def login(
    data: LoginIn,
    db: Session = Depends(get_db),
    address: str = Depends(address_of),
):
    return service.login(db, data, address)


@router.post("/auth/refresh", response_model=TokenOut)
def refresh(data: RefreshIn, db: Session = Depends(get_db)):
    """New tokens without a password. The old refresh token stops working, and
    using it again ends the login (token_reuse_detected)."""
    return service.refresh(db, data.refresh_token)


@router.post("/auth/logout", status_code=204)
def logout(data: RefreshIn, db: Session = Depends(get_db)):
    """Ends this login. Other devices stay logged in."""
    service.logout(db, data.refresh_token)


@router.post("/auth/password-reset", status_code=202)
def ask_for_reset(
    data: ResetRequestIn,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    address: str = Depends(address_of),
):
    """Forgot password: sends a link by email. The answer is the same if nobody has
    this email, so show "if this account exists, we sent you an email"."""
    email = passwords.request(db, data.email, address)
    if email:
        # After the answer, so a slow mail server does not show who has an account.
        background.add_task(mailer.send, *email)
    return {}


@router.post("/auth/password-reset/confirm", status_code=204)
def confirm_reset(
    data: ResetConfirmIn,
    db: Session = Depends(get_db),
    address: str = Depends(address_of),
):
    """Sets the new password with the token from the email, and ends all logins."""
    passwords.confirm(db, data.token, data.new_password, address)


@router.post("/users/me/delete", status_code=204)
def delete_me(
    data: DeleteAccountIn,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """Deletes the account with all matches, videos and results, forever."""
    accounts.delete_account(db, user, data.password)


@router.get("/users/me", response_model=UserOut)
def me(user: UserRow = Depends(get_current_user)):
    return user


@router.patch("/users/me", response_model=UserOut)
def change_me(
    data: UserChange,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """A new password also needs current_password, and ends all logins."""
    return service.change(db, user, data)
