"""athletes

Revision ID: f5a2c8e61b90
Revises: e41c7d9a2b58
Create Date: 2026-12-29 17:10:00

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f5a2c8e61b90"
down_revision: Union[str, Sequence[str], None] = "e41c7d9a2b58"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "athletes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_user_id", sa.Uuid(), nullable=False),
        sa.Column("display_name", sa.String(length=100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["owner_user_id"], ["users.id"], name="fk_athletes_owner_user_id_users"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_athletes_owner_user_id"), "athletes", ["owner_user_id"])
    op.add_column(
        "match_participants", sa.Column("athlete_id", sa.Uuid(), nullable=True)
    )
    op.create_foreign_key(
        "fk_match_participants_athlete_id_athletes",
        "match_participants",
        "athletes",
        ["athlete_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        op.f("ix_match_participants_athlete_id"), "match_participants", ["athlete_id"]
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_match_participants_athlete_id"), "match_participants")
    op.drop_constraint(
        "fk_match_participants_athlete_id_athletes",
        "match_participants",
        type_="foreignkey",
    )
    op.drop_column("match_participants", "athlete_id")
    op.drop_table("athletes")
