"""The shape of the data going in and out of the API."""

from datetime import date, datetime
from itertools import pairwise
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
    model_validator,
)

import contracts
from countries import COUNTRIES

PlayerId = Literal["P1", "P2"]
RulesetId = Literal["iba_tcr_2026_04_15", "world_boxing_cr"]
# Milliseconds from the start of the video (at most 24 hours).
Millis = Annotated[int, Field(ge=0, le=86_400_000)]


DisplayName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]


class Input(BaseModel):
    """Requests: trim spaces, and reject misspelled field names."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class Output(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- Users ----------


# Younger people need the permission of a parent (Egyptian law 151 of 2020 and its
# regulations of 2025), which this system cannot ask for.
MINIMUM_AGE = 15
# The date of the newest terms. After a change, users are asked to agree again.
TermsVersion = Literal["2027-01-02"]


def _real_birth_date(value: date) -> date:
    today = date.today()
    age = (
        today.year - value.year - ((today.month, today.day) < (value.month, value.day))
    )
    if not MINIMUM_AGE <= age <= 110:
        raise ValueError("too young, or not a possible date of birth")
    return value


def _known_country(value: str) -> str:
    if value not in COUNTRIES:
        raise ValueError("unknown country code")
    return value


BirthDate = Annotated[date, AfterValidator(_real_birth_date)]
Nationality = Annotated[
    str,
    AfterValidator(_known_country),
    Field(description="Two letters, ISO 3166: EG", examples=["EG"]),
]
Gender = Literal["female", "male"]


class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    role: Literal["coach", "judge", "athlete"]
    display_name: DisplayName | None = None
    birth_date: BirthDate | None = None
    gender: Gender | None = None
    nationality: Nationality | None = None
    gym: DisplayName | None = None
    favorite_boxer: DisplayName | None = None
    terms_version: TermsVersion | None = Field(
        default=None, description="Send it when the user agreed to the terms"
    )


class UserChange(Input):
    """Send only what should change."""

    display_name: DisplayName | None = None
    birth_date: BirthDate | None = None
    gender: Gender | None = None
    nationality: Nationality | None = None
    gym: str | None = Field(default=None, max_length=100, description='"" clears it')
    favorite_boxer: str | None = Field(
        default=None, max_length=100, description='"" clears it'
    )
    current_password: str | None = Field(default=None, max_length=128)
    new_password: str | None = Field(default=None, min_length=10, max_length=128)
    terms_version: TermsVersion | None = Field(
        default=None, description="Send it when the user agreed to the terms"
    )
    allow_training: bool | None = Field(
        default=None, description="May this user's corrections train the AI?"
    )


class UserOut(Output):
    id: UUID
    email: EmailStr
    display_name: str | None
    role: str
    birth_date: date | None
    gender: Gender | None
    nationality: str | None
    gym: str | None
    favorite_boxer: str | None
    picture_at: datetime | None = Field(
        description="When the picture was chosen. null: no picture"
    )
    terms_version: str | None
    terms_accepted_at: datetime | None
    allow_training: bool
    created_at: datetime


class LoginIn(BaseModel):
    email: EmailStr
    # Capped so nobody can make the server hash a gigantic "password".
    password: str = Field(max_length=128)


class RefreshIn(BaseModel):
    refresh_token: str = Field(min_length=1, max_length=200)


class ResetRequestIn(BaseModel):
    email: EmailStr


class ResetConfirmIn(BaseModel):
    token: str = Field(min_length=1, max_length=200, description="From the email")
    new_password: str = Field(min_length=10, max_length=128)


class DeleteAccountIn(Input):
    password: str = Field(max_length=128)


class TokenOut(BaseModel):
    access_token: str
    refresh_token: str = Field(
        description="Send it to /auth/refresh for new tokens. It works only once"
    )
    token_type: str = "bearer"
    expires_in: int = Field(description="Seconds until the token expires")


# ---------- Questions and complaints ----------


class ContactIn(Input):
    topic: Literal["question", "complaint", "payment", "idea"]
    name: DisplayName
    email: EmailStr
    message: str = Field(min_length=10, max_length=5000)


# ---------- Payments ----------

PlanId = Literal["coach", "club", "event"]
PaymentMethod = Literal["card", "wallet", "kiosk"]


class PlanOut(BaseModel):
    id: PlanId
    price_egp: int
    period: Literal["month", "match"]
    matches: int


class PlansOut(BaseModel):
    payments: Literal["test", "off"] = Field(
        description='"test": no real money. "off": nobody can pay'
    )
    plans: list[PlanOut]
    methods: list[PaymentMethod]


class PaymentIn(Input):
    plan: PlanId
    method: PaymentMethod


class PaymentOut(Output):
    id: UUID
    plan: PlanId
    method: PaymentMethod
    amount_egp: int
    status: Literal["pending", "paid", "canceled"]
    is_test: bool
    created_at: datetime
    finished_at: datetime | None


class TestResultIn(Input):
    paid: bool = Field(description="false: the user stopped the payment")


# ---------- Athletes ----------


class AthleteIn(Input):
    display_name: DisplayName


class AthleteOut(Output):
    id: UUID
    display_name: str
    created_at: datetime


class AthleteLink(Input):
    athlete_id: UUID | None = Field(description="null removes the connection")


# ---------- Matches ----------


class ParticipantIn(Input):
    player_id: PlayerId
    display_name: str = Field(min_length=1, max_length=100)
    stance_hint: Literal["orthodox", "southpaw"] | None = None
    athlete_id: UUID | None = Field(
        default=None, description="Who this is in your athletes list"
    )


class ParticipantOut(Output):
    player_id: PlayerId
    corner: Literal["red", "blue"]
    display_name: str
    stance_hint: str | None
    athlete_id: UUID | None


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
        for before, after in pairwise(self.rounds):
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


class CornerPoint(Input):
    # A corner can be outside the picture, so more than 0 to 1 is allowed.
    x_norm: float = Field(ge=-3, le=4)
    y_norm: float = Field(ge=-3, le=4)


class RingCorners(Input):
    """The four corners of the ring floor, on a frame of the video. "near" is the
    corner closest to the camera."""

    far: CornerPoint
    right: CornerPoint
    near: CornerPoint
    left: CornerPoint

    @model_validator(mode="after")
    def is_a_ring(self):
        c = [self.far, self.right, self.near, self.left]
        for i in range(4):
            a, b, d = c[i], c[(i + 1) % 4], c[(i + 2) % 4]
            turn = (b.x_norm - a.x_norm) * (d.y_norm - b.y_norm) - (
                b.y_norm - a.y_norm
            ) * (d.x_norm - b.x_norm)
            if turn < 0.001:
                raise ValueError("these corners do not make a ring, check the names")
        return self


class MatchSummary(Output):
    id: UUID
    title: str
    match_date: date | None
    ruleset_id: str
    rounds_planned: int
    status: str
    created_at: datetime
    participants: list[ParticipantOut]


class VideoOut(Output):
    id: UUID
    kind: str
    filename: str
    content_type: str
    size_bytes: int
    created_at: datetime


class JobOut(Output):
    id: UUID
    match_id: UUID
    video_id: UUID
    kind: Literal["full", "post_rerun"]
    source_job_id: UUID | None
    status: Literal[
        "queued", "running", "retry_scheduled", "succeeded", "failed", "canceled"
    ]
    stage: str | None = Field(description="S0 to S15")
    progress: int = Field(description="0 to 100")
    attempts: int
    error_code: str | None
    error_detail: str | None
    cancel_requested: bool
    pipeline_release: str = Field(
        description='A name starting with "stub" means the results are not real'
    )
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class MatchOut(MatchSummary):
    rounds: list[RoundOut]
    videos: list[VideoOut]
    latest_job: JobOut | None


class MatchPage(BaseModel):
    items: list[MatchSummary]
    next_cursor: str | None = Field(
        description="Send this back as ?cursor= for the next page. null = last page"
    )


# ---------- Uploads ----------


class UploadCreate(Input):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "filename": "final.mp4",
                "size_bytes": 209715200,
                "content_type": "video/mp4",
            }
        }
    )

    filename: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(ge=1)
    content_type: str = Field(description="video/mp4 or video/quicktime")


class UploadCreated(BaseModel):
    upload_id: UUID
    part_size: int
    parts_total: int
    expires_at: datetime


class PartsToSign(Input):
    part_numbers: list[Annotated[int, Field(ge=1, le=10_000)]] = Field(
        min_length=1, max_length=20
    )


class SignedPart(BaseModel):
    part_number: int
    url: str
    expires_at: datetime


class SignedParts(BaseModel):
    parts: list[SignedPart]


class UploadedPart(BaseModel):
    part_number: int
    etag: str
    size: int


class UploadState(UploadCreated):
    status: str
    uploaded: list[UploadedPart]
    video_id: UUID | None = Field(description="Set once the upload is completed")


class FinishedPart(Input):
    part_number: int = Field(ge=1, le=10_000)
    etag: str = Field(min_length=1, max_length=100)


class UploadComplete(Input):
    parts: list[FinishedPart] = Field(min_length=1, max_length=10_000)


class UploadCompleted(BaseModel):
    video_id: UUID
    status: Literal["uploaded"] = "uploaded"
    size_bytes: int


# ---------- Jobs ----------


class JobOptions(Input):
    render_video: bool = True


class JobCreate(Input):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {"video_id": "the id from the videos list of the match"}
        }
    )

    video_id: UUID
    pipeline_release: str | None = Field(default=None, max_length=40)
    options: JobOptions = JobOptions()


# ---------- Results ----------


class ResultInfo(BaseModel):
    """At the top of every results answer."""

    job_id: UUID
    pipeline_release: str
    is_placeholder: bool = Field(
        description="true = fake data for building the apps. Show this to the user"
    )


class PlayerTotals(BaseModel):
    """Read from the saved statistics, not calculated again."""

    punches: float | None
    punches_per_minute: float | None
    landed_ratio: float | None
    blocked_ratio: float | None
    missed_ratio: float | None
    combinations: float | None


class PlayerSummary(BaseModel):
    player_id: PlayerId
    display_name: str
    totals: PlayerTotals


class ScoringOverview(BaseModel):
    round_number: int
    candidate_winner: str
    review_required: bool


class SummaryOut(ResultInfo):
    players: list[PlayerSummary]
    rounds: list[contracts.ResultRound]
    scoring_overview: list[ScoringOverview]
    disclaimer_code: str = contracts.DISCLAIMER


class CorrectionOut(Output):
    id: UUID
    verdict: Literal["confirmed", "wrong", "not_real", "missed"]
    event_type: Literal["punch", "defense"]
    player_id: PlayerId = Field(description="As the AI said it")
    time_ms: int
    correct: dict[str, str] = Field(description="Only what is different")
    note: str | None
    updated_at: datetime


class EventCorrection(BaseModel):
    event_id: UUID
    correction: CorrectionOut


class EventsOut(ResultInfo):
    items: list[contracts.Event] = Field(description="Exactly what the AI said")
    corrections: list[EventCorrection] = Field(
        description="What a coach said about the items on this page"
    )
    next_cursor: str | None
    combinations: list[contracts.Combination] | None = None


class AnalyticsOut(ResultInfo, contracts.Analytics):
    pass


class CoachReportOut(ResultInfo, contracts.CoachReport):
    pass


class MediaOut(ResultInfo):
    original: str
    proxy: str | None
    annotated: str | None
    thumbnails: list[str]
    expires_at: datetime


class RingShares(BaseModel):
    """Shares from 0 to 1. null if both boxers were never seen together."""

    P1: float | None
    P2: float | None


class RingNumbers(BaseModel):
    coverage: float = Field(description="Share of the time both positions are known")
    nearer_centre: RingShares
    near_ropes: RingShares
    pressure: RingShares = Field(
        description="Share of the time he walks forward and the other one backs up"
    )


class RingMapOut(BaseModel):
    model_version: str
    is_placeholder: bool
    corners_changed: bool = Field(
        description="true: the ring corners were edited after this map was made"
    )
    near_ropes_limit: float = Field(
        description="Closer to a rope than this share of the ring is near the ropes"
    )
    match: RingNumbers
    by_round: dict[str, RingNumbers]
    positions: list[contracts.RingPosition]


# ---------- Key moments and clips ----------


class MomentOut(BaseModel):
    kind: Literal["near_ropes", "pressure"] = Field(
        description="near_ropes: this boxer is stuck there. pressure: he pushes the "
        "other one back"
    )
    player_id: PlayerId
    round_number: int | None
    start_ms: int
    end_ms: int
    clip_start_ms: int = Field(description="A little earlier, for POST /clips")
    clip_end_ms: int


class MomentsOut(BaseModel):
    is_placeholder: bool
    corners_changed: bool
    items: list[MomentOut]


class ClipIn(Input):
    start_ms: Millis
    end_ms: Millis

    @model_validator(mode="after")
    def short_enough(self):
        if not 1000 <= self.end_ms - self.start_ms <= 20_000:
            raise ValueError("a clip is 1 to 20 seconds long")
        return self


class ClipOut(BaseModel):
    start_ms: int
    end_ms: int
    url: str = Field(description="Works for 60 minutes. Opening it saves the file")
    expires_at: datetime


# ---------- Corrections by the coach ----------


class CorrectionIn(Input):
    model_config = ConfigDict(
        json_schema_extra={"example": {"verdict": "wrong", "punch_type": "lead_hook"}}
    )

    verdict: Literal["confirmed", "wrong", "not_real"] = Field(
        description="confirmed: the AI is right. not_real: this never happened"
    )
    player_id: PlayerId | None = Field(default=None, description="The right boxer")
    punch_type: contracts.PunchType | None = None
    outcome: contracts.Outcome | None = None
    target_zone: Literal["head", "body", "unknown"] | None = None
    defense_type: contracts.DefenseType | None = None
    note: str | None = Field(default=None, max_length=1000)

    def changes(self) -> dict:
        return self.model_dump(exclude={"verdict", "note"}, exclude_none=True)

    @model_validator(mode="after")
    def only_wrong_has_changes(self):
        if (self.verdict == "wrong") != bool(self.changes()):
            raise ValueError('changes belong to "wrong", and "wrong" needs one')
        return self


class MissedEventIn(Input):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "event_type": "punch",
                "player_id": "P1",
                "time_ms": 40200,
                "punch_type": "jab",
            }
        }
    )

    event_type: Literal["punch", "defense"]
    player_id: PlayerId
    time_ms: Millis
    punch_type: contracts.PunchType | None = None
    outcome: contracts.Outcome | None = None
    target_zone: Literal["head", "body", "unknown"] | None = None
    defense_type: contracts.DefenseType | None = None
    note: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def fits_together(self):
        if self.event_type == "punch":
            if not self.punch_type or self.defense_type:
                raise ValueError("a punch needs punch_type and has no defense_type")
        elif not self.defense_type or any(
            (self.punch_type, self.outcome, self.target_zone)
        ):
            raise ValueError("a defense needs only defense_type")
        return self


# ---------- Share links ----------


class ShareLinkIn(Input):
    expires_in_days: int = Field(default=7, ge=1, le=90)
    include_video: bool = False
    coach_report_for: PlayerId | None = Field(
        default=None, description="Whose coach report the visitor may read"
    )


class ShareLinkOut(Output):
    id: UUID
    include_video: bool
    coach_report_for: PlayerId | None
    created_at: datetime
    expires_at: datetime


class ShareLinkCreated(ShareLinkOut):
    url: str = Field(description="Shown only now. It cannot be read again later")


class SharedOut(SummaryOut):
    title: str
    match_date: date | None
    coach_reports: list[contracts.CoachReport]
    ring_map: RingMapOut | None
    video: str | None = Field(description="A video link, valid 60 minutes")
    link_expires_at: datetime


# ---------- History and comparison ----------

ResultWarning = Literal[
    "placeholder_data",  # some results are fake
    "different_pipelines",  # another AI version: a change may not be the boxer
    "different_metric_definitions",  # not comparable at all
]


class AnalyzedMatch(ResultInfo):
    match_id: UUID
    title: str
    match_date: date | None
    created_at: datetime
    player_id: PlayerId = Field(description="The side of this boxer in this match")
    metrics_catalog_version: str


class HistoryPoint(AnalyzedMatch):
    value: float | None = Field(description="null when there was nothing to measure")
    sample_size: int
    reliability: float


class HistoryOut(BaseModel):
    athlete: AthleteOut
    metric_key: str
    unit: str | None
    points: list[HistoryPoint] = Field(description="Oldest match first")
    warnings: list[ResultWarning]


class MetricChange(BaseModel):
    metric_key: str
    unit: str
    a: float | None
    b: float | None
    diff: float | None = Field(
        description="b minus a. null if one is missing, or if they are not comparable"
    )


class AthleteChange(BaseModel):
    athlete: AthleteOut
    a: AnalyzedMatch
    b: AnalyzedMatch
    metrics: list[MetricChange]


class CompareOut(BaseModel):
    athletes: list[AthleteChange] = Field(
        description="One, or two if the same boxers met again"
    )
    warnings: list[ResultWarning]


# ---------- Scores from people ----------


class JudgeAssessmentIn(Input):
    score_p1: int = Field(ge=7, le=10)
    score_p2: int = Field(ge=7, le=10)
    notes: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def one_ten(self):
        if (self.score_p1 == 10) == (self.score_p2 == 10):
            raise ValueError("one boxer gets 10 and the other 7 to 9")
        return self


class JudgeAssessmentOut(Output):
    round_number: int
    judge_user_id: UUID
    score_p1: int
    score_p2: int
    notes: str | None
    created_at: datetime


class OfficialScoreIn(JudgeAssessmentIn):
    notes: None = None
    judge_label: Literal["J1", "J2", "J3", "J4", "J5"]
    verified: bool = False


class OfficialScoreOut(Output):
    round_number: int
    judge_label: str
    score_p1: int
    score_p2: int
    source: Literal["official_scorecard"]
    verified: bool
    entered_by: UUID
    created_at: datetime


class OfficiatingEventIn(Input):
    event_type: Literal[
        "warning", "caution", "knockdown", "standing_count", "foul", "deduction",
        "disqualification",
    ]  # fmt: skip
    player_id: PlayerId
    time_ms: Millis
    points_deducted: int = Field(default=0, ge=0, le=2)
    notes: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def deduction_has_points(self):
        if self.event_type == "deduction" and not self.points_deducted:
            raise ValueError("a deduction needs 1 or 2 points")
        return self


class OfficiatingEventOut(Output):
    id: UUID
    round_number: int
    event_type: str
    player_id: PlayerId
    time_ms: int
    points_deducted: int
    notes: str | None
    entered_by: UUID
    created_at: datetime


class OfficiatingEventCreated(OfficiatingEventOut):
    rerun_job_id: UUID | None = None


class DerivedScore(BaseModel):
    """The AI suggestion minus the referee's deductions. Calculated when asked and
    never saved."""

    round_number: int
    score_p1: int
    score_p2: int
    deducted_p1: int
    deducted_p2: int
    disclaimer_code: str = contracts.DISCLAIMER


class ScoringOut(ResultInfo):
    ai_round_assessments: list[contracts.RoundAssessment]
    judge_assessments: list[JudgeAssessmentOut]
    official_scores: list[OfficialScoreOut]
    officiating_events: list[OfficiatingEventOut]
    derived_after_deductions: list[DerivedScore]
    disclaimer_code: str = contracts.DISCLAIMER
