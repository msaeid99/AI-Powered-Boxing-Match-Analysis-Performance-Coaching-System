"""Pictures taken from a video, so the user can point at the two boxers."""

import subprocess
from uuid import UUID

import imageio_ffmpeg
from sqlalchemy.orm import Session

import storage
from errors import AppError
from repositories import uploads as repo

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()


def _take_frame(link: str, timestamp_ms: int) -> bytes:
    command = [
        FFMPEG, "-nostdin", "-loglevel", "error",
        # Uploaded files are not trusted: read them only as MP4/MOV, and never
        # let them make FFmpeg open other files or protocols.
        "-protocol_whitelist", "http,https,tcp,tls",
        "-f", "mov",
        "-ss", f"{timestamp_ms / 1000:.3f}",  # before -i: jumps, does not decode all
        "-i", link,
        "-map", "0:v:0", "-frames:v", "1", "-vf", "scale=640:-2",
        "-f", "image2pipe", "-c:v", "mjpeg", "-q:v", "4", "pipe:1",
    ]  # fmt: skip
    try:
        return subprocess.run(command, capture_output=True, timeout=30).stdout
    except subprocess.TimeoutExpired:
        return b""


def thumbnail(db: Session, video_id: UUID, owner_id: UUID, timestamp_ms: int) -> bytes:
    video = repo.find_video(db, video_id, owner_id)
    if video is None:
        raise AppError(404, "video_not_found", "Video not found")
    path = f"matches/{video.match_id}/thumbnails/{video.id}/{timestamp_ms}.jpg"
    link_source = video.storage_key
    db.rollback()  # give the database connection back while FFmpeg works

    saved = storage.read(path)
    if saved:
        return saved
    picture = _take_frame(storage.internal_link(link_source), timestamp_ms)
    if not picture:
        raise AppError(404, "frame_not_found", "No picture at this time in the video")
    storage.write(path, picture, "image/jpeg")
    return picture
