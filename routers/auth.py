from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from config import ACCESS_TOKEN_MINUTES
from deps import get_current_user, get_db
from models import UserRow
from schemas import LoginIn, TokenOut, UserCreate, UserOut
from security import create_access_token
from services import users as service

router = APIRouter(tags=["auth"])


@router.post("/auth/register", response_model=UserOut, status_code=201)
def register(data: UserCreate, db: Session = Depends(get_db)):
    return service.register(db, data)


@router.post("/auth/login", response_model=TokenOut)
def login(data: LoginIn, db: Session = Depends(get_db)):
    user = service.check_login(db, data)
    return TokenOut(
        access_token=create_access_token(str(user.id), user.role),
        expires_in=ACCESS_TOKEN_MINUTES * 60,
    )


@router.get("/users/me", response_model=UserOut)
def me(user: UserRow = Depends(get_current_user)):
    return user
