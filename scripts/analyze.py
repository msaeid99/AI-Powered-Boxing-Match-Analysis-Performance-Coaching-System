"""Starts the analysis of your newest uploaded match and shows its progress.

    uv run python -m scripts.analyze
    uv run python -m scripts.analyze --rounds 0:00-3:00,4:00-7:00

Scores need rounds. If the match is already analyzed, --rounds only calculates the
results again, which is faster than a new analysis.

The server and the worker must be running. Ctrl + C stops watching, not the job.
"""

import argparse
import getpass
import sys
import time
import uuid

import httpx

ACTIVE = ("queued", "running", "retry_scheduled")


def check(r: httpx.Response) -> dict:
    if r.is_error:
        sys.exit(f"Error {r.status_code}: {r.text}")
    return r.json()


def read_rounds(text: str) -> list[dict]:
    def ms(clock: str) -> int:
        minutes, seconds = clock.split(":")
        return (int(minutes) * 60 + int(seconds)) * 1000

    try:
        times = [part.split("-") for part in text.split(",")]
        return [
            {"round_number": n, "start_ms": ms(start), "end_ms": ms(end)}
            for n, (start, end) in enumerate(times, 1)
        ]
    except ValueError:
        sys.exit("Write rounds like this: 0:00-3:00,4:00-7:00")


def show_results(api: httpx.Client, match_id: str) -> None:
    result = check(api.get(f"/matches/{match_id}/results/summary"))
    if result["is_placeholder"]:
        print("\nFAKE results, only for building the apps:")
    for player in result["players"]:
        t = player["totals"]
        landed = "-" if t["landed_ratio"] is None else f"{t['landed_ratio']:.0%}"
        print(
            f"  {player['player_id']} {player['display_name']}: "
            f"{t['punches']:g} punches, {landed} potentially landed, "
            f"{t['combinations']:g} combinations"
        )
    for r in result["scoring_overview"]:
        print(f"  Round {r['round_number']}: {r['candidate_winner']} (AI suggestion)")
    if not result["rounds"]:
        print("  No rounds are set, so there is no score. Use --rounds")


def newest_with_video(api: httpx.Client) -> dict:
    for match in check(api.get("/matches", params={"limit": 100}))["items"]:
        if match["status"] != "created":
            return check(api.get(f"/matches/{match['id']}"))
    sys.exit("No match with a video. Run first: scripts.upload_video")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--match", help="match id (default: the newest with a video)")
    parser.add_argument("--email")
    parser.add_argument("--rounds", help="for example 0:00-3:00,4:00-7:00")
    parser.add_argument("--api", default="http://localhost:8000")
    args = parser.parse_args()
    rounds = read_rounds(args.rounds) if args.rounds else None

    email = args.email or input("Email: ")
    password = getpass.getpass("Password (not shown while you type): ")
    api = httpx.Client(base_url=f"{args.api}/api/v1", timeout=30)
    login = check(api.post("/auth/login", json={"email": email, "password": password}))
    api.headers["Authorization"] = f"Bearer {login['access_token']}"

    if args.match:
        match = check(api.get(f"/matches/{args.match}"))
    else:
        match = newest_with_video(api)
    if not match["videos"]:
        sys.exit("This match has no video")
    print("Match:", match["title"], f"({match['id']})")

    rerun = None
    if rounds:
        saved = check(api.put(f"/matches/{match['id']}/rounds", json={"rounds": rounds}))
        rerun = saved["rerun_job_id"]

    job = check(api.get(f"/jobs/{rerun}")) if rerun else match["latest_job"]
    if rerun:
        print("Calculating the results with these rounds.")
    elif job and job["status"] in ACTIVE:
        print("An analysis is already active. Watching it.")
    else:
        job = check(
            api.post(
                f"/matches/{match['id']}/analysis-jobs",
                headers={"Idempotency-Key": str(uuid.uuid4())},
                json={"video_id": match["videos"][0]["id"]},
            )
        )

    shown, waiting_since = None, time.monotonic()
    while True:
        now = (job["status"], job["stage"], job["progress"])
        if now != shown:
            print(f"  {job['status']:<16}{job['stage'] or '':<5}{job['progress']}%")
            shown, waiting_since = now, time.monotonic()
        elif job["status"] == "queued" and time.monotonic() - waiting_since > 15:
            print("  Still waiting. Is the worker running? (scripts.run_worker)")
            waiting_since = time.monotonic()
        if job["status"] not in ACTIVE:
            break
        time.sleep(1)
        job = check(api.get(f"/jobs/{job['id']}"))

    if job["status"] != "succeeded":
        sys.exit(f"Finished as {job['status']}: {job['error_code']}")
    print("Finished: succeeded")
    show_results(api, match["id"])


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\nStopped watching. The job continues.")
    except httpx.ConnectError:
        sys.exit("The server is not running. Start it first.")
