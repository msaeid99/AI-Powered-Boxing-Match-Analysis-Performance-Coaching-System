import queue_client
import storage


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
