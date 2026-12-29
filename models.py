import uuid
from datetime import date, datetime, timezone

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from db import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class UserRow(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str]
    role: Mapped[str] = mapped_column(String(10))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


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
    stance_hint: Mapped[str | None] = mapped_column(String(10))
    # Identity seed: where the user tapped this boxer on a video frame.
    seed_timestamp_ms: Mapped[int | None] = mapped_column(Integer)
    seed_x_norm: Mapped[float | None] = mapped_column(Float)
    seed_y_norm: Mapped[float | None] = mapped_column(Float)


class RoundRow(Base):
    """When a round starts and ends in the video, in milliseconds."""

    __tablename__ = "match_rounds"
    __table_args__ = (
        CheckConstraint(
            "round_number BETWEEN 1 AND 12", name="ck_match_rounds_number"
        ),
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
        ForeignKey(
            "matches.id", name="fk_videos_match_id_matches", ondelete="CASCADE"
        )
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
