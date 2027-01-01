"""date of birth, gender, nationality, gym and favorite boxer of a user

Revision ID: b3f8d1a6c240
Revises: a7d3e9c4b815
Create Date: 2027-01-01 23:20:00

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b3f8d1a6c240"
down_revision: Union[str, Sequence[str], None] = "a7d3e9c4b815"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # All empty for the accounts that already exist.
    with op.batch_alter_table("users") as users:
        users.add_column(sa.Column("birth_date", sa.Date(), nullable=True))
        users.add_column(sa.Column("gender", sa.String(length=6), nullable=True))
        users.add_column(sa.Column("nationality", sa.String(length=2), nullable=True))
        users.add_column(sa.Column("gym", sa.String(length=100), nullable=True))
        users.add_column(
            sa.Column("favorite_boxer", sa.String(length=100), nullable=True)
        )
        users.create_check_constraint("ck_users_gender", "gender IN ('female', 'male')")


def downgrade() -> None:
    with op.batch_alter_table("users") as users:
        users.drop_constraint("ck_users_gender", type_="check")
        for name in ("favorite_boxer", "gym", "nationality", "gender", "birth_date"):
            users.drop_column(name)
