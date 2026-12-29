"""Starts the whole backend with one command, in one terminal.

    uv run python -m scripts.start        (stop with Ctrl + C)

Docker services, database tables, video storage, the server and one worker.
Run it again after every code update. Docker Desktop must be open.
"""

import socket
import subprocess
import sys

from scripts.run_worker import run_until_stopped, start_worker

PORT = 8000


def step(title: str, command: list[str], help_text: str) -> None:
    print(f"\n== {title}", flush=True)
    try:
        code = subprocess.run(command).returncode
    except FileNotFoundError:
        code = 1
    if code:
        sys.exit(f"\nStopped at: {title}. {help_text}")


def port_is_used() -> bool:
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def main() -> None:
    python = [sys.executable, "-m"]
    step("Settings", [*python, "scripts.setup_env"], "See above.")
    step(
        "Docker services",
        ["docker", "compose", "up", "-d", "--wait"],
        "Open Docker Desktop and wait for 'Engine running', then try again.",
    )
    step("Database tables", [*python, "alembic", "upgrade", "head"], "See above.")
    step("Worker database user", [*python, "scripts.setup_worker_user"], "See above.")
    step("Video storage", [*python, "scripts.setup_storage"], "See above.")

    print("\n== Worker", flush=True)
    programs = start_worker()
    if port_is_used():
        print(f"\nA server is already running on port {PORT}, so I will use that one.")
    else:
        print("\n== Server", flush=True)
        server = ["uvicorn", "main:app", "--reload", "--port", str(PORT)]
        programs.append(subprocess.Popen([*python, *server]))
    print(f"\nOpen http://localhost:{PORT}/docs    Stop with Ctrl + C\n", flush=True)
    run_until_stopped(programs)


if __name__ == "__main__":
    main()
