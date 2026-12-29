from datetime import datetime, timedelta, timezone

import httpx
import jwt
import pytest
import redis
from conftest import PASSWORD, register_and_login

import config
import models
from scripts.api_client import StayLoggedIn
from services import ratelimit

API = "/api/v1"
EMAIL = "omar@example.com"
NEW = "a-new-long-password-9"


def login(client, password=PASSWORD, email=EMAIL):
    return client.post(f"{API}/auth/login", json={"email": email, "password": password})


def refresh(client, token):
    return client.post(f"{API}/auth/refresh", json={"refresh_token": token})


def code(r):
    return r.status_code, r.json()["code"]


@pytest.fixture()
def tokens(client):
    register_and_login(client, EMAIL)
    return login(client).json()


def me(client, tokens):
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    return client.get(f"{API}/users/me", headers=headers)


# ---------- staying logged in ----------


def test_refresh_gives_new_working_tokens(client, tokens):
    assert tokens["expires_in"] == 900
    r = refresh(client, tokens["refresh_token"])
    assert r.status_code == 200
    assert r.json()["refresh_token"] != tokens["refresh_token"]
    assert me(client, r.json()).status_code == 200
    assert refresh(client, r.json()["refresh_token"]).status_code == 200


def test_used_token_ends_the_whole_login(client, tokens):
    newer = refresh(client, tokens["refresh_token"]).json()
    other_device = login(client).json()
    assert code(refresh(client, tokens["refresh_token"])) == (
        401,
        "token_reuse_detected",
    )
    # the thief's (or owner's) newer token is dead too, but not the other device
    assert refresh(client, newer["refresh_token"]).status_code == 401
    assert refresh(client, other_device["refresh_token"]).status_code == 200


def test_logout(client, tokens):
    other_device = login(client).json()
    body = {"refresh_token": tokens["refresh_token"]}
    assert client.post(f"{API}/auth/logout", json=body).status_code == 204
    assert refresh(client, tokens["refresh_token"]).status_code == 401
    assert refresh(client, other_device["refresh_token"]).status_code == 200
    unknown = {"refresh_token": "never-existed"}
    assert client.post(f"{API}/auth/logout", json=unknown).status_code == 204


def test_old_and_unknown_tokens(client, tokens):
    assert code(refresh(client, "never-existed")) == (401, "invalid_token")
    with client.new_session() as db:
        past = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.query(models.RefreshTokenRow).update({"expires_at": past})
        db.commit()
    assert code(refresh(client, tokens["refresh_token"])) == (401, "invalid_token")
    login(client)
    with client.new_session() as db:  # the next login tidied up
        assert db.query(models.RefreshTokenRow).count() == 1


def test_only_hashes_are_stored(client, tokens):
    with client.new_session() as db:
        stored = [row.token_hash for row in db.query(models.RefreshTokenRow)]
    assert tokens["refresh_token"] not in stored
    assert all(len(h) == 64 for h in stored)


def test_wrong_kinds_of_access_tokens(client, tokens):
    good = jwt.decode(tokens["access_token"], config.JWT_SECRET, algorithms=["HS256"])
    assert good["typ"] == "access" and good["jti"]
    other_kind = jwt.encode({**good, "typ": "other"}, config.JWT_SECRET)
    unsigned = jwt.encode(good, None, algorithm="none")
    for token in (other_kind, unsigned, tokens["refresh_token"]):
        assert me(client, {"access_token": token}).status_code == 401


# ---------- profile ----------


def change(client, tokens, **body):
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    return client.patch(f"{API}/users/me", json=body, headers=headers)


def test_change_name(client, tokens):
    assert me(client, tokens).json()["display_name"] is None
    assert (
        change(client, tokens, display_name="  Omar ").json()["display_name"] == "Omar"
    )
    assert change(client, tokens, display_name=" ").status_code == 422
    assert change(client, tokens, role="judge").status_code == 422
    assert refresh(client, tokens["refresh_token"]).status_code == 200


def test_change_password(client, tokens):
    assert code(change(client, tokens, new_password=NEW)) == (403, "wrong_password")
    wrong = {"current_password": "not-this-one-1", "new_password": NEW}
    assert code(change(client, tokens, **wrong)) == (403, "wrong_password")
    assert refresh(client, tokens["refresh_token"]).status_code == 200
    tokens = login(client).json()
    right = {"current_password": PASSWORD, "new_password": NEW}
    assert change(client, tokens, **right).status_code == 200
    assert login(client).status_code == 401
    assert login(client, NEW).status_code == 200
    assert refresh(client, tokens["refresh_token"]).status_code == 401  # logged out


# ---------- rate limits ----------


def test_login_limit(client, tokens, counters):
    counters.clear()
    for _ in range(5):
        assert login(client, "wrong-password-1").status_code == 401
    r = login(client)  # even the right password must wait
    assert code(r) == (429, "rate_limited")
    assert r.headers["retry-after"] == "42"
    assert login(client, email="someone@example.com").status_code == 401  # not limited
    assert not any("omar" in key for key in counters)  # no emails in Valkey


def test_register_limit(client, monkeypatch):
    monkeypatch.setattr(config, "REGISTRATIONS_PER_MINUTE", 3)
    codes = [
        client.post(
            f"{API}/auth/register",
            json={"email": f"u{i}@example.com", "password": PASSWORD, "role": "coach"},
        ).status_code
        for i in range(4)
    ]
    assert codes == [201, 201, 201, 429]


def test_general_limit_is_per_user(client, tokens, monkeypatch):
    other = register_and_login(client, "second@example.com")
    monkeypatch.setattr(config, "REQUESTS_PER_MINUTE", 3)
    assert [me(client, tokens).status_code for _ in range(4)] == [200, 200, 200, 429]
    assert client.get(f"{API}/users/me", headers=other).status_code == 200


def test_login_works_when_valkey_is_down(client, tokens, monkeypatch):
    calls = []

    def broken(key):
        calls.append(key)
        raise redis.ConnectionError

    monkeypatch.setattr(ratelimit, "_count", broken)
    monkeypatch.setattr(ratelimit, "_off_until", 0.0)
    assert login(client).status_code == 200
    assert me(client, tokens).status_code == 200
    assert len(calls) == 1  # it does not try (and wait) again for every request


# ---------- the scripts ----------


def test_scripts_stay_logged_in(client, tokens):
    def answer(request):  # the scripts' requests go to the test API
        r = client.request(
            request.method, str(request.url), content=request.content,
            headers=dict(request.headers),
        )  # fmt: skip
        return httpx.Response(r.status_code, content=r.content)

    url = f"http://testserver{API}"
    auth = StayLoggedIn(url, {**tokens, "access_token": "expired"})
    with httpx.Client(
        base_url=url, auth=auth, transport=httpx.MockTransport(answer)
    ) as api:
        assert api.get("/users/me").json()["email"] == EMAIL
        assert auth.tokens["refresh_token"] != tokens["refresh_token"]
        assert api.get("/users/me").status_code == 200
