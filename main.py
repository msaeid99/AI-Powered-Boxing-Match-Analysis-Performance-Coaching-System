from typing import Literal
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from db import SessionLocal
from models import MatchRow

app = FastAPI()


class MatchCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=100)
    ruleset: Literal["iba_tcr_2026_04_15", "world_boxing_cr"]
    rounds: int = Field(ge=1, le=12)
    p1_name: str = Field(min_length=1, max_length=100)
    p2_name: str = Field(min_length=1, max_length=100)


class Match(MatchCreate):
    model_config = ConfigDict(from_attributes=True, str_strip_whitespace=True)
    id: UUID


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/matches", response_model=Match, status_code=201)
def create_match(data: MatchCreate, db: Session = Depends(get_db)):
    row = MatchRow(**data.model_dump())
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@app.get("/matches", response_model=list[Match])
def list_matches(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    stmt = select(MatchRow).order_by(MatchRow.id).offset(offset).limit(limit)
    return db.scalars(stmt).all()


@app.get("/matches/{match_id}", response_model=Match)
def get_match(match_id: UUID, db: Session = Depends(get_db)):
    row = db.get(MatchRow, match_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Match not found")
    return row