"""Uses the whole system like a real user, and prints what works.

    uv run python -m scripts.check_all

Run it before a presentation, while scripts.start is running. It makes its own
account, match and test video, and never touches yours. It takes about a minute.
"""

import argparse
import secrets
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import httpx
import imageio_ffmpeg

from scripts.api_client import StayLoggedIn


class Failed(Exception):
    pass


def make_video(path: Path) -> None:
    command = [
        imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error",
        "-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=110",
        "-pix_fmt", "yuv420p", str(path),
    ]  # fmt: skip
    subprocess.run(command, check=True)


def expect(r: httpx.Response, status: int, code: str | None = None) -> httpx.Response:
    if r.status_code != status or (code and r.json().get("code") != code):
        where = f"{r.request.method} {r.request.url.path}"
        raise Failed(f"{where} answered {r.status_code}: {r.text[:300]}")
    return r


def wait(api: httpx.Client, job_id: str) -> dict:
    limit = time.monotonic() + 180
    while time.monotonic() < limit:
        job = expect(api.get(f"/jobs/{job_id}"), 200).json()
        if job["status"] in ("succeeded", "failed", "canceled"):
            if job["status"] != "succeeded":
                raise Failed(f"The job ended as {job['status']}: {job['error_code']}")
            return job
        time.sleep(1)
    raise Failed("The job did not finish in 3 minutes. Is the worker running?")


def new_user(url: str) -> httpx.Client:
    login = {
        "email": f"check-{uuid.uuid4().hex[:10]}@example.com",
        "password": secrets.token_urlsafe(16),
    }
    body = {**login, "role": "coach", "display_name": "Check"}
    r = httpx.post(f"{url}/auth/register", json=body, timeout=60)
    if r.status_code == 429:  # the check ran twice in one minute
        seconds = int(r.headers["Retry-After"])
        print(f"  Waiting {seconds} seconds for the registration limit", flush=True)
        time.sleep(seconds + 1)
        r = httpx.post(f"{url}/auth/register", json=body, timeout=60)
    expect(r, 201)
    tokens = expect(httpx.post(f"{url}/auth/login", json=login, timeout=60), 200)
    auth = StayLoggedIn(url, tokens.json())
    return httpx.Client(base_url=url, timeout=60, auth=auth)


def upload(api: httpx.Client, match: str, video: Path) -> str:
    data = video.read_bytes()
    started = expect(
        api.post(
            f"{match}/uploads",
            headers={"Idempotency-Key": str(uuid.uuid4())},
            json={
                "filename": video.name,
                "size_bytes": len(data),
                "content_type": "video/mp4",
            },
        ),
        201,
    ).json()
    url, size = f"/uploads/{started['upload_id']}", started["part_size"]
    parts = []
    for n in range(1, started["parts_total"] + 1):
        signed = expect(api.post(f"{url}/parts:sign", json={"part_numbers": [n]}), 200)
        sent = httpx.put(
            signed.json()["parts"][0]["url"],
            content=data[(n - 1) * size : n * size],
            timeout=120,
        )
        parts.append({"part_number": n, "etag": expect(sent, 200).headers["etag"]})
    done = expect(api.post(f"{url}/complete", json={"parts": parts}), 200)
    return done.json()["video_id"]


