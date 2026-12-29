import os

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

import models  # noqa: F401  (registers the tables)
from db import Base
from deps import get_db
from main import app


@pytest.fixture()
def client():
    # One in-memory database per test, so tests cannot affect each other.
    if TEST_DATABASE_URL == "sqlite://":
        engine = create_engine(
            TEST_DATABASE_URL,
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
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
        "/api/v1/auth/register", json={"email": email, "password": PASSWORD, "role": role}
    )
    assert r.status_code == 201, r.text
    r = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}
