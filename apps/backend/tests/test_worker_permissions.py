"""The database must refuse what the worker may not do. Needs a real PostgreSQL."""

import conftest
import pytest
from conftest import start
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import sessionmaker

import db
from db import Base
from scripts.setup_worker_user import RIGHTS, setup
from worker import tasks

pytestmark = pytest.mark.skipif(
    conftest.TEST_DATABASE_URL == "sqlite://", reason="needs TEST_DATABASE_URL"
)


@pytest.fixture()
def worker_db(client):
    owner = make_url(conftest.TEST_DATABASE_URL)
    url = owner.set(username="bas_worker_test", password="it's a test")
    url = url.render_as_string(hide_password=False)
    for _ in range(2):  # running it again must be fine
        setup(conftest.TEST_DATABASE_URL, url)
    engine = create_engine(url)
    yield sessionmaker(bind=engine)
    engine.dispose()


def test_a_full_job_works_with_the_limited_user(
    client, owner, video, queue, worker_db, monkeypatch
):
    monkeypatch.setattr(db, "SessionLocal", worker_db)
    url = f"/api/v1/matches/{video[0]}"
    rounds = {"rounds": [{"round_number": 1, "start_ms": 0, "end_ms": 50_000}]}
    start(client, owner, video)
    queue.one()
    client.put(f"{url}/rounds", json=rounds, headers=owner)
    queue.work()
    client.put(f"{url}/rounds", json=rounds, headers=owner)  # and a rerun
    queue.work()
    match = client.get(url, headers=owner).json()
    assert (match["status"], match["latest_job"]["kind"]) == ("analyzed", "post_rerun")
    tasks.rescue_stuck_jobs()
    tasks.cancel_old_uploads()


CLOSED = sorted(set(Base.metadata.tables) - set(RIGHTS))


def test_the_important_tables_are_closed():
    important = {
        "users", "refresh_tokens", "password_resets", "athletes", "judge_assessments",
        "official_scores", "corrections", "share_links",
        "contact_messages", "payments",
    }  # fmt: skip
    assert set(CLOSED) == important, "decide in setup_worker_user.py what is allowed"


@pytest.mark.parametrize("table", CLOSED)
@pytest.mark.parametrize("command", ["SELECT * FROM {}", "DELETE FROM {}"])
def test_closed_tables(client, worker_db, table, command):
    with (
        worker_db() as session,
        pytest.raises(ProgrammingError, match="permission denied"),
    ):
        session.execute(text(command.format(table)))


@pytest.mark.parametrize(
    "command",
    [
        "DELETE FROM officiating_events",
        "UPDATE matches SET owner_user_id = owner_user_id",
        "DELETE FROM matches",
        "CREATE TABLE extra (id int)",
    ],
)
def test_other_forbidden_things(client, worker_db, command):
    with (
        worker_db() as session,
        pytest.raises(ProgrammingError, match="permission denied"),
    ):
        session.execute(text(command))
