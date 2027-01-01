"""Forgot password and deleting an account."""

import re
import smtplib
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from conftest import MATCH, PASSWORD, register_and_login, start
from sqlalchemy import func, select

import config
import mailer
import models
import storage
from db import Base
from worker import stages

API = "/api/v1"
EMAIL = "omar@example.com"
NEW = "a-new-long-password-9"


def code(r):
    return r.status_code, r.json()["code"]


def login(client, password=PASSWORD, email=EMAIL):
    return client.post(f"{API}/auth/login", json={"email": email, "password": password})


def ask(client, email=EMAIL):
    return client.post(f"{API}/auth/password-reset", json={"email": email})


def confirm(client, token, password=NEW):
    body = {"token": token, "new_password": password}
    return client.post(f"{API}/auth/password-reset/confirm", json=body)


@pytest.fixture(autouse=True)
def inbox(tmp_path, monkeypatch):
    folder = tmp_path / "fake-inbox"
    monkeypatch.setattr(mailer, "FAKE_INBOX", folder)
    monkeypatch.setattr(config, "SMTP_HOST", "")
    monkeypatch.setattr(config, "RESET_REQUESTS_PER_MINUTE", 100)
    monkeypatch.setattr(config, "RESET_REQUESTS_PER_EMAIL", 100)
    monkeypatch.setattr(config, "RESET_CONFIRMS_PER_MINUTE", 100)
    return lambda: [p.read_text(encoding="utf-8") for p in sorted(folder.glob("*"))]


def token_in(text):
    return re.search(r"#token=(\S+)", text)[1]


@pytest.fixture()
def token(client, inbox):
    register_and_login(client, EMAIL)
    assert ask(client, EMAIL.upper()).status_code == 202
    return token_in(inbox()[0])


# ---------- forgot password ----------


def test_new_password_with_the_link(client, token, inbox):
    old = login(client).json()
    assert f"{config.WEB_APP_URL}/reset-password#token=" in inbox()[0]
    assert confirm(client, token).status_code == 204
    assert login(client).status_code == 401
    assert login(client, NEW).status_code == 200
    body = {"refresh_token": old["refresh_token"]}  # other devices are out
    assert client.post(f"{API}/auth/refresh", json=body).status_code == 401


def test_a_link_works_once(client, token):
    confirm(client, token)
    again = confirm(client, token, "another-password-1")
    assert code(again) == (400, "invalid_reset_token")
    assert login(client, NEW).status_code == 200


def test_using_one_link_ends_the_others(client, token, inbox):
    ask(client)
    other = next(t for t in map(token_in, inbox()) if t != token)
    assert confirm(client, other).status_code == 204
    assert code(confirm(client, token)) == (400, "invalid_reset_token")


def test_changing_the_password_ends_links(client, token):
    headers = {"Authorization": f"Bearer {login(client).json()['access_token']}"}
    body = {"current_password": PASSWORD, "new_password": NEW}
    r = client.patch(f"{API}/users/me", json=body, headers=headers)
    assert r.status_code == 200
    assert code(confirm(client, token, "a-thief-password")) == (
        400,
        "invalid_reset_token",
    )


def test_old_wrong_and_weak(client, token):
    assert code(confirm(client, "never-existed")) == (400, "invalid_reset_token")
    assert confirm(client, token, "short").status_code == 422
    with client.new_session() as db:
        past = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.query(models.PasswordResetRow).update({"expires_at": past})
        db.commit()
    assert code(confirm(client, token)) == (400, "invalid_reset_token")
    assert login(client).status_code == 200


def test_strangers_do_not_learn_who_has_an_account(client, token, inbox):
    known, unknown = ask(client), ask(client, "nobody@example.com")
    assert (known.status_code, known.content) == (unknown.status_code, unknown.content)
    assert len(inbox()) == 2 and not any("nobody@" in text for text in inbox())


def test_only_the_hash_is_stored(client, token):
    with client.new_session() as db:
        row = db.query(models.PasswordResetRow).one()
        assert token not in (row.token_hash, str(row.id)) and len(row.token_hash) == 64


def test_a_mailbox_cannot_be_flooded(client, token, inbox, monkeypatch):
    for _ in range(10):
        assert ask(client).status_code == 202
    assert len(inbox()) == config.RESET_EMAILS_PER_HOUR
    monkeypatch.setattr(config, "RESET_REQUESTS_PER_EMAIL", 2)
    results = [ask(client, "new@example.com").status_code for _ in range(3)]
    assert results == [202, 202, 429]


def test_guessing_is_limited(client, monkeypatch):
    monkeypatch.setattr(config, "RESET_CONFIRMS_PER_MINUTE", 3)
    assert [confirm(client, "x").status_code for _ in range(4)] == [400, 400, 400, 429]


def test_real_mail_server(client, monkeypatch, inbox):
    sent = []

    class Server:
        def __init__(self, host, port, timeout):
            assert (host, port) == ("mail.example.com", 587)

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def starttls(self, context):
            assert context.check_hostname
            sent.append("encrypted")

        def login(self, user, password):
            sent.append((user, password))

        def send_message(self, message):
            sent.append(message)

    monkeypatch.setattr(smtplib, "SMTP", Server)
    monkeypatch.setattr(config, "SMTP_HOST", "mail.example.com")
    monkeypatch.setattr(config, "SMTP_USER", "u")
    monkeypatch.setattr(config, "SMTP_PASSWORD", "p")
    register_and_login(client, EMAIL)
    ask(client)
    assert sent[:2] == ["encrypted", ("u", "p")] and inbox() == []
    assert sent[2]["To"] == EMAIL and "#token=" in sent[2].get_content()


