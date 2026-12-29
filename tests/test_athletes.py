import uuid
from datetime import datetime, timedelta, timezone

import pytest
from conftest import MATCH, register_and_login

import models

API = "/api/v1"
START = datetime(2026, 1, 1, tzinfo=timezone.utc)


def metric(key, value):
    return {
        "metric_key": key, "value": value, "unit": "count", "numerator": None,
        "denominator": None, "sample_size": 5, "coverage": 1, "reliability": 0.5,
        "definition_ref": "x",
    }  # fmt: skip


@pytest.fixture()
def world(client, owner):
    return World(client, owner)


class World:
    """Short ways to make athletes and analyzed matches with known numbers."""

    def __init__(self, client, headers):
        self.client, self.headers, self.day = client, headers, 0

    def call(self, method, url, **more):
        return self.client.request(method, API + url, headers=self.headers, **more)

    def athlete(self, name):
        r = self.call("POST", "/athletes", json={"display_name": name})
        assert r.status_code == 201, r.text
        return r.json()["id"]

    def match(self, p1=None, p2=None, **changes):
        people = [
            {**p, "athlete_id": a}
            for p, a in zip(MATCH["participants"], (p1, p2), strict=True)
        ]
        body = {**MATCH, "participants": people, **changes}
        r = self.call("POST", "/matches", json=body)
        assert r.status_code == 201, r.text
        return r.json()["id"]

    def results(self, match_id, p1, p2, release="stub-0.1.0", catalog="1.0"):
        """p1 and p2 are the punches (M01) of each side."""
        self.day += 1
        with self.client.new_session() as db:
            key = {"match_id": uuid.UUID(match_id)}
            video = db.query(models.VideoRow).filter_by(**key).first()
            if video is None:
                video = models.VideoRow(
                    **key, filename="v", content_type="v", size_bytes=1, storage_key="v"
                )
                db.add(video)
                db.flush()
            job = models.JobRow(
                **key, video_id=video.id, idempotency_key=str(self.day),
                pipeline_release=release, render_video=False, status="succeeded",
                finished_at=START + timedelta(days=self.day),
            )  # fmt: skip
            db.add(job)
            db.flush()
            players = [
                {
                    "player_id": side,
                    "match": [metric("M01", value), metric("M02", None)],
                    "by_round": {},
                }
                for side, value in (("P1", p1), ("P2", p2))
            ]
            analytics = {
                "metrics_catalog_version": catalog, "rounds": [],
                "players": players, "comparisons": [],
            }  # fmt: skip
            db.add(
                models.ResultRow(
                    job_id=job.id,
                    combinations=[],
                    analytics=analytics,
                    coach_reports=[],
                )
            )
            db.commit()

    def history(self, athlete, key="M01"):
        r = self.call("GET", f"/athletes/{athlete}/history", params={"metric_key": key})
        assert r.status_code == 200, r.text
        return r.json()

    def compare(self, a, b):
        return self.call("GET", "/matches/compare", params={"a": a, "b": b})


def code(r):
    return r.status_code, r.json()["code"]


# ---------- the list ----------


def test_athletes_list(client, world):
    omar, ali = world.athlete(" omar "), world.athlete("Ali")
    names = [a["display_name"] for a in world.call("GET", "/athletes").json()]
    assert names == ["Ali", "omar"]
    r = world.call("PATCH", f"/athletes/{omar}", json={"display_name": "Omar G"})
    assert r.json()["display_name"] == "Omar G"

    match = world.match(p1=omar, p2=ali)
    assert world.call("DELETE", f"/athletes/{omar}").status_code == 204
    people = world.call("GET", f"/matches/{match}").json()["participants"]
    assert [p["athlete_id"] for p in people] == [None, ali]


def test_link_later(world):
    omar, ali = world.athlete("Omar"), world.athlete("Ali")
    match = world.match(p1=omar)
    url = f"/matches/{match}/participants/P2/athlete"
    r = world.call("PUT", url, json={"athlete_id": omar})
    assert code(r) == (422, "same_athlete_twice")
    r = world.call("PUT", url, json={"athlete_id": str(uuid.uuid4())})
    assert code(r) == (404, "athlete_not_found")
    r = world.call("PUT", url, json={"athlete_id": ali})
    assert [p["athlete_id"] for p in r.json()["participants"]] == [omar, ali]
    r = world.call("PUT", url, json={"athlete_id": None})
    assert [p["athlete_id"] for p in r.json()["participants"]] == [omar, None]


