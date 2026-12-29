import uuid

import pytest
from conftest import register_and_login, start
from sqlalchemy import insert
from sqlalchemy.exc import IntegrityError

import contracts
import models
from worker import stages

API = "/api/v1"
ROUNDS = [
    {"round_number": 1, "start_ms": 0, "end_ms": 180_000},
    {"round_number": 2, "start_ms": 240_000, "end_ms": 420_000},
]
DEDUCTION = {
    "event_type": "deduction",
    "player_id": "P1",
    "time_ms": 9,
    "points_deducted": 1,
}


@pytest.fixture(autouse=True)
def long_video(queue, monkeypatch):
    info = {"duration_ms": 430_000, "original_fps": 30.0}
    monkeypatch.setitem(stages.STAGES, "S0", lambda ctx: info)


@pytest.fixture()
def analyzed(client, owner, video, queue):
    """The address of a match with two rounds and finished results."""
    set_rounds(client, owner, video[0], ROUNDS)
    assert start(client, owner, video).status_code == 202
    queue.work()
    return f"{API}/matches/{video[0]}"


def set_rounds(client, headers, match_id, rounds):
    url = f"{API}/matches/{match_id}/rounds"
    r = client.put(url, json={"rounds": rounds}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def read(client, headers, url, **params):
    r = client.get(url, params=params, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def code(r):
    return r.status_code, r.json()["code"]


def value(metrics, key):
    return next(m["value"] for m in metrics if m["metric_key"] == key)


# ---------- reading ----------


def test_no_results_before_the_analysis_ends(client, owner, video, queue):
    pages = ["summary", "events", "analytics", "scoring", "media"]
    pages.append("coaching-report?player_id=P1")
    start(client, owner, video)
    queue.one()
    queue.one()
    for page in pages:
        r = client.get(f"{API}/matches/{video[0]}/results/{page}", headers=owner)
        assert code(r) == (404, "results_not_ready"), page


def test_every_page_says_that_the_data_is_fake(client, owner, analyzed):
    for page in ("summary", "events", "analytics", "scoring", "media"):
        body = read(client, owner, f"{analyzed}/results/{page}")
        assert body["is_placeholder"] is True, page
        assert body["pipeline_release"].startswith("stub")
    report = read(client, owner, f"{analyzed}/results/coaching-report", player_id="P1")
    assert report["is_placeholder"] and "تجريبية" in report["disclaimers"][0]


def test_events_pages_and_filters(client, owner, analyzed):
    url = f"{analyzed}/results/events"
    everything = read(client, owner, url, limit=500)["items"]
    assert len(everything) > 50
    peaks = [e["peak_time_ms"] for e in everything]
    assert peaks == sorted(peaks)
    assert not any(180_000 <= p < 240_000 for p in peaks)  # nothing in the rest

    seen, cursor = [], None
    while True:
        page = read(
            client, owner, url, limit=30, **({"cursor": cursor} if cursor else {})
        )
        seen += page["items"]
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert seen == everything

    for name, wanted in [
        ("player_id", "P2"), ("round_number", 2), ("event_type", "defense"),
        ("punch_type", "jab"), ("outcome", "blocked"),
    ]:  # fmt: skip
        got = read(client, owner, url, limit=500, **{name: wanted})["items"]
        assert got and got == [e for e in everything if e[name] == wanted], name
    bad = client.get(url, params={"punch_type": "kick"}, headers=owner)
    assert bad.status_code == 422
    assert code(client.get(url, params={"cursor": "x"}, headers=owner)) == (
        400,
        "invalid_cursor",
    )

    combos = read(client, owner, url, include="combinations")["combinations"]
    by_id = {e["event_id"]: e for e in everything}
    assert combos
    for c in combos:
        assert c["pattern"] == "-".join(by_id[i]["punch_type"] for i in c["event_ids"])


def test_statistics_agree_with_the_events(client, owner, analyzed):
    events = read(client, owner, f"{analyzed}/results/events", limit=500)["items"]
    data = read(client, owner, f"{analyzed}/results/analytics")
    summary = read(client, owner, f"{analyzed}/results/summary")
    for i, player in enumerate(data["players"]):
        mine = [
            e
            for e in events
            if e["player_id"] == player["player_id"] and e["event_type"] == "punch"
        ]
        match, rounds = player["match"], player["by_round"]
        assert len(match) == 25
        assert value(match, "M01") == len(mine)
        assert sum(value(m, "M01") for m in rounds.values()) == len(mine)
        assert value(match, "M02") == round(len(mine) / 6, 4)  # 6 minutes
        shares = sum(value(match, k) for k in ("M11", "M12", "M13"))
        assert shares == pytest.approx(1, abs=0.001)
        assert summary["players"][i]["totals"]["punches"] == len(mine)
        assert summary["players"][i]["totals"]["landed_ratio"] == value(match, "M11")
    assert summary["players"][0]["display_name"] == "Ali"
    assert len(summary["scoring_overview"]) == 2


def test_without_rounds(client, owner, video, queue):
    start(client, owner, video)
    queue.work()
    url = f"{API}/matches/{video[0]}/results"
    events = read(client, owner, f"{url}/events")["items"]
    assert events and all(e["round_number"] is None for e in events)
    assert read(client, owner, f"{url}/scoring")["ai_round_assessments"] == []


def test_video_too_short_for_any_punch(client, owner, video, queue, monkeypatch):
    monkeypatch.setitem(stages.STAGES, "S0", lambda ctx: {"duration_ms": 500})
    start(client, owner, video)
    queue.work()
    url = f"{API}/matches/{video[0]}/results"
    assert read(client, owner, f"{url}/events")["items"] == []
    metrics = read(client, owner, f"{url}/analytics")["players"][0]["match"]
    assert value(metrics, "M11") is None  # not 0: there was nothing to measure


def test_coach_report_points_to_real_moments(client, owner, analyzed):
    events = read(client, owner, f"{analyzed}/results/events", limit=500)["items"]
    times = {e["event_id"]: e["peak_time_ms"] for e in events}
    url = f"{analyzed}/results/coaching-report"
    for player in ("P1", "P2"):
        ar = read(client, owner, url, player_id=player)
        en = read(client, owner, url, player_id=player, lang="en")
        assert [i["rule_id"] for i in ar["items"]] == [
            i["rule_id"] for i in en["items"]
        ]
        assert ar["items"]
        for item in ar["items"] + en["items"]:
            assert all(times[e["event_id"]] == e["time_ms"] for e in item["evidence"])
    assert client.get(url, headers=owner).status_code == 422


def test_media_link(client, owner, analyzed):
    media = read(client, owner, f"{analyzed}/results/media")
    assert (
        "X-Amz-Signature" in media["original"] and "Expires=3600" in media["original"]
    )
    assert media["annotated"] is None


# ---------- saving ----------


def test_wrong_format_saves_nothing(client, owner, video, queue, monkeypatch):
    good = stages.STAGES["S12"]

    def bad(ctx):
        result = good(ctx)
        result["ai_round_assessments"][1]["suggested_score"] = {"P1": 10, "P2": 7}
        return result

    monkeypatch.setitem(stages.STAGES, "S12", bad)
    set_rounds(client, owner, video[0], ROUNDS)
    job_id = start(client, owner, video).json()["id"]
    queue.work()
    job = read(client, owner, f"{API}/jobs/{job_id}")
    assert (job["status"], job["error_code"]) == ("failed", "CONTRACT_VIOLATION")
    with client.new_session() as session:
        for table in (models.EventRow, models.RoundAssessmentRow, models.ResultRow):
            assert session.query(table).count() == 0


def test_a_new_analysis_does_not_mix_with_the_old_one(
    client, owner, video, analyzed, queue
):
    url = f"{analyzed}/results/events"
    old = read(client, owner, url, limit=5)
    start(client, owner, video)
    queue.one()
    assert read(client, owner, url)["job_id"] == old["job_id"]  # still readable
    queue.work()
    new = read(client, owner, url, limit=5)
    assert new["job_id"] != old["job_id"]
    late = client.get(url, params={"cursor": old["next_cursor"]}, headers=owner)
    assert code(late) == (409, "results_changed")


# ---------- editing after the analysis ----------


def test_new_rounds_repeat_only_the_last_stages(client, owner, video, analyzed, queue):
    before = read(client, owner, f"{analyzed}/results/analytics")
    queue.sent.clear()
    one = [{"round_number": 1, "start_ms": 0, "end_ms": 120_000}]
    job_id = set_rounds(client, owner, video[0], one)["rerun_job_id"]
    assert read(client, owner, analyzed)["status"] == "processing"
    queue.work()
    assert [m[1] for m in queue.sent] == ["post"]  # the GPU was not used
    job = read(client, owner, f"{API}/jobs/{job_id}")
    assert (job["status"], job["kind"]) == ("succeeded", "post_rerun")
    assert job["source_job_id"] == before["job_id"]
    after = read(client, owner, f"{analyzed}/results/analytics")
    assert after["job_id"] == job_id
    assert [r["end_ms"] for r in after["rounds"]] == [120_000]
    with client.new_session() as session:  # the old results are kept
        assert session.get(models.ResultRow, uuid.UUID(before["job_id"]))


@pytest.mark.parametrize("stage", ["S4", "S12"])
def test_rounds_edited_during_the_analysis(
    client, owner, video, queue, monkeypatch, stage
):
    """Before or after S10 read the rounds: the final results have the new ones."""
    good, edited = stages.STAGES[stage], []

    def edit(ctx):
        if not edited:
            edited.append(set_rounds(client, owner, video[0], ROUNDS)["rerun_job_id"])
        return good(ctx)

    monkeypatch.setitem(stages.STAGES, stage, edit)
    job_id = start(client, owner, video).json()["id"]
    queue.work()
    assert edited == [job_id]
    result = read(client, owner, f"{API}/matches/{video[0]}/results/analytics")
    assert len(result["rounds"]) == 2
    assert (result["job_id"] == job_id) == (stage == "S4")
    assert read(client, owner, f"{API}/matches/{video[0]}")["status"] == "analyzed"


def test_failed_rerun_keeps_the_old_results(
    client, owner, video, analyzed, queue, monkeypatch
):
    old = read(client, owner, f"{analyzed}/results/summary")["job_id"]

    def broken(ctx):
        raise RuntimeError

    with monkeypatch.context() as m:
        m.setitem(stages.STAGES, "S11", broken)
        job_id = set_rounds(client, owner, video[0], ROUNDS[:1])["rerun_job_id"]
        queue.work()  # must end: a failing rerun may not start itself again
    match = read(client, owner, analyzed)
    assert (match["status"], match["latest_job"]["status"]) == ("analyzed", "failed")
    assert read(client, owner, f"{analyzed}/results/summary")["job_id"] == old
    client.post(f"{API}/jobs/{job_id}/retry", headers=owner)
    queue.work()
    assert read(client, owner, f"{analyzed}/results/summary")["job_id"] == job_id


# ---------- scores from people ----------


def test_three_levels_stay_separate(client, owner, analyzed, queue):
    ai = read(client, owner, f"{analyzed}/results/scoring")["ai_round_assessments"]
    url = f"{analyzed}/rounds/1"
    mine = {"score_p1": 9, "score_p2": 10, "notes": "close"}
    assert (
        client.put(f"{url}/judge-assessment", json=mine, headers=owner).status_code
        == 200
    )
    mine["score_p1"] = 8
    client.put(f"{url}/judge-assessment", json=mine, headers=owner)
    for label in ("J1", "J2", "J1"):
        body = {"judge_label": label, "score_p1": 10, "score_p2": 9, "verified": True}
        r = client.put(f"{url}/official-score", json=body, headers=owner)
        assert (r.status_code, r.json()["source"]) == (200, "official_scorecard")
    assert queue.messages == []  # human scores never change the AI results
    page = read(client, owner, f"{analyzed}/results/scoring")
    assert page["ai_round_assessments"] == ai
    assert [a["score_p1"] for a in page["judge_assessments"]] == [8]
    assert [s["judge_label"] for s in page["official_scores"]] == ["J1", "J2"]
    assert page["disclaimer_code"] == "AI_ASSIST_NOT_OFFICIAL"


def test_deduction(client, owner, analyzed, queue, monkeypatch):
    good = stages.STAGES["S12"]

    def p1_wins_round_1(ctx):
        result = good(ctx)
        result["ai_round_assessments"][0].update(
            candidate_winner="P1", suggested_score={"P1": 10, "P2": 9}
        )
        return result

    monkeypatch.setitem(stages.STAGES, "S12", p1_wins_round_1)
    url = f"{analyzed}/rounds/1/officiating-events"
    r = client.post(url, json=DEDUCTION, headers=owner)
    assert r.status_code == 201 and r.json()["rerun_job_id"]
    queue.work()
    page = read(client, owner, f"{analyzed}/results/scoring")
    assert page["ai_round_assessments"][0]["review_required"] is True
    assert page["ai_round_assessments"][0]["suggested_score"] == {"P1": 10, "P2": 9}
    derived = page["derived_after_deductions"][0]
    assert (derived["score_p1"], derived["score_p2"], derived["deducted_p1"]) == (
        9,
        9,
        1,
    )
    assert derived["disclaimer_code"] == "AI_ASSIST_NOT_OFFICIAL"

    event = f"{url}/{r.json()['id']}"
    assert (
        client.delete(event.replace("rounds/1", "rounds/2"), headers=owner).status_code
        == 404
    )
    assert client.delete(event, headers=owner).status_code == 204
    queue.work()
    page = read(client, owner, f"{analyzed}/results/scoring")
    assert page["officiating_events"] == []
    assert page["derived_after_deductions"][0]["score_p1"] == 10


def test_scoring_rules(client, owner, analyzed):
    url = f"{analyzed}/rounds/1"

    def put(p1, p2):
        body = {"score_p1": p1, "score_p2": p2}
        return client.put(f"{url}/judge-assessment", json=body, headers=owner)

    for bad in [(10, 10), (9, 9), (10, 6), (11, 9), (8, 7)]:
        assert put(*bad).status_code == 422, bad
    ok = {"score_p1": 10, "score_p2": 9}
    for number in (0, 4):
        r = client.put(
            f"{analyzed}/rounds/{number}/judge-assessment", json=ok, headers=owner
        )
        assert code(r) == (422, "round_out_of_range")
    label = client.put(
        f"{url}/official-score", json={**ok, "judge_label": "J6"}, headers=owner
    )
    assert label.status_code == 422
    for change in ({"points_deducted": 0}, {"points_deducted": 3}, {"player_id": "P3"}):
        r = client.post(
            f"{url}/officiating-events", json={**DEDUCTION, **change}, headers=owner
        )
        assert r.status_code == 422


def test_the_database_itself_refuses_wrong_scores(client, owner, analyzed):
    match_id, user_id = uuid.UUID(analyzed.split("/")[-1]), None
    with client.new_session() as session:
        user_id = session.get(models.MatchRow, match_id).owner_user_id
        bad = {"match_id": match_id, "round_number": 1, "judge_user_id": user_id}
        with pytest.raises(IntegrityError):
            session.execute(
                insert(models.JudgeAssessmentRow).values(
                    **bad, score_p1=10, score_p2=10
                )
            )


# ---------- permissions ----------


def test_athletes_cannot_enter_scores(client, queue):
    athlete = register_and_login(client, "athlete@example.com", role="athlete")
    from conftest import MATCH

    match = client.post(f"{API}/matches", json=MATCH, headers=athlete).json()
    url = f"{API}/matches/{match['id']}/rounds/1"
    ok = {"score_p1": 10, "score_p2": 9}
    calls = [
        ("put", "judge-assessment", ok),
        ("put", "official-score", {**ok, "judge_label": "J1"}),
        ("post", "officiating-events", DEDUCTION),
    ]
    for method, page, body in calls:
        r = getattr(client, method)(f"{url}/{page}", json=body, headers=athlete)
        assert code(r) == (403, "role_not_allowed"), page


def test_other_users_get_404(client, owner, analyzed):
    other = register_and_login(client, "second@example.com")
    for page in (
        "summary",
        "events",
        "analytics",
        "scoring",
        "media",
        "coaching-report?player_id=P1",
    ):
        assert (
            client.get(f"{analyzed}/results/{page}", headers=other).status_code == 404
        )
    url = f"{analyzed}/rounds/1"
    ok = {"score_p1": 10, "score_p2": 9}
    assert (
        client.put(f"{url}/judge-assessment", json=ok, headers=other).status_code == 404
    )
    assert (
        client.post(
            f"{url}/officiating-events", json=DEDUCTION, headers=other
        ).status_code
        == 404
    )


def test_contract_catches_a_dangling_reference(client, owner, analyzed):
    events = read(client, owner, f"{analyzed}/results/events", limit=5)["items"]
    data = read(client, owner, f"{analyzed}/results/analytics")
    analytics = {k: data[k] for k in contracts.Analytics.model_fields}
    combo = {
        "combination_id": str(uuid.uuid4()), "player_id": "P1", "round_number": 1,
        "event_ids": [events[0]["event_id"], str(uuid.uuid4())], "pattern": "x",
        "start_time_ms": 0, "end_time_ms": 1,
    }  # fmt: skip
    for e in events:
        e["related_event_id"] = None
    with pytest.raises(ValueError, match="does not exist"):
        contracts.Results(
            events=events, combinations=[combo], analytics=analytics,
            ai_round_assessments=[], coach_reports=[],
        )  # fmt: skip
