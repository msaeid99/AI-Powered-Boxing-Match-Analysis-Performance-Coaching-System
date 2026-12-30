"""The agreed format of the analysis results (contracts C-EVT, C-ANL, C-SCR, C-COACH).

The AI teams write in this format, the worker checks it before saving anything,
and the API returns it unchanged.
"""

from datetime import datetime
from itertools import pairwise
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

DISCLAIMER = "AI_ASSIST_NOT_OFFICIAL"

PlayerId = Literal["P1", "P2"]
Unit01 = Annotated[float, Field(ge=0, le=1)]
Ms = Annotated[int, Field(ge=0)]
PunchType = Literal[
    "jab", "cross", "lead_hook", "rear_hook", "lead_uppercut", "rear_uppercut",
    "unknown",
]  # fmt: skip
DefenseType = Literal["high_guard", "block", "parry", "slip", "weave", "unknown"]
Outcome = Literal["potentially_landed", "blocked", "missed", "uncertain"]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Event(Contract):
    event_id: UUID
    round_number: int | None = Field(description="null when no rounds were set")
    player_id: PlayerId
    opponent_id: PlayerId
    event_type: Literal["punch", "defense"]
    start_time_ms: Ms
    peak_time_ms: Ms
    end_time_ms: Ms
    start_frame: Ms
    peak_frame: Ms
    end_frame: Ms
    punch_type: PunchType | None
    hand: Literal["lead", "rear", "unknown"] | None
    hand_side: Literal["left", "right", "unknown"] | None
    target_zone: Literal["head", "body", "unknown"] | None
    outcome: Outcome | None
    defense_type: DefenseType | None
    related_event_id: UUID | None = Field(description="Defense: the punch it answers")
    combination_id: UUID | None
    confidence: Unit01
    confidences: dict[str, Unit01]
    source_model_version: dict[str, str]
    flags: list[str]

    @model_validator(mode="after")
    def fits_together(self):
        if self.player_id == self.opponent_id:
            raise ValueError("a boxer cannot be his own opponent")
        if not self.start_time_ms <= self.peak_time_ms <= self.end_time_ms:
            raise ValueError("times must be start <= peak <= end")
        punch = self.event_type == "punch"
        if punch != (self.punch_type is not None and self.outcome is not None):
            raise ValueError("punch_type and outcome belong to punches only")
        if punch == (self.defense_type is not None):
            raise ValueError("defense_type belongs to defenses only")
        return self


class Combination(Contract):
    combination_id: UUID
    player_id: PlayerId
    round_number: int | None
    event_ids: list[UUID] = Field(min_length=2)
    pattern: str
    start_time_ms: Ms
    end_time_ms: Ms


class Metric(Contract):
    metric_key: str = Field(pattern=r"^M(0[1-9]|1\d|2[0-5])$")
    value: float | None = Field(description="null when there was nothing to measure")
    unit: Literal["count", "per_min", "ratio", "ms", "torso_units", "pct"]
    numerator: float | None
    denominator: float | None
    sample_size: int = Field(ge=0)
    coverage: Unit01
    reliability: Unit01
    definition_ref: str


class ResultRound(Contract):
    round_number: int
    start_ms: Ms
    end_ms: Ms
    source: str


class PlayerMetrics(Contract):
    player_id: PlayerId
    match: list[Metric]
    by_round: dict[str, list[Metric]]


class Comparison(Contract):
    metric_key: str
    round_number: int = Field(description="0 = the whole match")
    p1: float | None
    p2: float | None
    diff: float | None


class Analytics(Contract):
    metrics_catalog_version: str
    rounds: list[ResultRound]
    players: list[PlayerMetrics] = Field(min_length=2, max_length=2)
    comparisons: list[Comparison]


class RoundAssessment(Contract):
    """Level 1 of 3: what the AI suggests. Never an official score."""

    round_number: int = Field(ge=1, le=12)
    ruleset_id: str
    ruleset_version: str
    candidate_winner: Literal["P1", "P2", "too_close"]
    suggested_score: dict[PlayerId, int] | None
    decisive_criterion: Literal["quality_blows", "domination", "too_close"]
    confidence: Unit01
    evidence: dict[str, float | list[float] | None]
    evidence_event_ids: list[UUID] = Field(max_length=10)
    review_required: bool
    disclaimer_code: Literal["AI_ASSIST_NOT_OFFICIAL"]
    engine_version: str

    @model_validator(mode="after")
    def only_ten_nine(self):
        if self.candidate_winner == "too_close":
            expected = None
        else:
            loser = "P2" if self.candidate_winner == "P1" else "P1"
            expected = {self.candidate_winner: 10, loser: 9}
        if self.suggested_score != expected:
            raise ValueError("the AI may suggest only 10-9 for the candidate winner")
        return self


class Evidence(Contract):
    event_id: UUID
    time_ms: Ms
    round_number: int | None


class CoachItem(Contract):
    item_id: str
    kind: Literal["strength", "weakness", "recommendation"]
    rule_id: str
    title: str
    text: str
    metric_refs: list[str]
    evidence: list[Evidence] = Field(min_length=1)
    exercise_ids: list[str]
    reliability: Unit01


class CoachReport(Contract):
    player_id: PlayerId
    language: Literal["ar", "en"]
    generated_at: datetime
    items: list[CoachItem]
    skipped_rules: list[str]
    disclaimers: list[str] = Field(min_length=1)


RingSpot = Annotated[
    list[Annotated[float, Field(ge=-0.3, le=1.3)]], Field(min_length=2, max_length=2)
]


class RingPosition(Contract):
    """Where both boxers stand at one moment, as [x, y]. One side of the ring is
    1.0 long: far corner [0, 0], right [1, 0], near [1, 1], left [0, 1]."""

    time_ms: Ms
    P1: RingSpot | None = Field(description="null when the position is not known")
    P2: RingSpot | None
    P1_seen: bool = Field(description="false: hidden, so the position was filled in")
    P2_seen: bool


class RingMap(Contract):
    model_version: str = Field(min_length=1, max_length=60)
    positions: list[RingPosition] = Field(min_length=2, max_length=60_000)

    @model_validator(mode="after")
    def in_order(self):
        times = [p.time_ms for p in self.positions]
        if any(b <= a for a, b in pairwise(times)):
            raise ValueError("positions must be in order, each time once")
        return self


class Results(Contract):
    """Everything one analysis produces."""

    events: list[Event]
    combinations: list[Combination]
    analytics: Analytics
    ai_round_assessments: list[RoundAssessment]
    coach_reports: list[CoachReport]
    ring_map: RingMap | None = Field(default=None, description="Optional")

    @model_validator(mode="after")
    def references_exist(self):
        ids = {e.event_id for e in self.events}
        if len(ids) != len(self.events):
            raise ValueError("two events have the same id")
        used = {e.related_event_id for e in self.events} - {None}
        for combination in self.combinations:
            used.update(combination.event_ids)
        for assessment in self.ai_round_assessments:
            used.update(assessment.evidence_event_ids)
        for report in self.coach_reports:
            used.update(e.event_id for item in report.items for e in item.evidence)
        if not used <= ids:
            raise ValueError("something points to an event that does not exist")
        rounds = {r.round_number for r in self.analytics.rounds}
        if {e.round_number for e in self.events} - {None} - rounds:
            raise ValueError("an event is in a round that does not exist")
        return self
