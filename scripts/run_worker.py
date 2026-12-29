"""Starts the worker and its clock (which rescues stuck jobs every minute).

    uv run python -m scripts.run_worker        (stop with Ctrl + C)

Older workers of this project are stopped first. A worker keeps the code it
started with, so an old one next to a new one would break the jobs they share.
"""

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from dotenv import load_dotenv

MODULE = "worker.celery_app"
CELERY = [sys.executable, "-m", "celery", "-A", MODULE]

STOP_ON_WINDOWS = (
    "Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'python*' "
    f"-and $_.CommandLine -like '*{MODULE}*' }} | ForEach-Object {{ $_.ProcessId; "
    "Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
)


def stop_old_workers() -> None:
    if os.name == "nt":
        command = ["powershell", "-NoProfile", "-Command", STOP_ON_WINDOWS]
    else:
        command = ["pkill", "-e", "-f", f"python.* -A {MODULE}"]
    done = subprocess.run(command, capture_output=True, text=True)
    if done.stdout.strip():
        print("Stopped an older worker.", flush=True)
        time.sleep(3)  # let its window notice and close the rest
    elif os.name == "nt" and done.returncode:
        print("Could not look for older workers:", done.stderr.strip()[:300])


def worker_settings() -> dict[str, str]:
    """The worker logs in to the database as its own, limited user."""
    load_dotenv()
    url = os.environ.get("WORKER_DATABASE_URL")
    if not url:
        sys.exit("Run first: uv run python -m scripts.start")
    return {**os.environ, "DATABASE_URL": url}


def start_worker() -> list[subprocess.Popen]:
    settings = worker_settings()
    stop_old_workers()
    schedule = Path(tempfile.gettempdir()) / "bas-celerybeat-schedule"
    return [
        # "solo" does one job at a time, and is the pool that works on Windows.
        subprocess.Popen(
            [*CELERY, "worker", "-Q", "cpu,gpu", "--pool=solo", "--loglevel=INFO"],
            env=settings,
        ),
        subprocess.Popen(
            [*CELERY, "beat", "--loglevel=WARNING", "--schedule", str(schedule)],
            env=settings,
        ),
    ]


def run_until_stopped(programs: list[subprocess.Popen]) -> None:
    """Waits for Ctrl + C, or until one of the programs ends. Then stops all."""
    try:
        while all(p.poll() is None for p in programs):
            time.sleep(1)
    except KeyboardInterrupt:
        print("Stopping...")
    finally:
        for p in programs:
            if p.poll() is None:
                p.terminate()
        for p in programs:
            try:
                p.wait(timeout=15)
            except subprocess.TimeoutExpired:
                p.kill()


if __name__ == "__main__":
    run_until_stopped(start_worker())
