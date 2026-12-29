import uuid
from datetime import timedelta

import pytest
from conftest import MATCH, register_and_login

import config
import db
import storage
from models import ArtifactRow, JobRow, VideoRow
from services import jobs
from worker import dispatcher, stages, tasks

API = "/api/v1"


class FakeQueue:
    """Collects the messages. work() plays the worker."""

    def __init__(self):
        self.messages, self.sent = [], []

    def send(self, *message):
        self.messages.append(message)
        self.sent.append(message)

    def one(self, message=None):
        job_id, group, token, *_ = message or self.messages.pop(0)
        tasks.run_group(str(job_id), group, str(token))

    def work(self):
        while self.messages:
            self.one()


@pytest.fixture()
def queue(client, monkeypatch):
    fake, files = FakeQueue(), {}
    monkeypatch.setattr(dispatcher, "send", fake.send)
    monkeypatch.setattr(db, "SessionLocal", client.new_session)
    monkeypatch.setattr(config, "STUB_STAGE_SECONDS", 0)
    monkeypatch.setattr(storage, "write", lambda key, data, _: files.update({key: data}))
    monkeypatch.setattr(storage, "read", lambda key: files[key])
    monkeypatch.setitem(stages.STAGES, "S0", lambda ctx: {"duration_ms": 60_000})
    fake.files = files
    return fake


@pytest.fixture()
def owner(client):
    return register_and_login(client, "first@example.com")


@pytest.fixture()
def video(client, owner):
    """A match that already has an uploaded video: (match_id, video_id)."""
    match_id = client.post(f"{API}/matches", json=MATCH, headers=owner).json()["id"]
    with client.new_session() as session:
        row = VideoRow(
            match_id=uuid.UUID(match_id), filename="v.mp4", content_type="video/mp4",
            size_bytes=1, storage_key="v",
        )  # fmt: skip
        session.add(row)
        session.commit()
        return match_id, str(row.id)


def start(client, headers, video, key=None, **changes):
    match_id, video_id = video
    return client.post(
        f"{API}/matches/{match_id}/analysis-jobs",
        json={"video_id": video_id, **changes},
        headers={**headers, "Idempotency-Key": key or str(uuid.uuid4())},
    )


def get(client, headers, job_id):
    return client.get(f"{API}/jobs/{job_id}", headers=headers).json()


def post(client, headers, job_id, action):
    return client.post(f"{API}/jobs/{job_id}/{action}", headers=headers)


def code(r):
    return r.status_code, r.json()["code"]


def change_job(client, job_id, **values):
    with client.new_session() as session:
        job = session.get(JobRow, uuid.UUID(job_id))
        for name, value in values.items():
            setattr(job, name, value)
        session.commit()


def rescue(client):
    with client.new_session() as session:
        return jobs.rescue_stuck(session)


def break_once(monkeypatch, stage, error):
    """The stage fails the first time and works after that."""
    ran = []

    def broken(ctx):
        ran.append(1)
        if len(ran) == 1:
            raise error
        return {}

    monkeypatch.setitem(stages.STAGES, stage, broken)
    return ran


# ---------- the normal way ----------


def test_job_runs_to_the_end(client, owner, video, queue):
    r = start(client, owner, video)
    assert r.status_code == 202, r.text
    job = r.json()
    assert (job["status"], job["progress"], job["attempts"]) == ("queued", 0, 0)
    assert job["pipeline_release"].startswith("stub")

    queue.one()  # only the first group
    job = get(client, owner, job["id"])
    assert (job["status"], job["stage"], job["progress"]) == ("running", "S0", 5)

    queue.work()
    job = get(client, owner, job["id"])
    assert (job["status"], job["progress"], job["attempts"]) == ("succeeded", 100, 1)
    assert job["finished_at"]
    assert [m[1] for m in queue.sent] == ["ingest", "analyze", "post"]
    assert len(queue.files) == 16
    fakes = [f for f in queue.files.values() if b'"stub": true' in f]
    assert len(fakes) == 15  # every fake result says that it is fake

    match = client.get(f"{API}/matches/{video[0]}", headers=owner).json()
    assert match["status"] == "analyzed"
    assert match["latest_job"]["id"] == job["id"]


def test_stage_weights_add_up_to_100():
    assert sum(stages.WEIGHTS.values()) == 100
    assert sorted(sum(stages.GROUPS.values(), [])) == sorted(stages.WEIGHTS)