def test_other_users_athletes_are_hidden(client, world):
    omar = world.athlete("Omar")
    mine = world.match(p1=omar)
    world.results(mine, 1, 2)
    thief = World(client, register_and_login(client, "thief@example.com"))
    missing = (404, "athlete_not_found")
    assert thief.call("GET", "/athletes").json() == []
    url = f"/athletes/{omar}"
    assert code(thief.call("PATCH", url, json={"display_name": "x"})) == missing
    assert code(thief.call("DELETE", url)) == missing
    assert code(thief.call("GET", f"{url}/history?metric_key=M01")) == missing
    people = [{**p, "athlete_id": omar} for p in MATCH["participants"][:1]]
    body = {**MATCH, "participants": people + MATCH["participants"][1:]}
    assert code(thief.call("POST", "/matches", json=body)) == missing
    link = f"/matches/{thief.match()}/participants/P1/athlete"
    assert code(thief.call("PUT", link, json={"athlete_id": omar})) == missing
    assert thief.compare(mine, thief.match()).status_code == 404


# ---------- history ----------


def test_history_follows_the_boxer(world):
    omar = world.athlete("Omar")
    late = world.match(p1=omar, match_date="2026-05-01", title="late")
    early = world.match(p2=omar, match_date="2026-02-01", title="early")
    middle = world.match(p1=omar, match_date="2026-03-01", title="middle")
    waiting, deleted = world.match(p1=omar), world.match(p1=omar)
    world.results(late, 30, 1)
    world.results(early, 2, 10)  # here he was P2
    world.results(middle, 99, 3)
    world.results(middle, 20, 3)  # analyzed again: only the newest counts
    world.results(deleted, 500, 500)
    world.call("DELETE", f"/matches/{deleted}")

    result = world.history(omar)
    points = [(p["title"], p["player_id"], p["value"]) for p in result["points"]]
    assert points == [("early", "P2", 10), ("middle", "P1", 20), ("late", "P1", 30)]
    assert (result["unit"], result["warnings"]) == ("count", ["placeholder_data"])
    assert waiting not in {p["match_id"] for p in result["points"]}
    assert [p["value"] for p in world.history(omar, "M02")["points"]] == [None] * 3
    assert world.history(omar, "M03")["points"] == []
    bad = world.call("GET", f"/athletes/{omar}/history?metric_key=M26")
    assert bad.status_code == 422


def test_history_warns_about_mixed_versions(world):
    omar = world.athlete("Omar")
    for release, catalog in (("ai-1.0", "1.0"), ("ai-2.0", "2.0")):
        world.results(world.match(p1=omar), 5, 5, release, catalog)
    warnings = world.history(omar)["warnings"]
    assert warnings == ["different_pipelines", "different_metric_definitions"]


# ---------- comparing ----------


def test_compare(world):
    omar, ali = world.athlete("Omar"), world.athlete("Ali")
    a, b = world.match(p1=omar), world.match(p1=ali, p2=omar)
    world.results(a, 10, 77)
    assert code(world.compare(a, b)) == (404, "results_not_ready")
    world.results(b, 88, 25)
    result = world.compare(a, b).json()
    (change,) = result["athletes"]
    assert change["athlete"]["display_name"] == "Omar"
    assert (change["a"]["player_id"], change["b"]["player_id"]) == ("P1", "P2")
    punches, per_minute = change["metrics"]
    assert (punches["a"], punches["b"], punches["diff"]) == (10, 25, 15)
    assert per_minute["diff"] is None  # nothing was measured
    assert result["warnings"] == ["placeholder_data"]


def test_compare_a_rematch(world):
    omar, ali = world.athlete("Omar"), world.athlete("Ali")
    a, b = world.match(omar, ali), world.match(ali, omar)
    world.results(a, 10, 20)
    world.results(b, 21, 12)
    changes = {
        c["athlete"]["display_name"]: c["metrics"][0]["diff"]
        for c in world.compare(a, b).json()["athletes"]
    }
    assert changes == {"Omar": 2, "Ali": 1}


def test_compare_refuses_what_makes_no_sense(world):
    omar, ali = world.athlete("Omar"), world.athlete("Ali")
    a, b, nobody = world.match(p1=omar), world.match(p1=ali), world.match()
    for match in (a, b, nobody):
        world.results(match, 1, 1)
    assert code(world.compare(a, a)) == (422, "same_match")
    assert code(world.compare(a, b)) == (409, "no_common_athlete")
    assert code(world.compare(a, nobody)) == (409, "no_common_athlete")


def test_different_definitions_are_never_subtracted(world):
    omar = world.athlete("Omar")
    a, b = world.match(p1=omar), world.match(p1=omar)
    world.results(a, 1, 1, "ai-1.0", "1.0")
    world.results(b, 9, 1, "ai-1.0", "2.0")
    result = world.compare(a, b).json()
    first = result["athletes"][0]["metrics"][0]
    assert (first["a"], first["b"], first["diff"]) == (1, 9, None)
    assert result["warnings"] == ["different_metric_definitions"]
