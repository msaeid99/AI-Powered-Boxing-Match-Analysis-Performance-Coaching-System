import pytest
from botocore.exceptions import EndpointConnectionError
from sqlalchemy.exc import DataError, OperationalError

import queue_client
import storage
from services import users


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_ready_when_everything_works(client, monkeypatch):
    monkeypatch.setattr(queue_client, "check", lambda: None)
    monkeypatch.setattr(storage, "check", lambda: None)
    r = client.get("/ready")
    assert r.status_code == 200
    assert r.json() == {"status": "ready"}


def test_ready_names_what_is_down(client, monkeypatch):
    monkeypatch.setattr(queue_client, "check", lambda: None)

    def broken():
        raise ConnectionError("secret-internal-address")

    monkeypatch.setattr(storage, "check", broken)
    r = client.get("/ready")
    assert r.status_code == 503
    assert r.json()["code"] == "not_ready"
    assert r.json()["detail"] == "Not reachable: storage"
    assert "secret-internal-address" not in r.text


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (OperationalError("SELECT", {}, Exception()), (503, "service_unavailable")),
        (DataError("INSERT", {}, Exception()), (422, "validation_error")),
        (
            EndpointConnectionError(endpoint_url="http://storage"),
            (503, "service_unavailable"),
        ),
    ],
)
def test_problems_outside_our_code(client, monkeypatch, error, expected):
    def broken(*args):
        raise error

    monkeypatch.setattr(users, "login", broken)
    body = {"email": "a@example.com", "password": "x"}
    r = client.post("/api/v1/auth/login", json=body)
    assert (r.status_code, r.json()["code"]) == expected
    assert "SELECT" not in r.text and "storage" not in r.text
