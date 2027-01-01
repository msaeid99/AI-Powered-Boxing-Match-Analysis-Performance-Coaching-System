"""Questions and complaints, test payments, and agreeing to the terms."""

import uuid

import pytest
from sqlalchemy import func, select

import config
import mailer
import storage
from models import ContactMessageRow, PaymentRow

CONTACT, PAY, ME = "/api/v1/contact", "/api/v1/payments", "/api/v1/users/me"
TERMS = "2027-01-02"
MESSAGE = {
    "topic": "complaint",
    "name": "Karim",
    "email": "karim@example.com",
    "message": "The video of my match does not open.",
}


@pytest.fixture
def sent(monkeypatch):
    emails = []
    monkeypatch.setattr(mailer, "send", lambda *email: emails.append(email))
    return emails


def count(client, row):
    with client.new_session() as db:
        return db.scalar(select(func.count()).select_from(row))


def account(client, email="karim@example.com", **values):
    body = {"email": email, "password": "a-long-password", "role": "coach"} | values
    answer = client.post("/api/v1/auth/register", json=body)
    assert answer.status_code == 201
    login = {k: body[k] for k in ("email", "password")}
    token = client.post("/api/v1/auth/login", json=login).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


# ---------- Questions and complaints ----------


def test_a_message_is_saved_and_sent(client, sent, monkeypatch):
    monkeypatch.setattr(config, "SUPPORT_EMAIL", "help@example.com")
    assert client.post(CONTACT, json=MESSAGE).status_code == 202
    with client.new_session() as db:
        row = db.scalars(select(ContactMessageRow)).one()
        assert (row.topic, row.email) == ("complaint", "karim@example.com")
    [(to, subject, text, reply_to)] = sent
    assert (to, reply_to) == ("help@example.com", "karim@example.com")
    assert subject == "Boxing Analysis: complaint"
    assert MESSAGE["message"] in text


def test_no_address_yet(client, sent, monkeypatch):
    monkeypatch.setattr(config, "SUPPORT_EMAIL", "")
    monkeypatch.setattr(config, "SMTP_HOST", "mail.example.com")
    assert client.post(CONTACT, json=MESSAGE).status_code == 202
    assert sent == []  # nobody to send it to, but it is not lost
    assert count(client, ContactMessageRow) == 1


def test_the_answer_goes_to_the_sender(monkeypatch):
    seen = []
    monkeypatch.setattr(config, "SMTP_HOST", "mail.example.com")
    monkeypatch.setattr(mailer, "_send_for_real", seen.append)
    mailer.send("help@example.com", "Hi", "Text", "karim@example.com")
    assert seen[0]["Reply-To"] == "karim@example.com"


@pytest.mark.parametrize(
    "wrong",
    [
        {"topic": "spam"},
        {"email": "nobody"},
        {"email": "a@example.com\nBcc: b@example.com"},
        {"message": "too short"},
        {"message": "x" * 5001},
        {"name": " "},
        {"admin": True},
    ],
)
def test_bad_messages(client, sent, wrong):
    assert client.post(CONTACT, json=MESSAGE | wrong).status_code == 422
    assert count(client, ContactMessageRow) == 0


def test_nobody_can_flood_us(client, sent):
    codes = [client.post(CONTACT, json=MESSAGE).status_code for _ in range(4)]
    assert codes == [202, 202, 202, 429]


def test_deleting_the_account_deletes_messages_and_payments(client, sent, monkeypatch):
    monkeypatch.setattr(storage, "delete_folder", lambda prefix: None)
    headers = account(client)
    client.post(CONTACT, json=MESSAGE, headers=headers)
    # Anybody can type this email, so without login it does not belong to him.
    client.post(CONTACT, json=MESSAGE)
    client.post(PAY, json={"plan": "coach", "method": "card"}, headers=headers)
    body = {"password": "a-long-password"}
    assert client.post(f"{ME}/delete", json=body, headers=headers).status_code == 204
    assert count(client, ContactMessageRow) == 1
    assert count(client, PaymentRow) == 0


# ---------- Payments ----------


def start(client, headers, plan="club", method="wallet"):
    return client.post(PAY, json={"plan": plan, "method": method}, headers=headers)


def finish(client, headers, payment_id, paid=True):
    url = f"{PAY}/{payment_id}/test-result"
    return client.post(url, json={"paid": paid}, headers=headers)


def test_prices(client):
    body = client.get("/api/v1/plans").json()
    assert body["payments"] == "test"
    assert {p["id"]: p["price_egp"] for p in body["plans"]} == {
        "coach": 199,
        "club": 500,
        "event": 100,
    }


def test_pay(client):
    headers = account(client)
    payment = start(client, headers).json()
    assert (payment["amount_egp"], payment["status"]) == (500, "pending")
    assert payment["is_test"] is True
    assert client.get(PAY, headers=headers).json() == []  # not finished yet
    paid = finish(client, headers, payment["id"]).json()
    assert paid["status"] == "paid" and paid["finished_at"]
    assert client.get(PAY, headers=headers).json() == [paid]


def test_the_price_comes_from_the_server(client):
    headers = account(client)
    body = {"plan": "club", "method": "card", "amount_egp": 1}
    assert client.post(PAY, json=body, headers=headers).status_code == 422


def test_a_payment_ends_once(client):
    headers = account(client)
    payment_id = start(client, headers).json()["id"]
    assert finish(client, headers, payment_id, paid=False).json()["status"] == (
        "canceled"
    )
    again = finish(client, headers, payment_id)
    assert (again.status_code, again.json()["code"]) == (409, "payment_finished")


def test_a_new_payment_cancels_the_unfinished_one(client):
    headers = account(client)
    first = start(client, headers).json()["id"]
    second = start(client, headers).json()["id"]
    assert finish(client, headers, first).status_code == 409
    assert finish(client, headers, second).status_code == 200


def test_payments_are_private(client):
    mine, stranger = account(client), account(client, "other@example.com")
    payment_id = start(client, mine).json()["id"]
    assert finish(client, stranger, payment_id).status_code == 404
    assert finish(client, mine, uuid.uuid4()).status_code == 404
    assert client.get(PAY).status_code == 401
    start(client, stranger)  # does not touch the payment of somebody else
    assert finish(client, mine, payment_id).status_code == 200


def test_payments_can_be_closed(client, monkeypatch):
    headers = account(client)
    payment_id = start(client, headers).json()["id"]
    monkeypatch.setattr(config, "PAYMENTS", "off")
    assert client.get("/api/v1/plans").json()["payments"] == "off"
    assert start(client, headers).json()["code"] == "payments_off"
    assert finish(client, headers, payment_id).status_code == 503


# ---------- Terms ----------


def test_agreeing_when_registering(client):
    me = client.get(ME, headers=account(client, terms_version=TERMS)).json()
    assert me["terms_version"] == TERMS and me["terms_accepted_at"]


def test_agreeing_later_keeps_the_first_time(client):
    headers = account(client)
    assert client.get(ME, headers=headers).json()["terms_version"] is None
    yes = {"terms_version": TERMS}
    first = client.patch(ME, json=yes, headers=headers).json()["terms_accepted_at"]
    assert first
    again = client.patch(ME, json=yes, headers=headers).json()["terms_accepted_at"]
    assert again == first


def test_only_the_newest_terms(client):
    old = {"terms_version": "2020-01-01"}
    assert client.patch(ME, json=old, headers=account(client)).status_code == 422
