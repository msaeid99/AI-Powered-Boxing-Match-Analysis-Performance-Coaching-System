import uuid
from datetime import date, datetime, timezone

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from db import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class UserRow(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("gender IN ('female', 'male')", name="ck_users_gender"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str]
    role: Mapped[str] = mapped_column(String(10))
    display_name: Mapped[str | None] = mapped_column(String(100))
    # The date, not the age, because an age is wrong after the next birthday.
    birth_date: Mapped[date | None]
    gender: Mapped[str | None] = mapped_column(String(6))
    nationality: Mapped[str | None] = mapped_column(String(2))  # ISO code: EG
    gym: Mapped[str | None] = mapped_column(String(100))
    favorite_boxer: Mapped[str | None] = mapped_column(String(100))
    # When he chose his picture. Empty: no picture. The file is in the storage.
    picture_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Which version of the terms he agreed to, and when.
    terms_version: Mapped[str | None] = mapped_column(String(10))
    terms_accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # May this user's corrections be used to train the AI? Only if he said yes.
    allow_training: Mapped[bool] = mapped_column(default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ContactMessageRow(Base):
    """A question or complaint from the website. No account is needed for it."""

    __tablename__ = "contact_messages"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    # Empty when the sender was not logged in.
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey(
            "users.id", name="fk_contact_messages_user_id_users", ondelete="CASCADE"
        ),
        index=True,
    )
    topic: Mapped[str] = mapped_column(String(12))
    name: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(255))
    message: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, index=True
    )


class PaymentRow(Base):
    """One payment for a plan. Card numbers never come to this server: the payment
    company asks for them on its own page."""

    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'paid', 'canceled')", name="ck_payments_status"
        ),
        CheckConstraint("amount_egp > 0", name="ck_payments_amount"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", name="fk_payments_user_id_users", ondelete="CASCADE"),
        index=True,
    )
    plan: Mapped[str] = mapped_column(String(10))
    method: Mapped[str] = mapped_column(String(10))
    amount_egp: Mapped[int]
    status: Mapped[str] = mapped_column(String(10), default="pending")
    is_test: Mapped[bool]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PasswordResetRow(Base):
    """A "forgot password" link. It works once, and only for a short time."""

    __tablename__ = "password_resets"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(
            "users.id", name="fk_password_resets_user_id_users", ondelete="CASCADE"
        ),
        index=True,
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class RefreshTokenRow(Base):
    """Lets a user stay logged in. Every use replaces the token with a new one of
    the same family (one family = one login on one device)."""

    __tablename__ = "refresh_tokens"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(
            "users.id", name="fk_refresh_tokens_user_id_users", ondelete="CASCADE"
        ),
        index=True,
    )
    family_id: Mapped[uuid.UUID] = mapped_column(index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AthleteRow(Base):
    """A boxer in the user's own list. The same boxer can be P1 in one match and P2
    in another, so this is what connects his matches."""

    __tablename__ = "athletes"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", name="fk_athletes_owner_user_id_users"), index=True
    )
    display_name: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class MatchRow(Base):
    __tablename__ = "matches"
    __table_args__ = (
        CheckConstraint(
            "rounds_planned BETWEEN 1 AND 12", name="ck_matches_rounds_planned"
        ),
        # Serves the "my matches, newest first" list.
        Index("ix_matches_owner_created", "owner_user_id", "created_at", "id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", name="fk_matches_owner_user_id_users"), index=True
    )
    title: Mapped[str] = mapped_column(String(100))
    match_date: Mapped[date | None]
    ruleset_id: Mapped[str] = mapped_column(String(40))
    rounds_planned: Mapped[int]
    status: Mapped[str] = mapped_column(
        String(20), default="created", server_default="created"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=func.now()
    )
    # Goes up when something the analysis uses is edited: rounds, referee events.
    inputs_version: Mapped[int] = mapped_column(default=0, server_default="0")
    # Where the four floor corners of the ring are in the picture.
    ring_corners: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    # Soft delete: a date here means "deleted", but the row is still stored.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    participants: Mapped[list["ParticipantRow"]] = relationship(
        cascade="all, delete-orphan",
        order_by="ParticipantRow.player_id",
        lazy="selectin",
    )
    rounds: Mapped[list["RoundRow"]] = relationship(
        cascade="all, delete-orphan",
        order_by="RoundRow.round_number",
        lazy="selectin",
    )
    videos: Mapped[list["VideoRow"]] = relationship(order_by="VideoRow.created_at")
    jobs: Mapped[list["JobRow"]] = relationship(
        order_by="JobRow.created_at.desc()", viewonly=True
    )

    @property
    def latest_job(self) -> "JobRow | None":
        return self.jobs[0] if self.jobs else None


