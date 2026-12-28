import uuid
from datetime import date, datetime, timezone

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    func,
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
