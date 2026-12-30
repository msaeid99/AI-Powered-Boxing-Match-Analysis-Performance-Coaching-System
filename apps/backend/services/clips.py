"""Short videos of single moments, cut from the match video when somebody asks.

A clip is made once and then kept, so opening it again is fast.
"""

import subprocess
import tempfile
import threading
from datetime import timedelta
from pathlib import Path
from uuid import UUID

from sqlalchemy.orm import Session

import config
import storage
from errors import AppError
from repositories import uploads as repo
from services import jobs, matches, ratelimit
from services.videos import FFMPEG

LINK_SECONDS = 60 * 60
MAX_CLIPS = 100  # for one match
# Cutting needs a lot of computing power. The others wait for their turn.
_turns = threading.BoundedSemaphore(2)


def _cut(link: str, start_ms: int, end_ms: int) -> bytes:
    with tempfile.TemporaryDirectory() as folder:
        target = Path(folder) / "clip.mp4"
        command = [
            FFMPEG, "-nostdin", "-loglevel", "error",
            # The same rules as for thumbnails: an uploaded file is not trusted.
            "-protocol_whitelist", "http,https,tcp,tls",
            "-f", "mov",
            "-ss", f"{start_ms / 1000:.3f}",
            "-t", f"{(end_ms - start_ms) / 1000:.3f}",
            "-i", link,
            "-map", "0:v:0", "-map", "0:a:0?", "-sn", "-dn", "-map_metadata", "-1",
            # Small enough for WhatsApp, and playable on every phone.
            "-vf", "scale='min(1280,iw)':-2", "-fpsmax", "30",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "24",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-ac", "2",
            "-movflags", "+faststart", "-f", "mp4", str(target),
        ]  # fmt: skip
        try:
            done = subprocess.run(command, capture_output=True, timeout=120)
        except subprocess.TimeoutExpired:
            return b""
        # After the end of the video FFmpeg makes a file without any picture.
        if done.returncode or target.stat().st_size < 1500:
            return b""
        return target.read_bytes()


def make(
    db: Session, match_id: UUID, owner_id: UUID, start_ms: int, end_ms: int
) -> dict:
    matches.get_match(db, match_id, owner_id)
    video = repo.find_original(db, match_id)
    if video is None:
        raise AppError(404, "video_not_found", "This match has no video")
    ratelimit.check(f"clips:{owner_id}", config.CLIPS_PER_MINUTE)
    folder = f"matches/{match_id}/clips/{video.id}/"
    path = f"{folder}{start_ms}-{end_ms}.mp4"
    source = video.storage_key
    db.rollback()  # give the database connection back while FFmpeg works

    if storage.size_of(path) is None:
        if storage.count(folder) >= MAX_CLIPS:
            raise AppError(409, "too_many_clips", "This match has too many clips")
        if not _turns.acquire(timeout=30):
            raise AppError(
                503, "busy", "Try again in a minute", headers={"Retry-After": "60"}
            )
        try:
            data = _cut(storage.internal_link(source, 300), start_ms, end_ms)
        finally:
            _turns.release()
        if not data:
            raise AppError(404, "clip_not_found", "No video at this time")
        storage.write(path, data, "video/mp4")
    minutes, seconds = divmod(start_ms // 1000, 60)
    name = f"clip-{minutes}-{seconds:02}.mp4"
    return {
        "start_ms": start_ms,
        "end_ms": end_ms,
        "url": storage.public_link(path, LINK_SECONDS, save_as=name),
        "expires_at": jobs.now() + timedelta(seconds=LINK_SECONDS),
    }