def run(server: str, video: Path) -> None:
    def ok(text: str) -> None:
        print("  OK ", text, flush=True)

    expect(httpx.get(f"{server}/ready", timeout=60), 200)
    ok("Database, queue and storage answer")

    url = f"{server}/api/v1"
    api, stranger = new_user(url), new_user(url)
    ok("Register and login")

    match_data = {
        "title": "System check",
        "ruleset_id": "iba_tcr_2026_04_15",
        "rounds_planned": 3,
        "participants": [
            {"player_id": "P1", "display_name": "Red"},
            {"player_id": "P2", "display_name": "Blue"},
        ],
    }
    match_id = expect(api.post("/matches", json=match_data), 201).json()["id"]
    match = f"/matches/{match_id}"
    expect(stranger.get(match), 404, "match_not_found")
    ok("Create a match, hidden from other users")

    video_id = upload(api, match, video)
    ok("Upload a video")
    picture = expect(api.get(f"/videos/{video_id}/thumbnail"), 200)
    if not picture.content.startswith(b"\xff\xd8"):
        raise Failed("The thumbnail is not a picture")
    ok("Take a picture from the video")

    rounds = [
        {"round_number": 1, "start_ms": 0, "end_ms": 50_000},
        {"round_number": 2, "start_ms": 60_000, "end_ms": 105_000},
    ]
    expect(api.put(f"{match}/rounds", json={"rounds": rounds}), 200)
    job = expect(
        api.post(
            f"{match}/analysis-jobs",
            headers={"Idempotency-Key": str(uuid.uuid4())},
            json={"video_id": video_id},
        ),
        202,
    ).json()
    wait(api, job["id"])
    ok("Analyze the match")

    for page in ("summary", "events", "analytics", "scoring"):
        expect(api.get(f"{match}/results/{page}"), 200)
    for lang in ("ar", "en"):
        query = {"player_id": "P1", "lang": lang}
        expect(api.get(f"{match}/results/coaching-report", params=query), 200)
    link = expect(api.get(f"{match}/results/media"), 200).json()["original"]
    expect(httpx.get(link, headers={"Range": "bytes=0-99"}, timeout=60), 206)
    ok("Read the results, both coach reports and the video link")

    athlete = expect(api.post("/athletes", json={"display_name": "Red"}), 201).json()
    link = {"athlete_id": athlete["id"]}
    expect(api.put(f"{match}/participants/P1/athlete", json=link), 200)
    history = f"/athletes/{athlete['id']}/history"
    points = expect(api.get(history, params={"metric_key": "M01"}), 200).json()
    if [p["match_id"] for p in points["points"]] != [match_id]:
        raise Failed("The match is missing from the history of the boxer")
    ok("Follow a boxer over his matches")

    first = f"{match}/rounds/1"
    score = {"score_p1": 10, "score_p2": 9}
    expect(api.put(f"{first}/judge-assessment", json=score), 200)
    official = {**score, "judge_label": "J1"}
    expect(api.put(f"{first}/official-score", json=official), 200)
    ok("Save a judge score and an official score")

    event = {
        "event_type": "deduction",
        "player_id": "P1",
        "time_ms": 30_000,
        "points_deducted": 1,
    }
    added = expect(api.post(f"{first}/officiating-events", json=event), 201).json()
    wait(api, added["rerun_job_id"])
    scoring = expect(api.get(f"{match}/results/scoring"), 200).json()
    if len(scoring["judge_assessments"]) != 1 or len(scoring["official_scores"]) != 1:
        raise Failed("The scores of people changed after the recalculation")
    ok("Referee decision: recalculated, and the scores of people did not change")

    expect(api.delete(match), 204)
    expect(api.get(match), 404)
    ok("Delete the match")

    auth = api.auth
    assert isinstance(auth, StayLoggedIn)
    old = {"refresh_token": auth.tokens["refresh_token"]}
    expect(httpx.post(f"{url}/auth/refresh", json=old, timeout=60), 200)
    again = httpx.post(f"{url}/auth/refresh", json=old, timeout=60)
    expect(again, 401, "token_reuse_detected")
    ok("Refresh the login, and refuse a copied token")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--server", default="http://localhost:8000")
    server = parser.parse_args().server
    print("Checking the whole system. This takes about a minute.", flush=True)
    try:
        with tempfile.TemporaryDirectory() as folder:
            video = Path(folder) / "check.mp4"
            make_video(video)
            run(server, video)
    except httpx.ConnectError:
        sys.exit("The server is not running. Run first: scripts.start")
    except (Failed, httpx.HTTPError) as exc:
        sys.exit(f"  FAILED  {exc or type(exc).__name__}")
    print("\nEverything works. (The analysis results are still fake.)")


if __name__ == "__main__":
    main()
