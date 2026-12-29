"""Cancels uploads that nobody finished within 24 hours, to free their space.

    uv run python -m scripts.cleanup_uploads
"""

from db import SessionLocal
from services.uploads import cancel_expired

if __name__ == "__main__":
    with SessionLocal() as db:
        print("Cancelled uploads:", cancel_expired(db))
