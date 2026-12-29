import os
import uuid

# Set BEFORE the app is imported, so tests never touch the real database or secrets.
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["JWT_SECRET"] = "test-secret-" + "x" * 40
os.environ["ALLOW_JUDGE_SIGNUP"] = "false"
# Port 1 is never open: a test that forgets to fake these fails, not reaches Docker.
os.environ["VALKEY_URL"] = "redis://localhost:1/0"
os.environ["S3_ENDPOINT_URL"] = "http://localhost:1"
os.environ["S3_ACCESS_KEY"] = "test"
os.environ["S3_SECRET_KEY"] = "test"
os.environ.pop("S3_PUBLIC_ENDPOINT_URL", None)
# Optional: run the same tests on a real PostgreSQL. Everything in that database
# is erased, so its name must end in "_test".
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "sqlite://")
if TEST_DATABASE_URL != "sqlite://" and not TEST_DATABASE_URL.endswith("_test"):
    raise RuntimeError("TEST_DATABASE_URL must point to a database ending in _test")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import config
import db as db_module
import models  # noqa: F401  (registers the tables)
import storage
from db import Base
from deps import get_db
from main import app
from services import ratelimit
from worker import dispatcher, stages, tasks


@pytest.fixture()
def client():
    # One in-memory database per test, so tests cannot affect each other.
    if TEST_DATABASE_URL == "sqlite://":
        engine = create_engine(
            TEST_DATABASE_URL,
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        with engine.connect() as connection:  # SQLite ignores foreign keys by default
            connection.exec_driver_sql("PRAGMA foreign_keys = ON")
    else:
        engine = create_engine(TEST_DATABASE_URL)
        Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine)

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        test_client.new_session = TestingSession
        yield test_client
    app.dependency_overrides.clear()
    engine.dispose()


@pytest.fixture(autouse=True)
def counters(monkeypatch):
    """Rate limits count here instead of in Valkey. Empty for every test."""
    counts = {}

    def count(key):
        counts[key] = counts.get(key, 0) + 1
        return counts[key], 42

    monkeypatch.setattr(ratelimit, "_count", count)
    # Tests register many accounts. test_sessions.py tests the real limits.
    monkeypatch.setattr(config, "REGISTRATIONS_PER_MINUTE", 100)
    return counts


PASSWORD = "a-long-password-123"
MATCH = {
    "title": "Final",
    "match_date": "2026-12-28",
    "ruleset_id": "iba_tcr_2026_04_15",
    "rounds_planned": 3,
    "participants": [
        {"player_id": "P1", "display_name": "Ali"},
        {"player_id": "P2", "display_name": "Omar"},
    ],
}


def register_and_login(client, email="omar@example.com", role="coach"):
    r = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": PASSWORD, "role": role},
    )
    assert r.status_code == 201, r.text
    r = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


class FakeQueue:
    """Collects the messages. work() plays the worker."""

    def __init__(self):
        self.messages, self.sent = [], []

    def send(self, *message):
        self.messages.append(message)
        self.sent.append(message)

    def one(self, message=None):
        job_id, group, token, *_ = message or self.messages.pop(0)
        tasks.run_group(str(job_id), group, str(token))

    def work(self):
        while self.messages:
            self.one()


@pytest.fixture()
def queue(client, monkeypatch):
    fake, files = FakeQueue(), {}
    monkeypatch.setattr(dispatcher, "send", fake.send)
    monkeypatch.setattr(db_module, "SessionLocal", client.new_session)
    monkeypatch.setattr(config, "STUB_STAGE_SECONDS", 0)
    monkeypatch.setattr(
        storage, "write", lambda key, data, _: files.update({key: data})
    )
    monkeypatch.setattr(storage, "read", lambda key: files[key])
    monkeypatch.setitem(stages.STAGES, "S0", lambda ctx: {"duration_ms": 60_000})
    fake.files = files
    return fake


@pytest.fixture()
def owner(client):
    return register_and_login(client, "first@example.com")


@pytest.fixture()
def video(client, owner):
    """A match that already has an uploaded video: (match_id, video_id)."""
    match_id = client.post("/api/v1/matches", json=MATCH, headers=owner).json()["id"]
    with client.new_session() as session:
        row = models.VideoRow(
            match_id=uuid.UUID(match_id), filename="v.mp4", content_type="video/mp4",
            size_bytes=1, storage_key="v",
        )  # fmt: skip
        session.add(row)
        session.commit()
        return match_id, str(row.id)


def start(client, headers, video, key=None, **changes):
    match_id, video_id = video
    return client.post(
        f"/api/v1/matches/{match_id}/analysis-jobs",
        json={"video_id": video_id, **changes},
        headers={**headers, "Idempotency-Key": key or str(uuid.uuid4())},
    )
