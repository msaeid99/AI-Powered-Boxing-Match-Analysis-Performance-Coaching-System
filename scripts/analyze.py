"""Starts the analysis of your newest uploaded match and shows its progress.

    uv run python -m scripts.analyze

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


def newest_with_video(api: httpx.Client) -> dict:
    for match in check(api.get("/matches", params={"limit": 100}))["items"]:
        if match["status"] != "created":
            return check(api.get(f"/matches/{match['id']}"))
    sys.exit("No match with a video. Run first: scripts.upload_video")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--match", help="match id (default: the newest with a video)")
    parser.add_argument("--email")
    parser.add_argument("--api", default="http://localhost:8000")
    args = parser.parse_args()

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

    job = match["latest_job"]
    if job and job["status"] in ACTIVE:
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
    if job["pipeline_release"].startswith("stub"):
        print("Note: these results are placeholders, not real AI results.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\nStopped watching. The job continues.")
    except httpx.ConnectError:
        sys.exit("The server is not running. Start it first.")
