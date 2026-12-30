import hashlib
import os
import subprocess
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import imageio_ffmpeg
import pytest
from conftest import MATCH, PASSWORD, register_and_login
from moto.server import ThreadedMotoServer

import config
import storage
from models import UploadRow
from services import clips

API = "/api/v1"
PART = 5 * 1024**2  # the smallest part S3 allows
VIDEO = b"\x00\x00\x00\x18ftypmp42" + os.urandom(2 * PART + 1000)  # 3 parts


@pytest.fixture(scope="module")
def s3():
    """A pretend S3 over real HTTP, or a real one if TEST_S3_ENDPOINT_URL is set."""
    real = os.environ.get("TEST_S3_ENDPOINT_URL")
    server = None
    if not real:
        server = ThreadedMotoServer(port=0)
        server.start()
        host, port = server.get_host_and_port()
    endpoint = real or f"http://127.0.0.1:{port}"
    client = storage.make_client(
        os.environ.get("TEST_S3_ACCESS_KEY", "test"),
        os.environ.get("TEST_S3_SECRET_KEY", "test"),
        endpoint,
    )
    if server:
        client.create_bucket(Bucket=config.S3_BUCKET)
    yield client
    if server:
        server.stop()


@pytest.fixture(autouse=True)
def use_s3(s3, monkeypatch):
    monkeypatch.setattr(storage, "client", s3)
    monkeypatch.setattr(storage, "public_client", s3)
    monkeypatch.setattr(config, "UPLOAD_PART_SIZE", PART)


@pytest.fixture()
def owner(client):
    return register_and_login(client, "first@example.com")


def new_match(client, headers):
    return client.post(f"{API}/matches", json=MATCH, headers=headers).json()["id"]


def start(client, headers, match_id, size=len(VIDEO), key=None, **changes):
    body = {"filename": "final.mp4", "size_bytes": size, "content_type": "video/mp4"}
    return client.post(
        f"{API}/matches/{match_id}/uploads",
        json={**body, **changes},
        headers={**headers, "Idempotency-Key": key or str(uuid.uuid4())},
    )


