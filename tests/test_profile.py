"""What a user tells about himself: when registering, and later in his profile."""

from datetime import date, timedelta

import pytest

REGISTER, ME = "/api/v1/auth/register", "/api/v1/users/me"
ACCOUNT = {
    "email": "karim@example.com",
    "password": "a-long-password",
    "role": "athlete",
}
ABOUT = {
    "birth_date": "2004-02-29",
    "gender": "male",
    "nationality": "EG",
    "gym": "Cairo Boxing Club",
    "favorite_boxer": "Muhammad Ali",
}


def register(client, **values):
    return client.post(REGISTER, json=ACCOUNT | values)


@pytest.fixture
def headers(client):
    assert register(client, **ABOUT).status_code == 201
    login = {k: ACCOUNT[k] for k in ("email", "password")}
    token = client.post("/api/v1/auth/login", json=login).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def about(answer):
    body = answer.json()
    return {name: body[name] for name in ABOUT}


def test_saved_when_registering(client, headers):
    assert about(client.get(ME, headers=headers)) == ABOUT


def test_all_of_it_is_optional(client):
    answer = register(client)
    assert answer.status_code == 201
    assert about(answer) == dict.fromkeys(ABOUT)


def test_change_one_thing(client, headers):
    answer = client.patch(ME, json={"gym": " New Gym "}, headers=headers)
    assert answer.status_code == 200
    assert about(answer) == ABOUT | {"gym": "New Gym"}


def test_clear_the_texts(client, headers):
    empty = {"gym": "", "favorite_boxer": "  "}
    answer = client.patch(ME, json=empty, headers=headers)
    assert about(answer) == ABOUT | {"gym": None, "favorite_boxer": None}


@pytest.mark.parametrize(
    "wrong",
    [
        {"birth_date": str(date.today() + timedelta(days=1))},
        {"birth_date": str(date.today() - timedelta(days=365))},
        {"birth_date": str(date.today() - timedelta(days=14 * 365))},
        {"birth_date": "1850-01-01"},
        {"birth_date": "2001-02-29"},
        {"gender": "x"},
        {"nationality": "ZZ"},
        {"nationality": "eg"},
        {"nationality": "Egypt"},
        {"gym": "x" * 101},
        {"favorite_boxer": "x" * 101},
    ],
)
def test_impossible_answers(client, headers, wrong):
    other = {"email": "other@example.com"}
    assert register(client, **other, **wrong).status_code == 422
    assert client.patch(ME, json=wrong, headers=headers).status_code == 422
    assert about(client.get(ME, headers=headers)) == ABOUT
