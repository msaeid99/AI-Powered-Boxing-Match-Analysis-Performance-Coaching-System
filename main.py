from typing import Literal
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

app = FastAPI()


class MatchCreate(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    ruleset: Literal["iba_tcr_2026_04_15", "world_boxing_cr"]
    rounds: int = Field(ge=1, le=12)
    p1_name: str = Field(min_length=1)
    p2_name: str = Field(min_length=1)


class Match(MatchCreate):
    id: UUID


matches: dict[UUID, Match] = {}


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/matches", response_model=Match, status_code=201)
def create_match(data: MatchCreate):
    match = Match(id=uuid4(), **data.model_dump())
    matches[match.id] = match
    return match


@app.get("/matches", response_model=list[Match])
def list_matches():
    return list(matches.values())


@app.get("/matches/{match_id}", response_model=Match)
def get_match(match_id: UUID):
    if match_id not in matches:
        raise HTTPException(status_code=404, detail="Match not found")
    return matches[match_id]