"""Uploads a real video through the API, the same way the web app will.

    uv run python -m scripts.upload_video "C:\\path\\to\\video.mp4"

Stop it with Ctrl + C, then run the command it printed: it continues where it was.
"""

import argparse
import getpass
import sys
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import httpx

TYPES = {".mp4": "video/mp4", ".mov": "video/quicktime"}


def check(r: httpx.Response) -> httpx.Response:
    if r.is_error:
        sys.exit(f"Error {r.status_code}: {r.text}")
    return r


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("file", type=Path)
    parser.add_argument("--match", help="match id, to resume or to use your own match")
    parser.add_argument("--email", default=None)
    parser.add_argument("--api", default="http://localhost:8000")
    args = parser.parse_args()

    if not args.file.is_file() or args.file.suffix.lower() not in TYPES:
        sys.exit("Give the path of an .mp4 or .mov file")
    email = args.email or input("Email: ")
    password = getpass.getpass("Password (not shown while you type): ")

    api = httpx.Client(base_url=f"{args.api}/api/v1", timeout=60)
    login = check(
        api.post("/auth/login", json={"email": email, "password": password})
    ).json()
    api.headers["Authorization"] = f"Bearer {login['access_token']}"

    match_id = args.match
    if not match_id:
        match = {
            "title": args.file.stem[:100],
            "ruleset_id": "iba_tcr_2026_04_15",
            "rounds_planned": 3,
            "participants": [
                {"player_id": "P1", "display_name": "Red"},
                {"player_id": "P2", "display_name": "Blue"},
            ],
        }
        match_id = check(api.post("/matches", json=match)).json()["id"]
    print("To resume after stopping, add:  --match", match_id)

    info = args.file.stat()
    # The same file and match always give the same key, so a second run finds
    # the first upload instead of starting a new one.
    key = uuid.uuid5(
        uuid.UUID(match_id), f"{args.file.name}|{info.st_size}|{info.st_mtime_ns}"
    )
    upload = check(
        api.post(
            f"/matches/{match_id}/uploads",
            headers={"Idempotency-Key": str(key)},
            json={
                "filename": args.file.name,
                "size_bytes": info.st_size,
                "content_type": TYPES[args.file.suffix.lower()],
            },
        )
    ).json()
    url, part_size, total = (
        f"/uploads/{upload['upload_id']}",
        upload["part_size"],
        upload["parts_total"],
    )
    state = check(api.get(url)).json()
    if state["status"] == "completed":
        sys.exit("This video is already uploaded")
    etags = {p["part_number"]: p["etag"] for p in state["uploaded"]}
    if etags:
        print(f"Resuming: {len(etags)} of {total} parts are already there")
    missing = [n for n in range(1, total + 1) if n not in etags]

    def send(number: int, link: str) -> tuple[int, str]:
        with args.file.open("rb") as f:
            f.seek((number - 1) * part_size)
            data = f.read(part_size)
        for wait in (1, 4, 16, None):
            try:
                r = httpx.put(link, content=data, timeout=300)
                r.raise_for_status()
                return number, r.headers["etag"]
            except httpx.HTTPError:
                if wait is None:
                    raise
                time.sleep(wait)

    with ThreadPoolExecutor(3) as pool:  # three parts at the same time
        for i in range(0, len(missing), 6):
            signed = check(
                api.post(f"{url}/parts:sign", json={"part_numbers": missing[i : i + 6]})
            ).json()["parts"]
            jobs = [pool.submit(send, p["part_number"], p["url"]) for p in signed]
            for job in as_completed(jobs):
                number, etag = job.result()
                etags[number] = etag
                print(f"  {len(etags)}/{total} parts", flush=True)

    done = check(
        api.post(
            f"{url}/complete",
            json={
                "parts": [
                    {"part_number": n, "etag": etags[n]} for n in sorted(etags)
                ]
            },
        )
    ).json()
    print("Uploaded. Video id:", done["video_id"])
    picture = api.get(f"/videos/{done['video_id']}/thumbnail")
    if picture.is_success:
        path = Path(tempfile.gettempdir()) / "bas-thumbnail.jpg"
        path.write_bytes(picture.content)
        print("First frame saved to:", path)
    else:
        print("No picture could be taken:", picture.text)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\nStopped. Run again with --match to continue.")