# ---------- starting ----------


def test_start_rules(client, owner, video, queue):
    first = start(client, owner, video, key="same-key-1")
    again = start(client, owner, video, key="same-key-1")
    assert again.json()["id"] == first.json()["id"]
    assert len(queue.sent) == 1  # the repeated request started nothing
    other = start(client, owner, video, key="same-key-1", options={"render_video": False})
    assert code(other) == (409, "idempotency_key_reused")
    assert code(start(client, owner, video)) == (409, "job_already_active")
    unknown = (video[0], str(uuid.uuid4()))
    assert code(start(client, owner, unknown)) == (404, "video_not_found")
    release = start(client, owner, video, pipeline_release="9.9.9")
    assert code(release) == (422, "unknown_pipeline_release")

    queue.work()
    assert start(client, owner, video).status_code == 202  # a new one after the end


def test_queue_is_down(client, owner, video, queue, monkeypatch):
    def broken(*_):
        raise ConnectionError

    monkeypatch.setattr(dispatcher, "send", broken)
    assert code(start(client, owner, video)) == (503, "queue_unavailable")
    match = client.get(f"{API}/matches/{video[0]}", headers=owner).json()
    assert match["latest_job"]["error_code"] == "QUEUE_UNAVAILABLE"
    monkeypatch.setattr(dispatcher, "send", queue.send)
    assert post(client, owner, match["latest_job"]["id"], "retry").status_code == 202


# ---------- cancel ----------


def test_cancel_while_waiting(client, owner, video, queue):
    job_id = start(client, owner, video).json()["id"]
    assert post(client, owner, job_id, "cancel").json()["status"] == "canceled"
    queue.work()  # the old message arrives and must do nothing
    assert get(client, owner, job_id)["status"] == "canceled"
    assert queue.files == {}
    assert code(post(client, owner, job_id, "cancel")) == (409, "job_not_cancelable")
    assert code(post(client, owner, job_id, "retry")) == (409, "job_not_retryable")


def test_cancel_in_the_middle_of_a_stage(client, owner, video, queue, monkeypatch):
    job_id = start(client, owner, video).json()["id"]

    def slow(ctx):
        r = post(client, owner, job_id, "cancel")
        assert (r.status_code, r.json()["status"]) == (202, "running")
        ctx.report(0.5)
        raise AssertionError("must have stopped")

    monkeypatch.setitem(stages.STAGES, "S4", slow)
    queue.work()
    assert get(client, owner, job_id)["status"] == "canceled"
    assert not any("/S5/" in f for f in queue.files)
    match = client.get(f"{API}/matches/{video[0]}", headers=owner).json()
    assert match["status"] == "uploaded"


def test_deleting_the_match_stops_the_job(client, owner, video, queue):
    job_id = start(client, owner, video).json()["id"]
    assert client.delete(f"{API}/matches/{video[0]}", headers=owner).status_code == 204
    queue.work()
    assert queue.files == {}
    assert client.get(f"{API}/jobs/{job_id}", headers=owner).status_code == 404


# ---------- errors ----------


def test_temporary_error_is_tried_again_from_the_same_stage(
    client, owner, video, queue, monkeypatch
):
    error = stages.StageError("GPU_OOM", "Out of memory", temporary=True)
    ran = break_once(monkeypatch, "S6", error)
    s1 = []
    monkeypatch.setitem(stages.STAGES, "S1", lambda ctx: s1.append(1) or {})
    job_id = start(client, owner, video).json()["id"]
    queue.one()
    queue.one()
    job = get(client, owner, job_id)
    assert (job["status"], job["error_code"]) == ("retry_scheduled", "GPU_OOM")
    assert queue.sent[-1][3] == 30  # waits before the next try
    queue.work()
    job = get(client, owner, job_id)
    assert (job["status"], job["attempts"], job["error_code"]) == ("succeeded", 2, None)
    assert (len(ran), len(s1)) == (2, 1)  # S1 did not run again


def test_gives_up_after_three_tries(client, owner, video, queue, monkeypatch):
    def always(ctx):
        raise stages.StageError("GPU_OOM", "Out of memory", temporary=True)

    monkeypatch.setitem(stages.STAGES, "S1", always)
    job_id = start(client, owner, video).json()["id"]
    queue.work()
    job = get(client, owner, job_id)
    assert (job["status"], job["attempts"]) == ("failed", 3)


