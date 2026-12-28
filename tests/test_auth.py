import jwt
from conftest import PASSWORD, register_and_login

import config


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_ready_checks_database(client):
    r = client.get("/ready")
    assert r.status_code == 200
    assert r.json() == {"status": "ready"}


def test_register_never_returns_password(client):
    r = client.post(
        "/api/v1/auth/register",
        json={"email": "Omar@Example.com", "password": PASSWORD, "role": "coach"},
    )
    assert r.status_code == 201
    body = r.json()
    assert body["email"] == "omar@example.com"  # stored in lowercase
    assert "password" not in body and "password_hash" not in body


def test_register_duplicate_email_is_409(client):
    data = {"email": "a@example.com", "password": PASSWORD, "role": "coach"}
    assert client.post("/api/v1/auth/register", json=data).status_code == 201
    assert client.post("/api/v1/auth/register", json=data).status_code == 409
    # different capitalisation is the same email
    data["email"] = "A@EXAMPLE.COM"
    assert client.post("/api/v1/auth/register", json=data).status_code == 409


def test_register_rejects_bad_input(client):
    base = {"email": "a@example.com", "password": PASSWORD, "role": "coach"}
    assert client.post("/api/v1/auth/register", json={**base, "password": "short"}).status_code == 422
    assert client.post("/api/v1/auth/register", json={**base, "email": "nope"}).status_code == 422
    assert client.post("/api/v1/auth/register", json={**base, "role": "admin"}).status_code == 422


def test_login_ok_and_me(client):
    headers = register_and_login(client)
    r = client.get("/api/v1/users/me", headers=headers)
    assert r.status_code == 200
    assert r.json()["email"] == "omar@example.com"
    assert r.json()["role"] == "coach"


def test_login_wrong_password_and_unknown_email_look_the_same(client):
    register_and_login(client)
    wrong_pw = client.post(
        "/api/v1/auth/login", json={"email": "omar@example.com", "password": "wrong-password-1"}
    )
    unknown = client.post(
        "/api/v1/auth/login", json={"email": "ghost@example.com", "password": PASSWORD}
    )
    assert wrong_pw.status_code == unknown.status_code == 401
    assert wrong_pw.json() == unknown.json()


def test_login_rejects_huge_password(client):
    r = client.post(
        "/api/v1/auth/login", json={"email": "a@example.com", "password": "x" * 1000}
    )
    assert r.status_code == 422


def test_protected_routes_need_a_token(client):
    for method, path in [("get", "/api/v1/users/me"), ("get", "/api/v1/matches"), ("post", "/api/v1/matches")]:
        r = getattr(client, method)(path)
        assert r.status_code in (401, 403), path


def test_garbage_token_is_401(client):
    r = client.get("/api/v1/users/me", headers={"Authorization": "Bearer not.a.token"})
    assert r.status_code == 401


def test_token_signed_with_other_secret_is_401(client):
    register_and_login(client)
    fake = jwt.encode({"sub": "x", "exp": 9999999999}, "another-secret-" + "y" * 40, algorithm="HS256")
    r = client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {fake}"})
    assert r.status_code == 401


def test_expired_token_is_401(client):
    headers = register_and_login(client)
    token = headers["Authorization"].split()[1]
    payload = jwt.decode(token, config.JWT_SECRET, algorithms=["HS256"])
    payload["exp"] = 1  # long ago
    expired = jwt.encode(payload, config.JWT_SECRET, algorithm="HS256")
    r = client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {expired}"})
    assert r.status_code == 401


def test_token_without_expiry_is_rejected(client):
    headers = register_and_login(client)
    token = headers["Authorization"].split()[1]
    sub = jwt.decode(token, config.JWT_SECRET, algorithms=["HS256"])["sub"]
    forever = jwt.encode({"sub": sub}, config.JWT_SECRET, algorithm="HS256")
    r = client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {forever}"})
    assert r.status_code == 401


def test_nobody_can_register_as_judge(client):
    r = client.post(
        "/api/v1/auth/register",
        json={"email": "j@example.com", "password": PASSWORD, "role": "judge"},
    )
    assert r.status_code == 403
    assert r.json()["code"] == "role_not_allowed"


def test_errors_use_the_standard_format_and_never_repeat_the_password(client):
    r = client.post(
        "/api/v1/auth/register",
        json={"email": "nope", "password": "hunter2", "role": "coach"},
    )
    assert r.status_code == 422
    assert r.headers["content-type"] == "application/problem+json"
    body = r.json()
    assert body["code"] == "validation_error"
    assert {e["loc"][-1] for e in body["errors"]} == {"email", "password"}
    assert "hunter2" not in r.text


def test_unknown_page_uses_the_standard_format(client):
    r = client.get("/nothing-here")
    assert r.status_code == 404
    assert r.json()["code"] == "not_found"
