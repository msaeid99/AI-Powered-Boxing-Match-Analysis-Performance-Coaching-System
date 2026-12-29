from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from deps import get_current_user, get_db
from models import UserRow
from schemas import LoginIn, RefreshIn, TokenOut, UserChange, UserCreate, UserOut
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