def send(client, headers, upload_id, data, numbers):
    r = client.post(
        f"{API}/uploads/{upload_id}/parts:sign",
        json={"part_numbers": numbers},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    etags = []
    for part in r.json()["parts"]:
        n = part["part_number"]
        put = httpx.put(
            part["url"], content=data[(n - 1) * PART : n * PART], timeout=60
        )
        assert put.status_code == 200, put.text
        etags.append({"part_number": n, "etag": put.headers["etag"]})
    return etags


def complete(client, headers, upload_id, parts):
    return client.post(
        f"{API}/uploads/{upload_id}/complete", json={"parts": parts}, headers=headers
    )


def code(r):
    return r.status_code, r.json()["code"]


def test_upload_with_resume_keeps_the_file_identical(client, owner):
    match_id = new_match(client, owner)
    r = start(client, owner, match_id)
    assert r.status_code == 201, r.text
    assert (r.json()["part_size"], r.json()["parts_total"]) == (PART, 3)
    upload_id = r.json()["upload_id"]
    state_url = f"{API}/uploads/{upload_id}"

    # parts 1 and 3 arrive, then the connection drops
    first = send(client, owner, upload_id, VIDEO, [1, 3])
    state = client.get(state_url, headers=owner).json()
    assert [p["part_number"] for p in state["uploaded"]] == [1, 3]
    assert code(complete(client, owner, upload_id, first)) == (409, "part_mismatch")

    # resume: only part 2 is missing; part 1 is sent twice, which must not hurt
    rest = send(client, owner, upload_id, VIDEO, [1, 2])
    parts = [rest[0], rest[1], first[1]]
    r = complete(client, owner, upload_id, parts)
    assert r.status_code == 200, r.text
    assert r.json()["size_bytes"] == len(VIDEO)
    # the browser did not get the answer and asks again
    assert complete(client, owner, upload_id, parts).json() == r.json()

    match = client.get(f"{API}/matches/{match_id}", headers=owner).json()
    assert match["status"] == "uploaded"
    assert [v["id"] for v in match["videos"]] == [r.json()["video_id"]]
    state = client.get(state_url, headers=owner).json()
    assert (state["status"], state["video_id"]) == ("completed", r.json()["video_id"])

    saved = storage.read(f"matches/{match_id}/original/{upload_id}.mp4")
    assert hashlib.sha256(saved).digest() == hashlib.sha256(VIDEO).digest()

    assert code(start(client, owner, match_id)) == (409, "video_already_uploaded")
    assert client.delete(state_url, headers=owner).status_code == 409


def test_complete_works_after_a_crash_in_the_middle(client, owner):
    match_id = new_match(client, owner)
    upload_id = start(client, owner, match_id).json()["upload_id"]
    parts = send(client, owner, upload_id, VIDEO, [1, 2, 3])
    # storage joined the parts, but the server stopped before saving it
    with client.new_session() as db:
        row = db.get(UploadRow, uuid.UUID(upload_id))
        path, sid = row.storage_key, row.storage_upload_id
    storage.finish_upload(path, sid, storage.list_parts(path, sid))
    assert complete(client, owner, upload_id, parts).status_code == 200


def test_wrong_etag_and_wrong_size_are_refused(client, owner):
    upload_id = start(client, owner, new_match(client, owner)).json()["upload_id"]
    parts = send(client, owner, upload_id, VIDEO, [1, 2, 3])
    bad = [{**parts[0], "etag": "0" * 32}, *parts[1:]]
    assert code(complete(client, owner, upload_id, bad)) == (409, "part_mismatch")

    # says 10 bytes less than it really sends
    upload_id = start(
        client, owner, new_match(client, owner), size=len(VIDEO) - 10
    ).json()["upload_id"]
    parts = send(client, owner, upload_id, VIDEO, [1, 2, 3])
    assert code(complete(client, owner, upload_id, parts)) == (409, "part_mismatch")


def test_a_file_that_is_not_a_video_is_refused_and_deleted(client, owner):
    match_id = new_match(client, owner)
    upload_id = start(client, owner, match_id, size=11).json()["upload_id"]
    parts = send(client, owner, upload_id, b"hello world", [1])
    assert code(complete(client, owner, upload_id, parts)) == (422, "not_a_video")
    assert storage.size_of(f"matches/{match_id}/original/{upload_id}.mp4") is None
    assert start(client, owner, match_id).status_code == 201  # may try again


def test_start_rules(client, owner):
    match_id = new_match(client, owner)
    too_big = start(client, owner, match_id, size=4 * 1024**3 + 1)
    assert code(too_big) == (413, "too_large")
    assert start(client, owner, match_id, size=4 * 1024**3).status_code == 201
    wrong_type = start(client, owner, match_id, content_type="video/avi")
    assert code(wrong_type) == (415, "unsupported_media_type")
    assert start(client, owner, match_id, size=0).status_code == 422
    no_key = client.post(
        f"{API}/matches/{match_id}/uploads",
        json={"filename": "a", "size_bytes": 1, "content_type": "video/mp4"},
        headers=owner,
    )
    assert no_key.status_code == 422


def test_same_key_returns_the_same_upload(client, owner):
    match_id = new_match(client, owner)
    a = start(client, owner, match_id, key="same-key-1")
    b = start(client, owner, match_id, key="same-key-1")
    assert a.json()["upload_id"] == b.json()["upload_id"]
    other = start(client, owner, match_id, key="same-key-1", size=5)
    assert code(other) == (409, "idempotency_key_reused")


def test_sign_rules_and_cancel(client, owner):
    upload_id = start(client, owner, new_match(client, owner)).json()["upload_id"]
    url = f"{API}/uploads/{upload_id}"

    def sign(numbers):
        return client.post(
            f"{url}/parts:sign", json={"part_numbers": numbers}, headers=owner
        )

    assert code(sign([4])) == (422, "part_out_of_range")
    for bad in ([], [0], list(range(1, 22))):
        assert sign(bad).status_code == 422
    assert client.delete(url, headers=owner).status_code == 204
    assert client.delete(url, headers=owner).status_code == 204
    assert code(sign([1])) == (409, "upload_not_active")
    assert client.get(url, headers=owner).json()["status"] == "aborted"


def test_expired_upload(client, owner, monkeypatch):
    from services import uploads

    upload_id = start(client, owner, new_match(client, owner)).json()["upload_id"]
    later = datetime.now(timezone.utc) + timedelta(hours=25)
    monkeypatch.setattr(uploads, "_now", lambda: later)
    # log in state is unaffected: only the upload clock moved
    r = client.post(
        f"{API}/uploads/{upload_id}/parts:sign",
        json={"part_numbers": [1]},
        headers=owner,
    )
    assert code(r) == (410, "upload_expired")


def test_other_users_cannot_touch_the_upload_or_video(client, owner):
    other = register_and_login(client, "second@example.com", role="athlete")
    match_id = new_match(client, owner)
    assert start(client, other, match_id).status_code == 404
    upload_id = start(client, owner, match_id).json()["upload_id"]
    url = f"{API}/uploads/{upload_id}"
    assert client.get(url, headers=other).status_code == 404
    assert client.delete(url, headers=other).status_code == 404
    r = client.post(f"{url}/parts:sign", json={"part_numbers": [1]}, headers=other)
    assert r.status_code == 404
    parts = send(client, owner, upload_id, VIDEO, [1, 2, 3])
    assert complete(client, other, upload_id, parts).status_code == 404
    video_id = complete(client, owner, upload_id, parts).json()["video_id"]
    r = client.get(f"{API}/videos/{video_id}/thumbnail", headers=other)
    assert r.status_code == 404


def test_thumbnail(client, owner, tmp_path):
    path = tmp_path / "v.mp4"
    subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error", "-f", "lavfi",
         "-i", "testsrc=size=1280x720:rate=30:duration=2", "-pix_fmt", "yuv420p",
         str(path)],
        check=True,
    )  # fmt: skip
    data = path.read_bytes()
    upload_id = start(client, owner, new_match(client, owner), size=len(data)).json()[
        "upload_id"
    ]
    parts = send(client, owner, upload_id, data, [1])
    video_id = complete(client, owner, upload_id, parts).json()["video_id"]
    url = f"{API}/videos/{video_id}/thumbnail"
    r = client.get(url, params={"timestamp_ms": 1000}, headers=owner)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "image/jpeg"
    assert r.content[:2] == b"\xff\xd8"
    again = client.get(url, params={"timestamp_ms": 1000}, headers=owner)
    assert again.content == r.content
    late = client.get(url, params={"timestamp_ms": 60_000}, headers=owner)
    assert code(late) == (404, "frame_not_found")


