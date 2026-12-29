import uuid
from datetime import datetime, timezone

import pytest
from conftest import MATCH, register_and_login

from models import MatchRow

URL = "/api/v1/matches"


@pytest.fixture()
def owner(client):
    return register_and_login(client, "first@example.com")


@pytest.fixture()
def other(client):
    return register_and_login(client, "second@example.com", role="athlete")


def new_match(client, headers, **changes):
    r = client.post(URL, json={**MATCH, **changes}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


# ---------- create and read ----------


def test_create_and_get(client, owner):
    created = new_match(client, owner, title="  Final  ")
    assert created["title"] == "Final"
    assert created["status"] == "created"
    assert created["rounds"] == []
    assert [
        (p["player_id"], p["corner"], p["display_name"])
        for p in created["participants"]
    ] == [
        ("P1", "red", "Ali"),
        ("P2", "blue", "Omar"),
    ]
    r = client.get(f"{URL}/{created['id']}", headers=owner)
    assert r.status_code == 200
    assert r.json() == created


P1 = {"player_id": "P1", "display_name": "Ali"}
P2 = {"player_id": "P2", "display_name": "Omar"}


@pytest.mark.parametrize(
    "change",
    [
        {"rounds_planned": 0},
        {"rounds_planned": 13},
        {"ruleset_id": "made_up"},
        {"title": "   "},
        {"match_date": "yesterday"},
        {"participants": [P1]},
        {"participants": [P1, P1]},
        {"participants": [P1, {**P2, "display_name": " "}]},
        {"tittle": "typo in a field name"},
    ],
)
def test_create_rejects_bad_input(client, owner, change):
    r = client.post(URL, json={**MATCH, **change}, headers=owner)
    assert r.status_code == 422
    assert r.json()["code"] == "validation_error"


def test_unknown_and_malformed_ids(client, owner):
    r = client.get(f"{URL}/{uuid.uuid4()}", headers=owner)
    assert (r.status_code, r.json()["code"]) == (404, "match_not_found")
    assert client.get(f"{URL}/not-a-uuid", headers=owner).status_code == 422


# ---------- list ----------


def test_pages_have_no_missing_or_repeated_matches(client, owner):
    ids = [new_match(client, owner, title=f"M{i}")["id"] for i in range(5)]
    # Set the times ourselves: some at exactly the same moment, which really
    # happens on Windows, with a page ending in the middle of a pair.
    minutes = dict(zip(ids, [0, 0, 1, 1, 2], strict=True))
    with client.new_session() as db:
        for match_id, minute in minutes.items():
            db.get(MatchRow, uuid.UUID(match_id)).created_at = datetime(
                2026, 1, 1, 12, minute, tzinfo=timezone.utc
            )
        db.commit()
    seen, cursor, sizes = [], None, []
    while True:
        params = {"limit": 2, **({"cursor": cursor} if cursor else {})}
        page = client.get(URL, params=params, headers=owner).json()
        sizes.append(len(page["items"]))
        seen += [m["id"] for m in page["items"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert sorted(seen) == sorted(ids)  # every match exactly once
    assert [minutes[i] for i in seen] == [2, 1, 1, 0, 0]  # newest first
    assert sizes == [2, 2, 1]


def test_exactly_full_page_has_no_next_page(client, owner):
    new_match(client, owner)
    new_match(client, owner)
    page = client.get(URL, params={"limit": 2}, headers=owner).json()
    assert len(page["items"]) == 2 and page["next_cursor"] is None


@pytest.mark.parametrize("cursor", ["garbage", "!!!", "YWJj", "é", "MjAyNnxub3BlfHg="])
def test_bad_cursor(client, owner, cursor):
    r = client.get(URL, params={"cursor": cursor}, headers=owner)
    assert (r.status_code, r.json()["code"]) == (400, "invalid_cursor")


def test_limit_is_checked(client, owner):
    for limit in (0, 101):
        assert (
            client.get(URL, params={"limit": limit}, headers=owner).status_code == 422
        )


# ---------- delete ----------


def test_soft_delete(client, owner):
    keep = new_match(client, owner)["id"]
    gone = new_match(client, owner)["id"]
    assert client.delete(f"{URL}/{gone}", headers=owner).status_code == 204
    assert client.get(f"{URL}/{gone}", headers=owner).status_code == 404
    assert client.delete(f"{URL}/{gone}", headers=owner).status_code == 404
    items = client.get(URL, headers=owner).json()["items"]
    assert [m["id"] for m in items] == [keep]


# ---------- rounds ----------


def rnd(number, start, end):
    return {"round_number": number, "start_ms": start, "end_ms": end}


def test_rounds_are_saved_and_replaced(client, owner):
    url = f"{URL}/{new_match(client, owner)['id']}"
    first = [rnd(1, 0, 180_000), rnd(2, 240_000, 420_000)]
    r = client.put(f"{url}/rounds", json={"rounds": first}, headers=owner)
    assert r.status_code == 200, r.text
    assert r.json()["rounds"][0] == {**first[0], "source": "manual"}

    second = [
        rnd(1, 5_000, 185_000),
        rnd(2, 185_000, 300_000),
        rnd(3, 400_000, 500_000),
    ]
    assert (
        client.put(f"{url}/rounds", json={"rounds": second}, headers=owner).status_code
        == 200
    )
    saved = client.get(url, headers=owner).json()["rounds"]
    assert saved == [{**x, "source": "manual"} for x in second]


@pytest.mark.parametrize(
    "rounds",
    [
        [],
        [rnd(1, 100, 100)],
        [rnd(1, 200, 100)],
        [rnd(1, -1, 100)],
        [rnd(1, 0, 200), rnd(2, 199, 400)],  # overlap
        [rnd(2, 0, 100), rnd(1, 200, 300)],  # wrong order
        [rnd(1, 0, 100), rnd(1, 200, 300)],  # repeated number
        [rnd(4, 0, 100)],  # only 3 rounds planned
    ],
)
def test_bad_rounds_are_rejected_and_old_ones_kept(client, owner, rounds):
    url = f"{URL}/{new_match(client, owner)['id']}"
    client.put(f"{url}/rounds", json={"rounds": [rnd(1, 0, 50)]}, headers=owner)
    assert (
        client.put(f"{url}/rounds", json={"rounds": rounds}, headers=owner).status_code
        == 422
    )
    assert len(client.get(url, headers=owner).json()["rounds"]) == 1


# ---------- identity seeds ----------


def seed(player, x=0.25, y=0.5):
    return {"player_id": player, "timestamp_ms": 1000, "x_norm": x, "y_norm": y}


def test_seeds_are_saved_and_replaced(client, owner):
    url = f"{URL}/{new_match(client, owner)['id']}/identity-seeds"
    assert client.get(url, headers=owner).json() == {"seeds": []}
    both = {"seeds": [seed("P1"), seed("P2", 1, 0)]}
    r = client.put(url, json=both, headers=owner)
    assert r.status_code == 200
    assert r.json() == both == client.get(url, headers=owner).json()
    only_one = {"seeds": [seed("P2", 0.9, 0.1)]}
    client.put(url, json=only_one, headers=owner)
    assert client.get(url, headers=owner).json() == only_one


@pytest.mark.parametrize(
    "seeds",
    [
        [],
        [seed("P1", x=1.01)],
        [seed("P1", y=-0.1)],
        [seed("P3")],
        [seed("P1"), seed("P1")],
    ],
)
def test_bad_seeds_are_rejected(client, owner, seeds):
    url = f"{URL}/{new_match(client, owner)['id']}/identity-seeds"
    assert client.put(url, json={"seeds": seeds}, headers=owner).status_code == 422


# ---------- privacy ----------


def test_other_user_gets_404_everywhere(client, owner, other):
    url = f"{URL}/{new_match(client, owner)['id']}"
    assert client.get(URL, headers=other).json()["items"] == []
    assert client.get(url, headers=other).status_code == 404
    assert client.delete(url, headers=other).status_code == 404
    assert (
        client.put(
            f"{url}/rounds", json={"rounds": [rnd(1, 0, 9)]}, headers=other
        ).status_code
        == 404
    )
    assert (
        client.put(
            f"{url}/identity-seeds", json={"seeds": [seed("P1")]}, headers=other
        ).status_code
        == 404
    )
    assert client.get(f"{url}/identity-seeds", headers=other).status_code == 404
    # nothing changed for the owner
    assert client.get(url, headers=owner).json()["rounds"] == []
