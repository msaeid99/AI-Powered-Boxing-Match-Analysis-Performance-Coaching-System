"""All settings are read here, once, from the environment (and the .env file)."""

import os

from dotenv import load_dotenv

load_dotenv()


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(
            f"Missing setting {name}. Run: uv run python -m scripts.setup_env"
        )
    return value


DATABASE_URL = _required("DATABASE_URL")

JWT_SECRET = _required("JWT_SECRET")
if JWT_SECRET == "CHANGE_ME" or len(JWT_SECRET) < 32:
    raise RuntimeError(
        "JWT_SECRET is too weak. Use at least 32 random characters: "
        'uv run python -c "import secrets; print(secrets.token_urlsafe(48))"'
    )

JWT_ALGORITHM = "HS256"
ACCESS_TOKEN_MINUTES = int(os.environ.get("ACCESS_TOKEN_MINUTES", "15"))

# Web addresses allowed to call the API from a browser (comma separated).
CORS_ORIGINS = [
    origin.strip()
    for origin in os.environ.get("CORS_ORIGINS", "http://localhost:5173").split(",")
    if origin.strip()
]

# Judges will be able to write official scores, so by default nobody can make
# themselves a judge through the public sign-up form.
ALLOW_JUDGE_SIGNUP = os.environ.get("ALLOW_JUDGE_SIGNUP", "false").lower() == "true"

VALKEY_URL = _required("VALKEY_URL")

S3_ENDPOINT_URL = _required("S3_ENDPOINT_URL")
S3_ACCESS_KEY = _required("S3_ACCESS_KEY")
S3_SECRET_KEY = _required("S3_SECRET_KEY")
S3_BUCKET = "boxing-media"
