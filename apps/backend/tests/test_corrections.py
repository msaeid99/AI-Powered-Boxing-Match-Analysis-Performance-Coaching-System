import uuid

import pytest
from conftest import register_and_login, start

import models
from scripts import export_corrections

API = "/api/v1"


def code(r):
    return r.status_code, r.json()["code"]


@pytest.fixture()
def url(client, owner, video, queue):
    start(client, owner, video)
    queue.work()
    return f"{API}/matches/{video[0]}"


def events(client, headers, url, **params):
    r = client.get(f"{url}/results/events", headers=headers, params=params)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture()
def punch(client, owner, url):
    return events(client, owner, url, event_type="punch")["items"][0]


@pytest.fixture()
def defense(client, owner, url):
    return events(client, owner, url, event_type="defense")["items"][0]


def correct(client, headers, url, event, **body):
    path = f"{url}/results/events/{event['event_id']}/correction"
    return client.put(path, json=body, headers=headers)


def other(value, options):
    return next(o for o in options if o != value)


def missed(client, headers, url, **changes):
    body = {
        "event_type": "punch", "player_id": "P1", "time_ms": 7, "punch_type": "jab",
        **changes,
    }  # fmt: skip
    return client.post(f"{url}/corrections", json=body, headers=headers)


def test_a_wrong_punch(client, owner, url, punch):
    right = other(punch["punch_type"], ["jab", "lead_hook"])
    body = {"verdict": "wrong", "punch_type": right, "note": "look at the elbow"}
    r = correct(client, owner, url, punch, **body)
    assert r.status_code == 200, r.text
    assert r.json()["correct"] == {"punch_type": right}
    page = events(client, owner, url)
    assert punch in page["items"], "the AI result must stay as it was"
    [found] = page["corrections"]
    assert found["event_id"] == punch["event_id"]
    assert found["correction"] == r.json()


def test_only_the_difference_is_saved(client, owner, url, punch):
    right = other(punch["outcome"], ["blocked", "missed"])
    body = {"punch_type": punch["punch_type"], "outcome": right}
    r = correct(client, owner, url, punch, verdict="wrong", **body)
    assert r.json()["correct"] == {"outcome": right}
    same = {"punch_type": punch["punch_type"]}
    r = correct(client, owner, url, punch, verdict="wrong", **same)
    assert code(r) == (422, "nothing_changed")


def test_the_wrong_boxer(client, owner, url, punch):
    right = other(punch["player_id"], ["P1", "P2"])
    r = correct(client, owner, url, punch, verdict="wrong", player_id=right)
    assert r.json()["correct"] == {"player_id": right}
    assert r.json()["player_id"] == punch["player_id"]


def test_change_and_undo(client, owner, url, punch):
    first = correct(client, owner, url, punch, verdict="confirmed").json()
    second = correct(client, owner, url, punch, verdict="not_real").json()
    assert first["id"] == second["id"]
    listed = client.get(f"{url}/corrections", headers=owner).json()
    assert [c["verdict"] for c in listed] == ["not_real"]
    path = f"{url}/corrections/{first['id']}"
    assert client.delete(path, headers=owner).status_code == 204
    assert code(client.delete(path, headers=owner)) == (404, "correction_not_found")
    assert events(client, owner, url)["corrections"] == []


@pytest.mark.parametrize(
    "body",
    [
        {"verdict": "wrong"},
        {"verdict": "confirmed", "punch_type": "jab"},
        {"verdict": "wrong", "punch_type": "kick"},
        {"verdict": "maybe"},
        {"verdict": "wrong", "color": "red"},
    ],
)
def test_wrong_requests(client, owner, url, punch, body):
    assert code(correct(client, owner, url, punch, **body)) == (422, "validation_error")


def test_fields_must_fit(client, owner, url, punch, defense):
    r = correct(client, owner, url, punch, verdict="wrong", defense_type="slip")
    assert code(r) == (422, "field_not_allowed")
    r = correct(client, owner, url, defense, verdict="wrong", punch_type="jab")
    assert code(r) == (422, "field_not_allowed")
    right = other(defense["defense_type"], ["slip", "parry"])
    r = correct(client, owner, url, defense, verdict="wrong", defense_type=right)
    assert r.status_code == 200


def test_a_missed_punch(client, owner, url, punch):
    assert missed(client, owner, url).status_code == 201
    again = missed(client, owner, url, punch_type="cross")
    assert again.json()["correct"] == {"punch_type": "cross"}
    assert len(client.get(f"{url}/corrections", headers=owner).json()) == 1
    assert events(client, owner, url)["corrections"] == []
    for wrong in (
        {"punch_type": None},
        {"event_type": "defense"},
        {"event_type": "defense", "punch_type": None},
        {"defense_type": "slip"},
        {"time_ms": -1},
    ):
        assert missed(client, owner, url, **wrong).status_code == 422
    correct(client, owner, url, punch, verdict="confirmed")
    same = {"player_id": punch["player_id"], "time_ms": punch["peak_time_ms"]}
    r = missed(client, owner, url, **same)
    assert code(r) == (409, "already_corrected")


