from datetime import datetime, timedelta, timezone

import pytest
from conftest import register_and_login, start

import config
import models
import storage
from services import sharing

API = "/api/v1"


def code(r):
    return r.status_code, r.json()["code"]


@pytest.fixture(autouse=True)
def links(monkeypatch):
    link = lambda key, seconds: f"https://storage.example/{key}?{seconds}"  # noqa: E731
    monkeypatch.setattr(storage, "public_link", link)


@pytest.fixture()
def url(client, owner, video, queue):
    rounds = {"rounds": [{"round_number": 1, "start_ms": 0, "end_ms": 50_000}]}
    client.put(f"{API}/matches/{video[0]}/rounds", json=rounds, headers=owner)
    start(client, owner, video)
    queue.work()
    return f"{API}/matches/{video[0]}"


def share(client, headers, url, **body):
    r = client.post(f"{url}/share-links", json=body, headers=headers)
    assert r.status_code == 201, r.text
    return r.json(), r.json()["url"].split("#token=")[1]


def visit(client, token):
    return client.get(f"{API}/shared", headers={"X-Share-Token": token})


GONE = (404, "share_link_not_valid")


def test_a_visitor_without_an_account(client, owner, url):
    link, token = share(client, owner, url)
    assert link["url"].startswith(f"{config.WEB_APP_URL}/shared#token=")
    r = visit(client, token)
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    seen = r.json()
    assert seen["title"] == "Final" and seen["is_placeholder"] is True
    assert [p["display_name"] for p in seen["players"]] == ["Ali", "Omar"]
    assert seen["scoring_overview"] and seen["ring_map"] is None
    # not asked for, so not there
    assert seen["video"] is None and seen["coach_reports"] == []


def test_nothing_private_is_shown(client, owner, url):
    score = {"score_p1": 10, "score_p2": 9, "notes": "secret note"}
    client.put(f"{url}/rounds/1/judge-assessment", json=score, headers=owner)
    _, token = share(client, owner, url, include_video=True, coach_report_for="P1")
    me = client.get(f"{API}/users/me", headers=owner).json()
    text = visit(client, token).text
    for private in ("secret note", me["id"], me["email"], "judge", "official"):
        assert private not in text


def test_video_and_one_coach_report(client, owner, url):
    _, token = share(client, owner, url, include_video=True, coach_report_for="P2")
    seen = visit(client, token).json()
    assert seen["video"] == "https://storage.example/v?3600"
    reports = {(r["player_id"], r["language"]) for r in seen["coach_reports"]}
    assert reports == {("P2", "ar"), ("P2", "en")}


def test_the_ring_map_is_shared(client, owner, url, video):
    spot = {"P1": [0.9, 0.5], "P2": [0.5, 0.5], "P1_seen": True, "P2_seen": True}
    with client.new_session() as db:
        match_id = db.query(models.MatchRow).one().id
        positions = [{"time_ms": t, **spot} for t in (0, 40, 400)]
        db.add(
            models.RingMapRow(match_id=match_id, model_version="v", positions=positions)
        )
        db.commit()
    _, token = share(client, owner, url)
    ring_map = visit(client, token).json()["ring_map"]
    assert ring_map["match"]["near_ropes"] == {"P1": 1, "P2": 0}
    assert len(ring_map["positions"]) == 2


def test_a_removed_link(client, owner, url):
    link, token = share(client, owner, url)
    _, other = share(client, owner, url)
    path = f"{url}/share-links/{link['id']}"
    assert client.delete(path, headers=owner).status_code == 204
    assert code(visit(client, token)) == GONE
    assert visit(client, other).status_code == 200
    assert code(client.delete(path, headers=owner)) == (404, "share_link_not_found")


def test_old_and_wrong_links(client, owner, url):
    _, token = share(client, owner, url, expires_in_days=1)
    assert code(visit(client, "never-existed")) == GONE
    assert client.get(f"{API}/shared").status_code == 422
    with client.new_session() as db:
        past = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.query(models.ShareLinkRow).update({"expires_at": past})
        db.commit()
    assert code(visit(client, token)) == GONE
    assert client.get(f"{url}/share-links", headers=owner).json() == []
    for days in (0, 91):
        body = {"expires_in_days": days}
        r = client.post(f"{url}/share-links", json=body, headers=owner)
        assert r.status_code == 422


def test_a_deleted_match_is_not_shared(client, owner, url):
    _, token = share(client, owner, url)
    client.delete(url, headers=owner)
    assert code(visit(client, token)) == GONE


def test_the_list_has_no_tokens(client, owner, url):
    link, token = share(client, owner, url, coach_report_for="P1")
    r = client.get(f"{url}/share-links", headers=owner)
    [listed] = r.json()
    assert listed["id"] == link["id"] and "url" not in listed and token not in r.text
    with client.new_session() as db:
        assert db.query(models.ShareLinkRow).one().token_hash != token


def test_only_the_owner_shares(client, owner, url):
    link, _ = share(client, owner, url)
    stranger = register_and_login(client, "stranger@example.com")
    path = f"{url}/share-links"
    for r in (
        client.post(path, json={}, headers=stranger),
        client.get(path, headers=stranger),
        client.delete(f"{path}/{link['id']}", headers=stranger),
    ):
        assert code(r) == (404, "match_not_found")


def test_limits(client, owner, url, video, monkeypatch):
    monkeypatch.setattr(sharing, "MAX_LINKS", 2)
    _, token = share(client, owner, url)
    share(client, owner, url)
    r = client.post(f"{url}/share-links", json={}, headers=owner)
    assert code(r) == (409, "too_many_links")
    monkeypatch.setattr(config, "SHARED_VIEWS_PER_MINUTE", 2)
    assert [visit(client, token).status_code for _ in range(3)] == [200, 200, 429]


def test_nothing_to_share_yet(client, owner, video):
    path = f"{API}/matches/{video[0]}/share-links"
    r = client.post(path, json={}, headers=owner)
    assert code(r) == (404, "results_not_ready")
