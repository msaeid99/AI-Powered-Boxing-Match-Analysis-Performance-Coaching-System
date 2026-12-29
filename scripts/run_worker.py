"""Starts the worker and its clock (which rescues stuck jobs every minute).

    uv run python -m scripts.run_worker        (stop with Ctrl + C)
"""

import subprocess
import sys
import tempfile
from pathlib import Path

CELERY = [sys.executable, "-m", "celery", "-A", "worker.celery_app"]


def main() -> None:
    schedule = Path(tempfile.gettempdir()) / "bas-celerybeat-schedule"
    programs = [
        # "solo" does one job at a time, and is the pool that works on Windows.
        subprocess.Popen(
            [*CELERY, "worker", "-Q", "cpu,gpu", "--pool=solo", "--loglevel=INFO"]
        ),
        subprocess.Popen(
            [*CELERY, "beat", "--loglevel=WARNING", "--schedule", str(schedule)]
        ),
    ]
    try:
        while all(p.poll() is None for p in programs):
            try:
                programs[0].wait(timeout=1)
            except subprocess.TimeoutExpired:
                pass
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
    main()