class ParticipantRow(Base):
    """One of the two boxers. P1 is always red and P2 is always blue."""

    __tablename__ = "match_participants"
    __table_args__ = (
        CheckConstraint(
            "(player_id = 'P1' AND corner = 'red')"
            " OR (player_id = 'P2' AND corner = 'blue')",
            name="ck_match_participants_corner",
        ),
        CheckConstraint(
            "(seed_timestamp_ms IS NULL AND seed_x_norm IS NULL"
            " AND seed_y_norm IS NULL)"
            " OR (seed_timestamp_ms >= 0 AND seed_x_norm BETWEEN 0 AND 1"
            " AND seed_y_norm BETWEEN 0 AND 1)",
            name="ck_match_participants_seed",
        ),
    )

    match_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(
            "matches.id",
            name="fk_match_participants_match_id_matches",
            ondelete="CASCADE",
        ),
        primary_key=True,
    )
    player_id: Mapped[str] = mapped_column(String(2), primary_key=True)
    corner: Mapped[str] = mapped_column(String(4))
    display_name: Mapped[str]
    athlete_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey(
            "athletes.id",
            name="fk_match_participants_athlete_id_athletes",
            ondelete="SET NULL",
        ),
        index=True,
    )
    stance_hint: Mapped[str | None] = mapped_column(String(10))
    # Identity seed: where the user tapped this boxer on a video frame.
    seed_timestamp_ms: Mapped[int | None] = mapped_column(Integer)
    seed_x_norm: Mapped[float | None] = mapped_column(Float)
    seed_y_norm: Mapped[float | None] = mapped_column(Float)


class RoundRow(Base):
    """When a round starts and ends in the video, in milliseconds."""

    __tablename__ = "match_rounds"
    __table_args__ = (
        CheckConstraint("round_number BETWEEN 1 AND 12", name="ck_match_rounds_number"),
        CheckConstraint(
            "start_ms >= 0 AND end_ms > start_ms", name="ck_match_rounds_times"
        ),
    )

    match_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(
            "matches.id", name="fk_match_rounds_match_id_matches", ondelete="CASCADE"
        ),
        primary_key=True,
    )
    round_number: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    start_ms: Mapped[int]
    end_ms: Mapped[int]
    source: Mapped[str] = mapped_column(String(10), default="manual")


class UploadRow(Base):
    """One upload, from the moment it starts until it is completed or cancelled."""

    __tablename__ = "upload_sessions"
    __table_args__ = (
        UniqueConstraint(
            "match_id", "idempotency_key", name="uq_upload_sessions_match_key"
        ),
        CheckConstraint(
            "status IN ('active', 'completed', 'aborted', 'failed')",
            name="ck_upload_sessions_status",
        ),
        Index("ix_upload_sessions_status_expires", "status", "expires_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    match_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(
            "matches.id",
            name="fk_upload_sessions_match_id_matches",
            ondelete="CASCADE",
        )
    )
    idempotency_key: Mapped[str] = mapped_column(String(100))
    filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(50))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    part_size: Mapped[int]
    parts_total: Mapped[int]
    storage_key: Mapped[str] = mapped_column(String(255))
    storage_upload_id: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(10), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class VideoRow(Base):
    __tablename__ = "videos"
    __table_args__ = (
        # One original video per match.
        UniqueConstraint("match_id", "kind", name="uq_videos_match_kind"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    match_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("matches.id", name="fk_videos_match_id_matches", ondelete="CASCADE")
    )
    kind: Mapped[str] = mapped_column(String(10), default="original")
    filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(50))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    storage_key: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


ACTIVE_JOB = "status IN ('queued', 'running', 'retry_scheduled')"


