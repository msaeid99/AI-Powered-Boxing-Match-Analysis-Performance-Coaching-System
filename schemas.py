"""The shape of the data going in and out of the API."""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator

PlayerId = Literal["P1", "P2"]
RulesetId = Literal["iba_tcr_2026_04_15", "world_boxing_cr"]
# Milliseconds from the start of the video (at most 24 hours).
Millis = Annotated[int, Field(ge=0, le=86_400_000)]


class Input(BaseModel):
    """Requests: trim spaces, and reject misspelled field names."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class Output(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- Users ----------


class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    role: Literal["coach", "judge", "athlete"]


class UserOut(Output):
    id: UUID
    email: EmailStr
    role: str
    created_at: datetime


class LoginIn(BaseModel):
    email: EmailStr
    # Capped so nobody can make the server hash a gigantic "password".
    password: str = Field(max_length=128)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int = Field(description="Seconds until the token expires")


# ---------- Matches ----------


class ParticipantIn(Input):
    player_id: PlayerId
    display_name: str = Field(min_length=1, max_length=100)
    stance_hint: Literal["orthodox", "southpaw"] | None = None


class ParticipantOut(Output):
    player_id: PlayerId
    corner: Literal["red", "blue"]
    display_name: str
    stance_hint: str | None


class MatchCreate(Input):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "title": "Final",
                "match_date": "2026-12-28",
                "ruleset_id": "iba_tcr_2026_04_15",
                "rounds_planned": 3,
                "participants": [
                    {"player_id": "P1", "display_name": "Ali"},
                    {"player_id": "P2", "display_name": "Omar"},
                ],
            }
        }
    )

    title: str = Field(min_length=1, max_length=100)
    match_date: date | None = None
    ruleset_id: RulesetId
    rounds_planned: int = Field(ge=1, le=12)
    participants: list[ParticipantIn] = Field(min_length=2, max_length=2)

    @model_validator(mode="after")
    def one_of_each_player(self):
        if {p.player_id for p in self.participants} != {"P1", "P2"}:
            raise ValueError("participants must be exactly one P1 and one P2")
        return self


class RoundIn(Input):
    round_number: int = Field(ge=1, le=12)
    start_ms: Millis
    end_ms: Millis

    @model_validator(mode="after")
    def ends_after_start(self):
        if self.end_ms <= self.start_ms:
            raise ValueError("end_ms must be after start_ms")
        return self


class RoundsIn(Input):
    rounds: list[RoundIn] = Field(min_length=1, max_length=12)

    @model_validator(mode="after")
    def in_order_without_overlap(self):
        for before, after in zip(self.rounds, self.rounds[1:]):
            if after.round_number <= before.round_number:
                raise ValueError("rounds must be in order, each number once")
            if after.start_ms < before.end_ms:
                raise ValueError(
                    f"round {after.round_number} starts before "
                    f"round {before.round_number} ends"
                )
        return self


class RoundOut(Output):
    round_number: int
    start_ms: int
    end_ms: int
    source: str


class RoundsOut(BaseModel):
    rounds: list[RoundOut]
    # Filled in later, when editing an analyzed match restarts the last stages.
    rerun_job_id: UUID | None = None


class SeedIn(Input):
    player_id: PlayerId
    timestamp_ms: Millis
    x_norm: float = Field(ge=0, le=1)
    y_norm: float = Field(ge=0, le=1)


class SeedsIn(Input):
    seeds: list[SeedIn] = Field(min_length=1, max_length=2)

    @model_validator(mode="after")
    def each_player_once(self):
        if len({s.player_id for s in self.seeds}) != len(self.seeds):
            raise ValueError("each player can have only one seed")
        return self


class SeedOut(BaseModel):
    player_id: PlayerId
    timestamp_ms: int
    x_norm: float
    y_norm: float


class SeedsOut(BaseModel):
    seeds: list[SeedOut]


class MatchSummary(Output):
    id: UUID
    title: str
    match_date: date | None
    ruleset_id: str
    rounds_planned: int
    status: str
    created_at: datetime
    participants: list[ParticipantOut]


class MatchOut(MatchSummary):
    rounds: list[RoundOut]


class MatchPage(BaseModel):
    items: list[MatchSummary]
    next_cursor: str | None = Field(
        description="Send this back as ?cursor= for the next page. null = last page"
    )
