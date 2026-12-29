"""results and scoring

Revision ID: d82b6f04e913
Revises: c5e19a7b3d42
Create Date: 2026-12-29 13:00:00

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d82b6f04e913"
down_revision: Union[str, Sequence[str], None] = "c5e19a7b3d42"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SCORE = "(score_p1 = 10 AND score_p2 BETWEEN 7 AND 9) OR (score_p2 = 10 AND score_p1 BETWEEN 7 AND 9)"


def _job(table: str):
    return sa.ForeignKeyConstraint(
        ["job_id"],
        ["processing_jobs.id"],
        name=f"fk_{table}_job_id_processing_jobs",
        ondelete="CASCADE",
    )


def _match(table: str):
    return sa.ForeignKeyConstraint(
        ["match_id"],
        ["matches.id"],
        name=f"fk_{table}_match_id_matches",
        ondelete="CASCADE",
    )


def _user(table: str, column: str):
    return sa.ForeignKeyConstraint(
        [column], ["users.id"], name=f"fk_{table}_{column}_users"
    )


def upgrade() -> None:
    op.add_column(
        "matches",
        sa.Column("inputs_version", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "processing_jobs",
        sa.Column("kind", sa.String(length=12), server_default="full", nullable=False),
    )
    op.add_column(
        "processing_jobs", sa.Column("source_job_id", sa.Uuid(), nullable=True)
    )
    op.add_column(
        "processing_jobs",
        sa.Column("inputs_version", sa.Integer(), server_default="0", nullable=False),
    )
    op.create_check_constraint(
        "ck_processing_jobs_kind", "processing_jobs", "kind IN ('full', 'post_rerun')"
    )
    op.create_foreign_key(
        "fk_processing_jobs_source_job_id_processing_jobs",
        "processing_jobs",
        "processing_jobs",
        ["source_job_id"],
        ["id"],
    )

    op.create_table(
        "ai_events",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("event_type", sa.String(length=10), nullable=False),
        sa.Column("player_id", sa.String(length=2), nullable=False),
        sa.Column("round_number", sa.Integer(), nullable=True),
        sa.Column("peak_ms", sa.Integer(), nullable=False),
        sa.Column("punch_type", sa.String(length=20), nullable=True),
        sa.Column("outcome", sa.String(length=20), nullable=True),
        sa.Column("document", sa.JSON(), nullable=False),
        _job("ai_events"),
        sa.PrimaryKeyConstraint("event_id"),
    )
    op.create_index(
        "ix_ai_events_job_peak", "ai_events", ["job_id", "peak_ms", "event_id"]
    )
    op.create_table(
        "ai_round_assessments",
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("round_number", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("disclaimer_code", sa.String(length=30), nullable=False),
        sa.Column("document", sa.JSON(), nullable=False),
        sa.CheckConstraint(
            "disclaimer_code = 'AI_ASSIST_NOT_OFFICIAL'",
            name="ck_ai_round_assessments_disclaimer",
        ),
        _job("ai_round_assessments"),
        sa.PrimaryKeyConstraint("job_id", "round_number"),
    )
    op.create_table(
        "job_results",
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("combinations", sa.JSON(), nullable=False),
        sa.Column("analytics", sa.JSON(), nullable=False),
        sa.Column("coach_reports", sa.JSON(), nullable=False),
        _job("job_results"),
        sa.PrimaryKeyConstraint("job_id"),
    )
    op.create_table(
        "judge_assessments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("match_id", sa.Uuid(), nullable=False),
        sa.Column("round_number", sa.Integer(), nullable=False),
        sa.Column("judge_user_id", sa.Uuid(), nullable=False),
        sa.Column("score_p1", sa.Integer(), nullable=False),
        sa.Column("score_p2", sa.Integer(), nullable=False),
        sa.Column("notes", sa.String(length=1000), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(SCORE, name="ck_judge_assessments_score"),
        _match("judge_assessments"),
        _user("judge_assessments", "judge_user_id"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "match_id", "round_number", "judge_user_id", name="uq_judge_assessments"
        ),
    )
    op.create_table(
        "official_scores",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("match_id", sa.Uuid(), nullable=False),
        sa.Column("round_number", sa.Integer(), nullable=False),
        sa.Column("judge_label", sa.String(length=2), nullable=False),
        sa.Column("score_p1", sa.Integer(), nullable=False),
        sa.Column("score_p2", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("verified", sa.Boolean(), nullable=False),
        sa.Column("entered_by", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(SCORE, name="ck_official_scores_score"),
        sa.CheckConstraint(
            "judge_label IN ('J1', 'J2', 'J3', 'J4', 'J5')",
            name="ck_official_scores_label",
        ),
        sa.CheckConstraint(
            "source = 'official_scorecard'", name="ck_official_scores_source"
        ),
        _match("official_scores"),
        _user("official_scores", "entered_by"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "match_id", "round_number", "judge_label", name="uq_official_scores"
        ),
    )
    op.create_table(
        "officiating_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("match_id", sa.Uuid(), nullable=False),
        sa.Column("round_number", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=20), nullable=False),
        sa.Column("player_id", sa.String(length=2), nullable=False),
        sa.Column("time_ms", sa.Integer(), nullable=False),
        sa.Column("points_deducted", sa.Integer(), nullable=False),
        sa.Column("notes", sa.String(length=1000), nullable=True),
        sa.Column("entered_by", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "points_deducted BETWEEN 0 AND 2", name="ck_officiating_events_points"
        ),
        _match("officiating_events"),
        _user("officiating_events", "entered_by"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_officiating_events_match", "officiating_events", ["match_id"])


def downgrade() -> None:
    """Deletes all results and all scores."""
    for table in (
        "officiating_events",
        "official_scores",
        "judge_assessments",
        "job_results",
        "ai_round_assessments",
        "ai_events",
    ):
        op.drop_table(table)
    op.drop_constraint(
        "fk_processing_jobs_source_job_id_processing_jobs",
        "processing_jobs",
        type_="foreignkey",
    )
    op.drop_constraint("ck_processing_jobs_kind", "processing_jobs", type_="check")
    for column in ("inputs_version", "source_job_id", "kind"):
        op.drop_column("processing_jobs", column)
    op.drop_column("matches", "inputs_version")
