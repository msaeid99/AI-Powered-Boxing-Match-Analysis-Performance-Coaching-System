"""Gives the worker its own database user, with only the rights it needs.

    uv run python -m scripts.setup_worker_user

The database itself then refuses if AI code ever tries to write a judge's or an
official score, or to read the accounts. Run it after every migration (scripts.start
does): a new table is closed to the worker until it is listed here.
"""

import os

import psycopg
from psycopg import sql
from sqlalchemy.engine import make_url

import config

READ = "SELECT"
RIGHTS = {
    "matches": "SELECT, UPDATE (status)",
    "match_participants": READ,
    "match_rounds": READ,
    "videos": READ,
    "officiating_events": READ,
    "upload_sessions": "SELECT, UPDATE (status)",
    "processing_jobs": "SELECT, INSERT, UPDATE",
    "job_artifacts": "SELECT, INSERT",
    "ai_events": "SELECT, INSERT, DELETE",
    "ai_round_assessments": "SELECT, INSERT, DELETE",
    "job_results": "SELECT, INSERT, DELETE",
    "ring_maps": "SELECT, INSERT, DELETE",
    # Not here on purpose: users, refresh_tokens, password_resets, athletes,
    # judge_assessments, official_scores, corrections, share_links
}


def setup(owner_url: str, worker_url: str) -> None:
    worker = make_url(worker_url)
    name = sql.Identifier(worker.username or "")
    owner = make_url(owner_url).set(drivername="postgresql")
    with psycopg.connect(owner.render_as_string(hide_password=False)) as db:
        # Two setups at the same moment would disturb each other.
        db.execute("SELECT pg_advisory_xact_lock(4711)")
        exists = db.execute(
            "SELECT 1 FROM pg_roles WHERE rolname = %s", [worker.username]
        ).fetchone()
        db.execute(
            sql.SQL("{} ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD {}")
            .format(
                sql.SQL("ALTER" if exists else "CREATE"),
                name,
                sql.Literal(worker.password),
            )
        )  # fmt: skip
        db.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(name))
        # Start from nothing, so a right removed above is really removed.
        db.execute(
            sql.SQL("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {}").format(name)
        )
        for table, rights in RIGHTS.items():
            db.execute(
                sql.SQL("GRANT {} ON {} TO {}").format(
                    sql.SQL(rights), sql.Identifier(table), name
                )
            )


if __name__ == "__main__":
    url = os.environ.get("WORKER_DATABASE_URL")
    if not url:
        raise SystemExit("Run first: uv run python -m scripts.setup_env")
    setup(config.DATABASE_URL, url)
    print("The worker has its own database user")