def test_permanent_error_then_retry_by_the_user(
    client, owner, video, queue, monkeypatch
):
    break_once(monkeypatch, "S6", RuntimeError("secret internal text"))
    job_id = start(client, owner, video).json()["id"]
    queue.work()
    job = get(client, owner, job_id)
    assert (job["status"], job["error_code"]) == ("failed", "INTERNAL_ERROR")
    assert "secret" not in str(job)
    before = len(queue.files)

    assert post(client, owner, job_id, "retry").json()["status"] == "queued"
    queue.work()
    assert get(client, owner, job_id)["status"] == "succeeded"
    assert before == 6 and len(queue.files) == 16


# ---------- crashes ----------


def test_repeated_message_does_nothing(client, owner, video, queue):
    start(client, owner, video)
    message = queue.messages[0]
    queue.work()
    files = dict(queue.files)
    queue.one(message)
    assert queue.files == files
    assert len(queue.sent) == 3


def test_dead_worker_is_noticed_and_the_job_continues(client, owner, video, queue):
    job_id = start(client, owner, video).json()["id"]
    queue.one()  # S0 is done
    job_uuid, _, token, *_ = queue.messages.pop()
    dead = tasks._take(job_uuid, token)  # takes the job, then the computer dies
    assert rescue(client) == 0  # still looks alive
    change_job(client, job_id, heartbeat_at=jobs.now() - timedelta(minutes=6))
    assert rescue(client) == 1
    job = get(client, owner, job_id)
    assert (job["status"], job["error_code"]) == ("retry_scheduled", "WORKER_LOST")

    # the "dead" worker wakes up: it must not touch the job any more
    with pytest.raises(tasks.JobTaken):
        dead.report(0.9)
    queue.work()
    assert get(client, owner, job_id)["status"] == "succeeded"
    with client.new_session() as session:
        assert session.query(ArtifactRow).count() == 16


def test_lost_message_is_sent_again(client, owner, video, queue):
    job_id = start(client, owner, video).json()["id"]
    lost = queue.messages.pop()
    assert rescue(client) == 0
    change_job(client, job_id, waiting_since=jobs.now() - timedelta(hours=2))
    assert rescue(client) == 1
    queue.work()
    assert get(client, owner, job_id)["status"] == "succeeded"
    sent = len(queue.sent)
    queue.one(lost)  # it was only late: nothing happens twice
    assert len(queue.sent) == sent


def test_cancel_when_the_worker_is_dead(client, owner, video, queue):
    job_id = start(client, owner, video).json()["id"]
    job_uuid, _, token, *_ = queue.messages.pop()
    tasks._take(job_uuid, token)
    assert post(client, owner, job_id, "cancel").json()["cancel_requested"] is True
    change_job(client, job_id, heartbeat_at=jobs.now() - timedelta(minutes=6))
    rescue(client)
    assert get(client, owner, job_id)["status"] == "canceled"


# ---------- rules ----------


@pytest.mark.parametrize("before", jobs.ALLOWED)
@pytest.mark.parametrize("after", jobs.ALLOWED)
def test_every_state_change(client, owner, video, queue, before, after):
    job_id = start(client, owner, video).json()["id"]
    change_job(client, job_id, status=before)
    with client.new_session() as session:
        job = session.get(JobRow, uuid.UUID(job_id))
        if after in jobs.ALLOWED[before]:
            jobs.transition(session, job, after)
            session.commit()
            assert job.status == after
        else:
            with pytest.raises(ValueError):
                jobs.transition(session, job, after)


def test_other_users_get_404(client, owner, video, queue):
    other = register_and_login(client, "second@example.com", role="athlete")
    assert start(client, other, video).status_code == 404
    job_id = start(client, owner, video).json()["id"]
    assert client.get(f"{API}/jobs/{job_id}", headers=other).status_code == 404
    for action in ("cancel", "retry"):
        assert post(client, other, job_id, action).status_code == 404


def test_retry_is_refused_while_a_newer_job_runs(client, owner, video, queue):
    old = start(client, owner, video).json()["id"]
    change_job(client, old, status="failed")
    start(client, owner, video)
    assert code(post(client, owner, old, "retry")) == (409, "job_already_active")
