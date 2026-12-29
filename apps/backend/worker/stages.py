"""The 16 stages of the analysis.

Only S0 looks at the real video, and only to check that it can be read. S1 to S14
are FAKE: they wait a moment and save a file marked "stub": true. S9 to S13 also
make fake results in the real format (see stub_results.py). S15 is real: it checks
the results and saves them.
Each AI team replaces its own stage here by writing a function with the same shape:

    def my_stage(ctx) -> dict      # ctx.report(0.5) says "half done"
"""

import re
import subprocess
import time

import imageio_ffmpeg

import config
import storage
from worker import persist, stub_results
from worker.errors import StageError

GROUPS = {
    "ingest": ["S0"],
    "analyze": ["S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8", "S9", "S14"],
    "post": ["S10", "S11", "S12", "S13", "S15"],
}
# How much of the whole work each stage is, in percent (from the Master Roadmap).
WEIGHTS = {
    "S0": 5, "S1": 20, "S2": 3, "S3": 4, "S4": 25, "S5": 5,
    "S6": 2.5, "S7": 2.5, "S8": 2.5, "S9": 2.5,
    "S10": 1.25, "S11": 1.25, "S12": 1.25, "S13": 1.25, "S14": 18, "S15": 5,
}  # fmt: skip


def first_unfinished_group(finished: set[str]) -> str:
    for group, stages in GROUPS.items():
        if not finished.issuperset(stages):
            return group
    return "post"


def percent(finished: set[str], current: str | None = None, part: float = 0) -> int:
    total = sum(WEIGHTS[s] for s in finished)
    if current and current not in finished:
        total += WEIGHTS[current] * part
    return min(99, int(total))  # 100 only when the job has really succeeded


def check_video(ctx) -> dict:
    """S0, for now: can the video be read, and how long is it?"""
    command = [
        imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-hide_banner",
        "-protocol_whitelist", "http,https,tcp,tls", "-f", "mov",
        "-i", storage.internal_link(ctx.video_key),
        "-map", "0:v:0", "-frames:v", "1", "-f", "null", "-",
    ]  # fmt: skip
    try:
        result = subprocess.run(command, capture_output=True, timeout=120)
    except subprocess.TimeoutExpired:
        raise StageError(
            "TIMEOUT", "Reading the video took too long", temporary=True
        ) from None
    text = result.stderr.decode(errors="replace")
    length = re.search(r"Duration: (\d+):(\d\d):(\d\d)\.(\d\d)", text)
    picture = re.search(r"Video: (\w+).*?, (\d{2,5})x(\d{2,5})", text)
    speed = re.search(r"([\d.]+) fps", text)
    if result.returncode or not (length and picture):
        if storage.size_of(ctx.video_key) is None:
            raise StageError("VIDEO_MISSING", "The video is no longer in storage")
        raise StageError("VIDEO_UNREADABLE", "This video cannot be read")
    h, m, s, hundredths = map(int, length.groups())
    return {
        "duration_ms": ((h * 60 + m) * 60 + s) * 1000 + hundredths * 10,
        "codec": picture[1],
        "width": int(picture[2]),
        "height": int(picture[3]),
        "original_fps": float(speed[1]) if speed else None,
    }


def fake(ctx) -> dict:
    for step in range(1, 5):
        time.sleep(config.STUB_STAGE_SECONDS / 4)
        ctx.report(step / 4)
    return {"stub": True}


def fake_with(make):
    """A fake stage that also produces fake results in the real format."""
    return lambda ctx: fake(ctx) | make(ctx)


STAGES = {name: fake for name in WEIGHTS} | {
    "S0": check_video,
    "S9": fake_with(stub_results.punches_and_defenses),
    "S10": fake_with(stub_results.events_and_combinations),
    "S11": fake_with(stub_results.statistics),
    "S12": fake_with(stub_results.scoring),
    "S13": fake_with(stub_results.coach),
    "S15": persist.save_results,
}
