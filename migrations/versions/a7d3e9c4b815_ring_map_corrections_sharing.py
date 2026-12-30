"""password resets, ring maps, corrections and share links

Revision ID: a7d3e9c4b815
Revises: f5a2c8e61b90
Create Date: 2026-12-30 04:45:00

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a7d3e9c4b815"
down_revision: Union[str, Sequence[str], None] = "f5a2c8e61b90"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _of_match(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["match_id"],
        ["matches.id"],
        name=f"fk_{table}_match_id_matches",
        ondelete="CASCADE",
    )


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "allow_training", sa.Boolean(), server_default=sa.false(), nullable=False
        ),
    )
    op.add_column("matches", sa.Column("ring_corners", sa.JSON(), nullable=True))
    op.create_table(
        "password_resets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_password_resets_user_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index(op.f("ix_password_resets_user_id"), "password_resets", ["user_id"])
    op.create_table(
        "ring_maps",
        sa.Column("match_id", sa.Uuid(), nullable=False),
        sa.Column("model_version", sa.String(length=60), nullable=False),
        sa.Column("corners", sa.JSON(), nullable=True),
        sa.Column("positions", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        _of_match("ring_maps"),
        sa.PrimaryKeyConstraint("match_id"),
    )
    op.create_table(
        "corrections",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("match_id", sa.Uuid(), nullable=False),
        sa.Column("event_type", sa.String(length=10), nullable=False),
        sa.Column("player_id", sa.String(length=2), nullable=False),
        sa.Column("time_ms", sa.Integer(), nullable=False),
        sa.Column("verdict", sa.String(length=10), nullable=False),
        sa.Column("original", sa.JSON(), nullable=True),
        sa.Column("correct", sa.JSON(), nullable=False),
        sa.Column("note", sa.String(length=1000), nullable=True),
        sa.Column("pipeline_release", sa.String(length=40), nullable=True),
        sa.Column("corrected_by", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "verdict IN ('confirmed', 'wrong', 'not_real', 'missed')",
            name="ck_corrections_verdict",
        ),
        _of_match("corrections"),
        sa.ForeignKeyConstraint(
            ["corrected_by"], ["users.id"], name="fk_corrections_corrected_by_users"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "match_id", "event_type", "player_id", "time_ms", name="uq_corrections"
        ),
    )
    op.create_table(
        "share_links",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("match_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("include_video", sa.Boolean(), nullable=False),
        sa.Column("coach_report_for", sa.String(length=2), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        _of_match("share_links"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index("ix_share_links_match", "share_links", ["match_id"])


def downgrade() -> None:
    op.drop_table("share_links")
    op.drop_table("corrections")
    op.drop_table("ring_maps")
    op.drop_table("password_resets")
    op.drop_column("matches", "ring_corners")
    op.drop_column("users", "allow_training")