class JobRow(Base):
    """One analysis of one match. The database is the only truth about its state."""

    __tablename__ = "processing_jobs"
    __table_args__ = (
        UniqueConstraint(
            "match_id", "idempotency_key", name="uq_processing_jobs_match_key"
        ),
        CheckConstraint(
            "status IN ('queued', 'running', 'retry_scheduled',"
            " 'succeeded', 'failed', 'canceled')",
            name="ck_processing_jobs_status",
        ),
        CheckConstraint(
            "kind IN ('full', 'post_rerun')", name="ck_processing_jobs_kind"
        ),
        # The database itself refuses a second active job for the same match.
        Index(
            "uq_processing_jobs_one_active",
            "match_id",
            unique=True,
            postgresql_where=text(ACTIVE_JOB),
            sqlite_where=text(ACTIVE_JOB),
        ),
        Index("ix_processing_jobs_status", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    match_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(
            "matches.id",
            name="fk_processing_jobs_match_id_matches",
            ondelete="CASCADE",
        )
    )
    video_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(
            "videos.id", name="fk_processing_jobs_video_id_videos", ondelete="CASCADE"
        )
    )
    # "post_rerun" repeats only the last stages (S10 to S15) of another job, after
    # the rounds or the referee events were edited.
    kind: Mapped[str] = mapped_column(String(12), default="full", server_default="full")
    source_job_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey(
            "processing_jobs.id",
            name="fk_processing_jobs_source_job_id_processing_jobs",
        )
    )
    # Which edits (matches.inputs_version) the results of this job include.
    inputs_version: Mapped[int] = mapped_column(default=0, server_default="0")
    idempotency_key: Mapped[str] = mapped_column(String(100))
    pipeline_release: Mapped[str] = mapped_column(String(40))
    render_video: Mapped[bool]
    status: Mapped[str] = mapped_column(String(20), default="queued")
    stage: Mapped[str | None] = mapped_column(String(4))
    progress: Mapped[int] = mapped_column(default=0)
    attempts: Mapped[int] = mapped_column(default=0)
    error_code: Mapped[str | None] = mapped_column(String(40))
    error_detail: Mapped[str | None] = mapped_column(String(300))
    cancel_requested: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # Who may work on this job right now. A worker replaces the token when it
    # takes the job, so repeated messages and "dead" workers that wake up again
    # no longer match and must stop.
    run_token: Mapped[uuid.UUID] = mapped_column(default=uuid.uuid4)
    # Set while the job waits in the queue, empty while a worker holds it.
    waiting_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The worker writes "I am alive" here every 30 seconds.
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ArtifactRow(Base):
    """The saved output of one finished stage. A retry continues after these."""

    __tablename__ = "job_artifacts"

    job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(
            "processing_jobs.id",
            name="fk_job_artifacts_job_id_processing_jobs",
            ondelete="CASCADE",
        ),
        primary_key=True,
    )
    stage: Mapped[str] = mapped_column(String(4), primary_key=True)
    storage_key: Mapped[str] = mapped_column(String(255))
    sha256: Mapped[str] = mapped_column(String(64))
    schema_version: Mapped[str] = mapped_column(String(10))
    duration_ms: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


# ---------- Results, written only by the worker ----------


def _of_job(table: str, **options):
    return mapped_column(
        ForeignKey(
            "processing_jobs.id",
            name=f"fk_{table}_job_id_processing_jobs",
            ondelete="CASCADE",
        ),
        **options,
    )


class EventRow(Base):
    """One punch or defense. "document" is returned exactly as it was saved; the
    other columns are copies used for filtering."""

    __tablename__ = "ai_events"
    __table_args__ = (Index("ix_ai_events_job_peak", "job_id", "peak_ms", "event_id"),)

    event_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    job_id: Mapped[uuid.UUID] = _of_job("ai_events")
    event_type: Mapped[str] = mapped_column(String(10))
    player_id: Mapped[str] = mapped_column(String(2))
    round_number: Mapped[int | None]
    peak_ms: Mapped[int]
    punch_type: Mapped[str | None] = mapped_column(String(20))
    outcome: Mapped[str | None] = mapped_column(String(20))
    document: Mapped[dict] = mapped_column(JSON)


class RoundAssessmentRow(Base):
    """Level 1: the AI suggestion for one round."""

    __tablename__ = "ai_round_assessments"
    __table_args__ = (
        CheckConstraint(
            "disclaimer_code = 'AI_ASSIST_NOT_OFFICIAL'",
            name="ck_ai_round_assessments_disclaimer",
        ),
    )

    job_id: Mapped[uuid.UUID] = _of_job("ai_round_assessments", primary_key=True)
    round_number: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    disclaimer_code: Mapped[str] = mapped_column(String(30))
    document: Mapped[dict] = mapped_column(JSON)


class ResultRow(Base):
    """The rest of the results of one job."""

    __tablename__ = "job_results"

    job_id: Mapped[uuid.UUID] = _of_job("job_results", primary_key=True)
    combinations: Mapped[list] = mapped_column(JSON)
    analytics: Mapped[dict] = mapped_column(JSON)
    coach_reports: Mapped[list] = mapped_column(JSON)


class RingMapRow(Base):
    """Where both boxers stood in the ring, seen from above. One per match."""

    __tablename__ = "ring_maps"

    match_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(
            "matches.id", name="fk_ring_maps_match_id_matches", ondelete="CASCADE"
        ),
        primary_key=True,
    )
    model_version: Mapped[str] = mapped_column(String(60))
    # The corners of the match when this map was made, to notice a later change.
    corners: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    positions: Mapped[list] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


# ---------- Scores from people. The worker must never write here ----------