def test_a_broken_mail_server_changes_nothing(client, monkeypatch, caplog):
    def broken(*_, **__):
        raise OSError("secret details")

    monkeypatch.setattr(smtplib, "SMTP", broken)
    monkeypatch.setattr(config, "SMTP_HOST", "mail.example.com")
    register_and_login(client, EMAIL)
    assert ask(client).status_code == 202
    assert "OSError" in caplog.text
    assert "secret details" not in caplog.text and "token=" not in caplog.text


# ---------- deleting the account ----------


@pytest.fixture()
def deleted_folders(monkeypatch):
    folders = []
    monkeypatch.setattr(storage, "delete_folder", folders.append)
    return folders


def delete_me(client, headers, password=PASSWORD):
    body = {"password": password}
    return client.post(f"{API}/users/me/delete", json=body, headers=headers)


def counts(client):
    with client.new_session() as db:
        return {
            t.name: db.scalar(select(func.count()).select_from(t))
            for t in Base.metadata.sorted_tables
        }


def fill(client, headers, video, queue):
    """Puts something in every table that belongs to a user."""
    match = f"{API}/matches/{video[0]}"
    rounds = {"rounds": [{"round_number": 1, "start_ms": 0, "end_ms": 50_000}]}
    client.put(f"{match}/rounds", json=rounds, headers=headers)
    start(client, headers, video)
    queue.work()
    client.put(f"{match}/rounds", json=rounds, headers=headers)
    queue.work()  # a second job that points to the first one
    score = {"score_p1": 10, "score_p2": 9}
    calls = [
        ("PUT", "/rounds/1/judge-assessment", score),
        ("PUT", "/rounds/1/official-score", {**score, "judge_label": "J1"}),
        (
            "POST",
            "/rounds/1/officiating-events",
            {"event_type": "warning", "player_id": "P1", "time_ms": 5},
        ),
        (
            "POST",
            "/corrections",
            {
                "event_type": "punch",
                "player_id": "P1",
                "time_ms": 7,
                "punch_type": "jab",
            },
        ),
        ("POST", "/share-links", {}),
    ]
    for method, path, body in calls:
        r = client.request(method, match + path, json=body, headers=headers)
        assert r.status_code in (200, 201), r.text
    queue.work()
    for path, body in [
        ("/athletes", {"display_name": "Ali"}),
        ("/payments", {"plan": "coach", "method": "card"}),
        (
            "/contact",
            {
                "topic": "question",
                "name": "Ali",
                "email": "a@example.com",
                "message": "How do I start?",
            },
        ),
    ]:
        assert client.post(API + path, json=body, headers=headers).is_success
    with client.new_session() as db:
        match_id = uuid.UUID(video[0])
        db.add(models.RingMapRow(match_id=match_id, model_version="v", positions=[]))
        db.add(
            models.UploadRow(
                match_id=match_id, idempotency_key="k", filename="f", content_type="c",
                size_bytes=1, part_size=1, parts_total=1, storage_key="unfinished",
                storage_upload_id="u1", expires_at=datetime.now(timezone.utc),
            )
        )  # fmt: skip
        db.commit()


def test_everything_is_deleted(
    client, owner, video, queue, deleted_folders, monkeypatch
):
    canceled = []
    monkeypatch.setattr(storage, "cancel_upload", lambda *a: canceled.append(a))
    fill(client, owner, video, queue)
    ask(client, "first@example.com")
    assert all(counts(client).values()), "a new table is missing in this test"
    assert delete_me(client, owner).status_code == 204
    assert not any(counts(client).values())
    videos, picture = deleted_folders
    assert videos == f"matches/{video[0]}/"
    assert picture.startswith("users/")
    assert canceled == [("unfinished", "u1")]
    assert client.get(f"{API}/users/me", headers=owner).status_code == 401
    assert login(client, email="first@example.com").status_code == 401
    register_and_login(client, "first@example.com")  # the email is free again


def test_other_users_keep_everything(client, owner, video, queue, deleted_folders):
    fill(client, owner, video, queue)
    before = counts(client)
    stranger = register_and_login(client, "stranger@example.com")
    client.post(f"{API}/matches", json=MATCH, headers=stranger)
    assert delete_me(client, stranger).status_code == 204
    after = counts(client)
    assert after == before


def test_videos_of_deleted_matches_go_too(client, owner, video, deleted_folders):
    client.delete(f"{API}/matches/{video[0]}", headers=owner)
    delete_me(client, owner)
    videos, picture = deleted_folders
    assert videos == f"matches/{video[0]}/"
    assert picture.startswith("users/")


def test_wrong_password(client, owner, deleted_folders):
    assert code(delete_me(client, owner, "wrong")) == (403, "wrong_password")
    assert client.get(f"{API}/users/me", headers=owner).status_code == 200
    guesses = [delete_me(client, owner, "wrong").status_code for _ in range(5)]
    assert guesses[-1] == 429


def test_storage_is_down(client, owner, video, monkeypatch):
    from botocore.exceptions import EndpointConnectionError

    def down(_):
        raise EndpointConnectionError(endpoint_url="x")

    monkeypatch.setattr(storage, "delete_folder", down)
    assert code(delete_me(client, owner)) == (503, "service_unavailable")
    assert client.get(f"{API}/matches/{video[0]}", headers=owner).status_code == 200


def test_a_busy_worker_stops(client, owner, video, queue, deleted_folders, monkeypatch):
    def deleted_meanwhile(ctx):
        assert delete_me(client, owner).status_code == 204
        return {"stub": True}

    monkeypatch.setitem(stages.STAGES, "S0", deleted_meanwhile)
    start(client, owner, video)
    queue.work()
    assert not any(counts(client).values())
    assert queue.files == {}  # it did not save anything after that