def test_corrections_survive_a_recalculation(client, owner, url, punch, queue):
    correct(client, owner, url, punch, verdict="confirmed")
    rounds = {"rounds": [{"round_number": 1, "start_ms": 0, "end_ms": 50_000}]}
    client.put(f"{url}/rounds", json=rounds, headers=owner)
    queue.work()
    page = events(client, owner, url)
    [found] = page["corrections"]
    assert found["event_id"] != punch["event_id"], "the ids are new"
    event = next(e for e in page["items"] if e["event_id"] == found["event_id"])
    same = ("player_id", "peak_time_ms", "punch_type")
    assert [event[k] for k in same] == [punch[k] for k in same]
    r = correct(client, owner, url, punch, verdict="confirmed")
    assert code(r) == (404, "event_not_found")  # an id from the old results
    assert correct(client, owner, url, event, verdict="not_real").status_code == 200
    assert len(client.get(f"{url}/corrections", headers=owner).json()) == 1


def test_corrections_are_on_the_right_page(client, owner, url):
    items = events(client, owner, url)["items"]
    for event in (items[0], items[3]):
        correct(client, owner, url, event, verdict="confirmed")
    first = events(client, owner, url, limit=2)
    assert [c["event_id"] for c in first["corrections"]] == [items[0]["event_id"]]
    second = events(client, owner, url, limit=2, cursor=first["next_cursor"])
    assert [c["event_id"] for c in second["corrections"]] == [items[3]["event_id"]]


def test_strangers_and_athletes(client, owner, url, punch):
    kept = correct(client, owner, url, punch, verdict="confirmed").json()
    stranger = register_and_login(client, "stranger@example.com")
    for r in (
        correct(client, stranger, url, punch, verdict="not_real"),
        missed(client, stranger, url),
        client.get(f"{url}/corrections", headers=stranger),
        client.delete(f"{url}/corrections/{kept['id']}", headers=stranger),
    ):
        assert code(r) == (404, "match_not_found")
    with client.new_session() as db:
        db.query(models.UserRow).filter_by(email="first@example.com").update(
            {"role": "athlete"}
        )
        db.commit()
    r = correct(client, owner, url, punch, verdict="not_real")
    assert code(r) == (403, "role_not_allowed")
    assert code(missed(client, owner, url)) == (403, "role_not_allowed")


def test_an_event_of_another_match(client, owner, url, punch):
    r = client.post(
        f"{API}/matches",
        headers=owner,
        json={
            "title": "Other", "ruleset_id": "world_boxing_cr", "rounds_planned": 1,
            "participants": [
                {"player_id": "P1", "display_name": "A"},
                {"player_id": "P2", "display_name": "B"},
            ],
        },
    )  # fmt: skip
    empty = f"{API}/matches/{r.json()['id']}"
    r = correct(client, owner, empty, punch, verdict="confirmed")
    assert code(r) == (404, "results_not_ready")
    r = correct(client, owner, url, {"event_id": uuid.uuid4()}, verdict="confirmed")
    assert code(r) == (404, "event_not_found")


# ---------- training data ----------


def export(client):
    with client.new_session() as db:
        found, left_out = export_corrections.examples(db)
        return found, sum(left_out.values())


def allow(client, headers, value):
    body = {"allow_training": value}
    r = client.patch(f"{API}/users/me", json=body, headers=headers)
    assert r.json()["allow_training"] is value


def test_training_data_needs_permission(client, owner, url, punch, video):
    correct(client, owner, url, punch, verdict="not_real", note="Ali is my cousin")
    missed(client, owner, url)
    me = client.get(f"{API}/users/me", headers=owner).json()
    assert me["allow_training"] is False
    assert export(client) == ([], 2)

    allow(client, owner, True)
    [example], left_out = export(client)
    assert left_out == 1, "a correction of a fake result teaches nothing"
    assert example["verdict"] == "missed" and example["ai_said"] is None

    with client.new_session() as db:  # as if a real AI had made the results
        db.query(models.CorrectionRow).filter_by(verdict="not_real").update(
            {"pipeline_release": "real-1"}
        )
        db.commit()
    found, left_out = export(client)
    assert (len(found), left_out) == (2, 0)
    assert found[1]["ai_said"] == punch and found[1]["video_id"] == video[1]
    assert "cousin" not in str(found) and "first@example.com" not in str(found)

    allow(client, owner, False)
    assert export(client) == ([], 2)
    allow(client, owner, True)
    client.delete(url, headers=owner)
    assert export(client) == ([], 0)


def test_the_export_command(client, monkeypatch, tmp_path, capsys):
    file = tmp_path / "c.jsonl"
    monkeypatch.setattr(export_corrections, "SessionLocal", client.new_session)
    monkeypatch.setattr("sys.argv", ["x", "--to", str(file)])
    export_corrections.main()
    assert file.read_text() == "" and "Saved 0 examples" in capsys.readouterr().out