TEN_AND_LESS = (
    "(score_p1 = 10 AND score_p2 BETWEEN 7 AND 9)"
    " OR (score_p2 = 10 AND score_p1 BETWEEN 7 AND 9)"
)


def _of_match(table: str):
    return mapped_column(
        ForeignKey(
            "matches.id", name=f"fk_{table}_match_id_matches", ondelete="CASCADE"
        )
    )


def _by_user(table: str, column: str):
    return mapped_column(ForeignKey("users.id", name=f"fk_{table}_{column}_users"))


class JudgeAssessmentRow(Base):
    """Level 2: what a judge or coach thinks about a round."""

    __tablename__ = "judge_assessments"
    __table_args__ = (
        UniqueConstraint(
            "match_id", "round_number", "judge_user_id", name="uq_judge_assessments"
        ),
        CheckConstraint(TEN_AND_LESS, name="ck_judge_assessments_score"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    match_id: Mapped[uuid.UUID] = _of_match("judge_assessments")
    round_number: Mapped[int]
    judge_user_id: Mapped[uuid.UUID] = _by_user("judge_assessments", "judge_user_id")
    score_p1: Mapped[int]
    score_p2: Mapped[int]
    notes: Mapped[str | None] = mapped_column(String(1000))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class OfficialScoreRow(Base):
    """Level 3: copied by hand from the official scorecard."""

    __tablename__ = "official_scores"
    __table_args__ = (
        UniqueConstraint(
            "match_id", "round_number", "judge_label", name="uq_official_scores"
        ),
        CheckConstraint(TEN_AND_LESS, name="ck_official_scores_score"),
        CheckConstraint(
            "judge_label IN ('J1', 'J2', 'J3', 'J4', 'J5')",
            name="ck_official_scores_label",
        ),
        CheckConstraint(
            "source = 'official_scorecard'", name="ck_official_scores_source"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    match_id: Mapped[uuid.UUID] = _of_match("official_scores")
    round_number: Mapped[int]
    judge_label: Mapped[str] = mapped_column(String(2))
    score_p1: Mapped[int]
    score_p2: Mapped[int]
    source: Mapped[str] = mapped_column(String(20), default="official_scorecard")
    verified: Mapped[bool]
    entered_by: Mapped[uuid.UUID] = _by_user("official_scores", "entered_by")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class OfficiatingEventRow(Base):
    """Something the referee did: a warning, a knockdown, a point deduction."""

    __tablename__ = "officiating_events"
    __table_args__ = (
        CheckConstraint(
            "points_deducted BETWEEN 0 AND 2", name="ck_officiating_events_points"
        ),
        Index("ix_officiating_events_match", "match_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    match_id: Mapped[uuid.UUID] = _of_match("officiating_events")
    round_number: Mapped[int]
    event_type: Mapped[str] = mapped_column(String(20))
    player_id: Mapped[str] = mapped_column(String(2))
    time_ms: Mapped[int]
    points_deducted: Mapped[int]
    notes: Mapped[str | None] = mapped_column(String(1000))
    entered_by: Mapped[uuid.UUID] = _by_user("officiating_events", "entered_by")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class CorrectionRow(Base):
    """What a coach says about one punch or defense. The AI result is never changed.

    It is found by who, what and when, not by the event id, because a recalculation
    gives the same punch a new id."""

    __tablename__ = "corrections"
    __table_args__ = (
        UniqueConstraint(
            "match_id", "event_type", "player_id", "time_ms", name="uq_corrections"
        ),
        CheckConstraint(
            "verdict IN ('confirmed', 'wrong', 'not_real', 'missed')",
            name="ck_corrections_verdict",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    match_id: Mapped[uuid.UUID] = _of_match("corrections")
    # Who, what and when, as the AI said it (or as the coach saw a missed one).
    event_type: Mapped[str] = mapped_column(String(10))
    player_id: Mapped[str] = mapped_column(String(2))
    time_ms: Mapped[int]
    verdict: Mapped[str] = mapped_column(String(10))
    # The whole AI event at that moment. Empty for a missed one.
    original: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    correct: Mapped[dict] = mapped_column(JSON)
    note: Mapped[str | None] = mapped_column(String(1000))
    pipeline_release: Mapped[str | None] = mapped_column(String(40))
    corrected_by: Mapped[uuid.UUID] = _by_user("corrections", "corrected_by")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )


class ShareLinkRow(Base):
    """Lets somebody without an account see the results of one match."""

    __tablename__ = "share_links"
    __table_args__ = (Index("ix_share_links_match", "match_id"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    match_id: Mapped[uuid.UUID] = _of_match("share_links")
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    include_video: Mapped[bool]
    # Whose coach report the visitor may read. Empty: nobody's.
    coach_report_for: Mapped[str | None] = mapped_column(String(2))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
