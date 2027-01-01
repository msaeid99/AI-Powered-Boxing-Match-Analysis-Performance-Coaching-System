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
REFRESH_TOKEN_DAYS = 14

# How many requests are allowed in one minute.
LOGINS_PER_MINUTE = 5  # for one email from one address
LOGINS_PER_ADDRESS = 60  # for all emails from one address
REGISTRATIONS_PER_MINUTE = 3  # from one address
REQUESTS_PER_MINUTE = 300  # for one logged-in user
RESET_REQUESTS_PER_MINUTE = 5  # "forgot password", from one address
RESET_REQUESTS_PER_EMAIL = 2  # for one email, from any address
RESET_CONFIRMS_PER_MINUTE = 10  # from one address
SHARED_VIEWS_PER_MINUTE = 60  # opening share links, from one address

CLIPS_PER_MINUTE = 20  # for one user

CONTACT_PER_MINUTE = 3  # messages to us, from one address

PICTURES_PER_MINUTE = 10  # new profile pictures of one user
MAX_PICTURE_SIZE = 10 * 1024 * 1024

RESET_MINUTES = 30  # how long a "forgot password" link works
RESET_EMAILS_PER_HOUR = 5  # for one account, so nobody can flood a mailbox

# Web addresses allowed to call the API from a browser (comma separated).
CORS_ORIGINS = [
    origin.strip()
    for origin in os.environ.get("CORS_ORIGINS", "http://localhost:5173").split(",")
    if origin.strip()
] or ["http://localhost:5173"]

# Judges will be able to write official scores, so by default nobody can make
# themselves a judge through the public sign-up form.
ALLOW_JUDGE_SIGNUP = os.environ.get("ALLOW_JUDGE_SIGNUP", "false").lower() == "true"

# Where the web app is. Used for the links in emails and for share links.
WEB_APP_URL = (os.environ.get("WEB_APP_URL") or CORS_ORIGINS[0]).rstrip("/")

# Sending emails. Without SMTP_HOST every email becomes a file in "fake-inbox".
SMTP_HOST = os.environ.get("SMTP_HOST", "").strip()
SMTP_PORT = int(os.environ.get("SMTP_PORT") or "587")
SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
MAIL_FROM = os.environ.get("MAIL_FROM") or "Boxing Analysis <no-reply@localhost>"

# Where questions and complaints go. They are always saved in the database too.
SUPPORT_EMAIL = os.environ.get("SUPPORT_EMAIL", "").strip()

# "test": the whole payment can be tried, but no money moves. "off": closed.
# A real payment company (such as Paymob) becomes a third choice later.
PAYMENTS = os.environ.get("PAYMENTS", "test").strip().lower()
if PAYMENTS not in ("test", "off"):
    raise RuntimeError("PAYMENTS must be test or off")

VALKEY_URL = _required("VALKEY_URL")

S3_ENDPOINT_URL = _required("S3_ENDPOINT_URL")
S3_ACCESS_KEY = _required("S3_ACCESS_KEY")
S3_SECRET_KEY = _required("S3_SECRET_KEY")
S3_BUCKET = "boxing-media"
# The address browsers and phones use for storage. The same as above on your own
# computer, but different once the server is online.
S3_PUBLIC_ENDPOINT_URL = os.environ.get("S3_PUBLIC_ENDPOINT_URL") or S3_ENDPOINT_URL

# Only the stub exists until the AI teams deliver their stages.
PIPELINE_RELEASE = "stub-0.1.0"
# How long each fake stage pretends to work.
STUB_STAGE_SECONDS = float(os.environ.get("STUB_STAGE_SECONDS", "1"))

UPLOAD_MAX_BYTES = 4 * 1024**3  # 4 GiB
UPLOAD_PART_SIZE = 16 * 1024**2  # 16 MiB
UPLOAD_LIFETIME_HOURS = 24  # an unfinished upload can be resumed for this long
SIGNED_URL_SECONDS = 15 * 60
