import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt
from pwdlib import PasswordHash

from config import ACCESS_TOKEN_MINUTES, JWT_ALGORITHM, JWT_SECRET

_hasher = PasswordHash.recommended()

# Used when an email does not exist, so a login for an unknown email takes
# about as long as a login for a known one (stops "which emails exist" probing).
DUMMY_HASH = _hasher.hash("not-a-real-password")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    return _hasher.verify(password, password_hash)


def create_access_token(user_id: str, role: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "role": role,
        "typ": "access",
        "jti": str(uuid4()),
        "iat": now,
        "exp": now + timedelta(minutes=ACCESS_TOKEN_MINUTES),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> dict:
    # A token without "exp" or "sub" is rejected instead of being accepted forever.
    payload = jwt.decode(
        token,
        JWT_SECRET,
        algorithms=[JWT_ALGORITHM],
        leeway=30,  # seconds, for clocks that differ a little
        options={"require": ["exp", "iat", "sub"]},
    )
    if payload.get("typ") != "access":
        raise jwt.InvalidTokenError("not an access token")
    return payload


def new_token() -> str:
    """For staying logged in, password links and share links."""
    return secrets.token_urlsafe(32)  # 256 random bits


def hash_token(token: str) -> str:
    """The database keeps only this. A fast hash is fine here: unlike a password,
    the token is too random to guess."""
    return hashlib.sha256(token.encode()).hexdigest()
