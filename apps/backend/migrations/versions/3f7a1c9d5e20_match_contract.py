"""matches: participants, rounds, seeds, soft delete, ordering

Existing matches are kept: p1_name and p2_name move into match_participants.

Revision ID: 3f7a1c9d5e20
Revises: 112ebc4bb2eb
Create Date: 2026-12-28 16:30:00

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "3f7a1c9d5e20"
down_revision: Union[str, Sequence[str], None] = "112ebc4bb2eb"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column("matches", "ruleset", new_column_name="ruleset_id")
    op.alter_column("matches", "rounds", new_column_name="rounds_planned")
    op.add_column("matches", sa.Column("match_date", sa.Date(), nullable=True))
    op.add_column(
        "matches",
        sa.Column(
            "status", sa.String(length=20), server_default="created", nullable=False
        ),
    )
    op.add_column(
        "matches",
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.add_column(
        "matches", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_check_constraint(
        "ck_matches_rounds_planned", "matches", "rounds_planned BETWEEN 1 AND 12"
    )
    op.create_index(
        "ix_matches_owner_created", "matches", ["owner_user_id", "created_at", "id"]
    )

    op.create_table(
        "match_participants",
        sa.Column("match_id", sa.Uuid(), nullable=False),
        sa.Column("player_id", sa.String(length=2), nullable=False),
        sa.Column("corner", sa.String(length=4), nullable=False),
        sa.Column("display_name", sa.String(), nullable=False),
        sa.Column("stance_hint", sa.String(length=10), nullable=True),
        sa.Column("seed_timestamp_ms", sa.Integer(), nullable=True),
        sa.Column("seed_x_norm", sa.Float(), nullable=True),
        sa.Column("seed_y_norm", sa.Float(), nullable=True),
        sa.CheckConstraint(
            "(player_id = 'P1' AND corner = 'red') OR (player_id = 'P2' AND corner = 'blue')",
            name="ck_match_participants_corner",
        ),
        sa.CheckConstraint(
            "(seed_timestamp_ms IS NULL AND seed_x_norm IS NULL AND seed_y_norm IS NULL)"
            " OR (seed_timestamp_ms >= 0 AND seed_x_norm BETWEEN 0 AND 1 AND seed_y_norm BETWEEN 0 AND 1)",
            name="ck_match_participants_seed",
        ),
        sa.ForeignKeyConstraint(
            ["match_id"],
            ["matches.id"],
            name="fk_match_participants_match_id_matches",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("match_id", "player_id"),
    )
    op.create_table(
        "match_rounds",
        sa.Column("match_id", sa.Uuid(), nullable=False),
        sa.Column("round_number", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("start_ms", sa.Integer(), nullable=False),
        sa.Column("end_ms", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(length=10), nullable=False),
        sa.CheckConstraint(
            "round_number BETWEEN 1 AND 12", name="ck_match_rounds_number"
        ),
        sa.CheckConstraint(
            "start_ms >= 0 AND end_ms > start_ms", name="ck_match_rounds_times"
        ),
        sa.ForeignKeyConstraint(
            ["match_id"],
            ["matches.id"],
            name="fk_match_rounds_match_id_matches",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("match_id", "round_number"),
    )

    # Move the existing names before removing the old columns.
    op.execute(
        "INSERT INTO match_participants (match_id, player_id, corner, display_name) "
        "SELECT id, 'P1', 'red', p1_name FROM matches "
        "UNION ALL SELECT id, 'P2', 'blue', p2_name FROM matches"
    )
    op.drop_column("matches", "p1_name")
    op.drop_column("matches", "p2_name")


def downgrade() -> None:
    """Going back loses round times, seeds, dates, and which matches were deleted."""
    for number in ("1", "2"):
        op.add_column(
            "matches", sa.Column(f"p{number}_name", sa.String(), nullable=True)
        )
        op.execute(
            f"UPDATE matches SET p{number}_name = p.display_name FROM match_participants p "
            f"WHERE p.match_id = matches.id AND p.player_id = 'P{number}'"
        )
        op.alter_column("matches", f"p{number}_name", nullable=False)
    op.drop_table("match_rounds")
    op.drop_table("match_participants")
    op.drop_index("ix_matches_owner_created", table_name="matches")
    op.drop_constraint("ck_matches_rounds_planned", "matches", type_="check")
    for column in ("deleted_at", "created_at", "status", "match_date"):
        op.drop_column("matches", column)
    op.alter_column("matches", "rounds_planned", new_column_name="rounds")
    op.alter_column("matches", "ruleset_id", new_column_name="ruleset")