# ---------- clips ----------


@pytest.fixture()
def filmed(client, owner, tmp_path):
    """The address of a match with a real video of 6 seconds, with sound."""
    path = tmp_path / "v.mp4"
    subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error",
         "-f", "lavfi", "-i", "testsrc=size=1920x1080:rate=50:duration=6",
         "-f", "lavfi", "-i", "sine=duration=6", "-pix_fmt", "yuv420p", str(path)],
        check=True,
    )  # fmt: skip
    data = path.read_bytes()
    match_id = new_match(client, owner)
    upload_id = start(client, owner, match_id, size=len(data)).json()["upload_id"]
    parts = send(client, owner, upload_id, data, [1])
    assert complete(client, owner, upload_id, parts).status_code == 200
    return f"{API}/matches/{match_id}"


def clip(client, headers, match, start_ms, end_ms):
    body = {"start_ms": start_ms, "end_ms": end_ms}
    return client.post(f"{match}/clips", json=body, headers=headers)


def test_clip(client, owner, filmed, tmp_path, monkeypatch):
    r = clip(client, owner, filmed, 1500, 4000)
    assert r.status_code == 200, r.text
    saved = httpx.get(r.json()["url"])
    assert saved.headers["content-type"] == "video/mp4"
    path = tmp_path / "clip.mp4"
    path.write_bytes(saved.content)
    info = subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-i", str(path)], capture_output=True
    ).stderr.decode()
    assert "Duration: 00:00:02.5" in info and "1280x720" in info
    assert "h264" in info and "aac" in info and "30 fps" in info

    # The second time it is not made again.
    monkeypatch.setattr(clips, "_cut", lambda *_: pytest.fail("made twice"))
    again = clip(client, owner, filmed, 1500, 4000)
    assert httpx.get(again.json()["url"]).content == saved.content


def test_clip_problems(client, owner, filmed, monkeypatch):
    assert code(clip(client, owner, filmed, 60_000, 62_000)) == (404, "clip_not_found")
    for start_ms, end_ms in ((0, 999), (0, 20_001), (5000, 1000), (-1, 2000)):
        assert clip(client, owner, filmed, start_ms, end_ms).status_code == 422
    empty = f"{API}/matches/{new_match(client, owner)}"
    assert code(clip(client, owner, empty, 0, 2000)) == (404, "video_not_found")
    other = register_and_login(client, "second@example.com")
    assert code(clip(client, other, filmed, 0, 2000)) == (404, "match_not_found")

    monkeypatch.setattr(clips, "MAX_CLIPS", 1)
    assert clip(client, owner, filmed, 0, 1000).status_code == 200
    assert code(clip(client, owner, filmed, 0, 1100)) == (409, "too_many_clips")
    assert clip(client, owner, filmed, 0, 1000).status_code == 200  # already there
    monkeypatch.setattr(config, "CLIPS_PER_MINUTE", 0)
    assert code(clip(client, owner, filmed, 0, 1000)) == (429, "rate_limited")


def test_deleting_the_account_deletes_videos_and_clips(client, owner, filmed, s3):
    clip(client, owner, filmed, 0, 1000)
    prefix = filmed.removeprefix(f"{API}/") + "/"
    assert storage.count(prefix) == 2
    body = {"password": PASSWORD}
    r = client.post(f"{API}/users/me/delete", json=body, headers=owner)
    assert r.status_code == 204
    assert storage.count(prefix) == 0
