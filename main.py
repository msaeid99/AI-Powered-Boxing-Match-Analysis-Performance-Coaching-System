from typing import Literal
from uuid import UUID

import jwt
from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from db import SessionLocal
from models import MatchRow, UserRow
from security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)

app = FastAPI()
bearer = HTTPBearer()


# ---------- Schemas ----------


class MatchCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=100)
    ruleset: Literal["iba_tcr_2026_04_15", "world_boxing_cr"]
    rounds: int = Field(ge=1, le=12)
    p1_name: str = Field(min_length=1)
    p2_name: str = Field(min_length=1)


class Match(MatchCreate):
    model_config = ConfigDict(from_attributes=True)
    id: UUID


class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    role: Literal["coach", "judge", "athlete"]


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    email: EmailStr
    role: str


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"


# ---------- Helpers ----------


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
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    user = db.get(UserRow, user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    return user


# ---------- Health ----------


@app.get("/health")
def health():
    return {"status": "ok"}


# ---------- Auth ----------


@app.post("/auth/register", response_model=UserOut, status_code=201)
def register(data: UserCreate, db: Session = Depends(get_db)):
    email = data.email.lower()
    exists = db.scalar(select(UserRow).where(UserRow.email == email))
    if exists:
        raise HTTPException(status_code=409, detail="Email already registered")
    row = UserRow(
        email=email,
        password_hash=hash_password(data.password),
        role=data.role,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@app.post("/auth/login", response_model=TokenOut)
def login(data: LoginIn, db: Session = Depends(get_db)):
    user = db.scalar(select(UserRow).where(UserRow.email == data.email.lower()))
    if user is None or not verify_password(data.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    return TokenOut(access_token=create_access_token(str(user.id), user.role))


@app.get("/users/me", response_model=UserOut)
def me(user: UserRow = Depends(get_current_user)):
    return user


# ---------- Matches (private to their owner) ----------


@app.post("/matches", response_model=Match, status_code=201)
def create_match(
    data: MatchCreate,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    row = MatchRow(**data.model_dump(), owner_user_id=user.id)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@app.get("/matches", response_model=list[Match])
def list_matches(
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    return db.scalars(
        select(MatchRow).where(MatchRow.owner_user_id == user.id)
    ).all()


@app.get("/matches/{match_id}", response_model=Match)
def get_match(
    match_id: UUID,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    row = db.get(MatchRow, match_id)
    if row is None or row.owner_user_id != user.id:
        raise HTTPException(status_code=404, detail="Match not found")
    return row