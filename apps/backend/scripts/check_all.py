"""Uses the whole system like a real user, and prints what works.

    uv run python -m scripts.check_all

Run it before a presentation, while scripts.start is running. It makes its own
account, match and test video, and never touches yours. It takes about a minute.
"""

import argparse
import re
import secrets
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import httpx
import imageio_ffmpeg

import config
import mailer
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


def new_user(url: str) -> tuple[httpx.Client, str]:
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
    return httpx.Client(base_url=url, timeout=60, auth=auth), login["password"]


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


def forgot_password(url: str, api: httpx.Client) -> None:
    email = api.get("/users/me").json()["email"]
    expect(httpx.post(f"{url}/auth/password-reset", json={"email": email}), 202)
    limit = time.monotonic() + 10
    while time.monotonic() < limit:
        for file in mailer.FAKE_INBOX.glob("*.txt"):
            text = file.read_text(encoding="utf-8")
            if email in text and (found := re.search(r"#token=(\S+)", text)):
                file.unlink()
                new = secrets.token_urlsafe(16)
                body = {"token": found[1], "new_password": new}
                confirm = f"{url}/auth/password-reset/confirm"
                expect(httpx.post(confirm, json=body, timeout=60), 204)
                again = httpx.post(confirm, json=body, timeout=60)
                expect(again, 400, "invalid_reset_token")
                login = {"email": email, "password": new}
                expect(httpx.post(f"{url}/auth/login", json=login, timeout=60), 200)
                expect(api.post("/users/me/delete", json={"password": new}), 204)
                return
        time.sleep(0.5)
    raise Failed("The email did not arrive in fake-inbox")


def run(server: str, video: Path) -> None:
    def ok(text: str) -> None:
        print("  OK ", text, flush=True)

    expect(httpx.get(f"{server}/ready", timeout=60), 200)
    ok("Database, queue and storage answer")

    url = f"{server}/api/v1"
    (api, password), (stranger, _) = new_user(url), new_user(url)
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
    span = {"start_ms": 1000, "end_ms": 4000}
    clip = expect(api.post(f"{match}/clips", json=span, timeout=180), 200).json()
    saved = expect(httpx.get(clip["url"], timeout=60), 200)
    if saved.content[4:8] != b"ftyp":
        raise Failed("The clip is not a video")
    ok("Cut a short clip")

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
    link_to_video = expect(api.get(f"{match}/results/media"), 200).json()["original"]
    expect(httpx.get(link_to_video, headers={"Range": "bytes=0-99"}, timeout=60), 206)
    ok("Read the results, both coach reports and the video link")

    event = api.get(f"{match}/results/events").json()["items"][0]
    correction = f"{match}/results/events/{event['event_id']}/correction"
    expect(api.put(correction, json={"verdict": "not_real"}), 200)
    page = expect(api.get(f"{match}/results/events"), 200).json()
    if page["items"][0] != event or len(page["corrections"]) != 1:
        raise Failed("A correction must be next to the AI result, not inside it")
    ok("Correct the AI, without changing its result")

    corners = {
        "far": {"x_norm": 0.55, "y_norm": 0.54},
        "right": {"x_norm": 0.98, "y_norm": 0.7},
        "near": {"x_norm": 0.49, "y_norm": 1.5},
        "left": {"x_norm": 0.2, "y_norm": 0.67},
    }
    expect(api.put(f"{match}/ring-corners", json=corners), 200)
    expect(api.get(f"{match}/results/ring-map"), 404, "ring_map_not_ready")
    ok("Mark the corners of the ring")

    options = {"include_video": True, "coach_report_for": "P1"}
    link = expect(api.post(f"{match}/share-links", json=options), 201).json()
    visitor = {"X-Share-Token": link["url"].split("#token=")[1]}
    shared = expect(httpx.get(f"{url}/shared", headers=visitor, timeout=60), 200).json()
    expect(httpx.get(shared["video"], headers={"Range": "bytes=0-9"}, timeout=60), 206)
    expect(api.delete(f"{match}/share-links/{link['id']}"), 204)
    gone = httpx.get(f"{url}/shared", headers=visitor, timeout=60)
    expect(gone, 404, "share_link_not_valid")
    ok("Share the match with somebody without an account, and stop sharing")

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

    if config.SMTP_HOST or not server.startswith("http://localhost"):
        print("  --  Forgot password: skipped, it would send a real email")
    else:
        forgot_password(url, stranger)
        ok("Forgot password, with the email from fake-inbox")

    expect(api.post("/users/me/delete", json={"password": "wrong"}), 403)
    expect(api.post("/users/me/delete", json={"password": password}), 204)
    expect(httpx.get(link_to_video, timeout=60), 404)
    ok("Delete the account, and its video is gone")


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
