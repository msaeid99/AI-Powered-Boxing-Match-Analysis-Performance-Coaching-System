"""Adds missing settings to .env, with random passwords. Never changes or prints
the values that are already there, so it is safe to run again.

    uv run python -m scripts.setup_env
"""

import secrets
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy.engine import make_url

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


def missing_settings(current: dict[str, str | None]) -> dict[str, str]:
    wanted: dict[str, str] = {}
    url = current.get("DATABASE_URL")
    if url:
        # Docker must use the same database password as the API.
        password = current.get("POSTGRES_PASSWORD") or make_url(url).password
        if not password:
            raise SystemExit("DATABASE_URL in .env has no password in it")
    else:
        password = current.get("POSTGRES_PASSWORD") or secrets.token_hex(24)
        wanted["DATABASE_URL"] = (
            f"postgresql+psycopg://postgres:{password}@localhost:5432/bas"
        )
    wanted["POSTGRES_PASSWORD"] = password
    # The worker's own database user (see scripts/setup_worker_user.py).
    main_url = make_url(url or wanted["DATABASE_URL"])
    worker_url = main_url.set(username="bas_worker", password=secrets.token_hex(24))
    wanted["WORKER_DATABASE_URL"] = worker_url.render_as_string(hide_password=False)
    wanted["JWT_SECRET"] = secrets.token_hex(32)
    wanted["VALKEY_URL"] = "redis://localhost:6379/0"
    wanted["S3_ENDPOINT_URL"] = "http://localhost:8333"
    wanted["S3_ACCESS_KEY"] = "bas-api"
    wanted["S3_SECRET_KEY"] = secrets.token_hex(32)
    wanted["S3_ADMIN_SECRET_KEY"] = secrets.token_hex(32)
    return {name: value for name, value in wanted.items() if not current.get(name)}


def main() -> None:
    text = ENV_FILE.read_text(encoding="utf-8") if ENV_FILE.exists() else ""
    added = missing_settings(dotenv_values(ENV_FILE) if text else {})
    if not added:
        print(".env already has every setting. Nothing changed.")
        return
    if text and not text.endswith("\n"):
        text += "\n"
    text += "".join(f"{name}='{value}'\n" for name, value in added.items())
    ENV_FILE.write_text(text, encoding="utf-8")
    print("Added to .env:", ", ".join(added))


if __name__ == "__main__":
    main()
