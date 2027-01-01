"""Shows the newest questions and complaints from the website.

uv run python -m scripts.messages
"""

from sqlalchemy import select

from db import SessionLocal
from models import ContactMessageRow

if __name__ == "__main__":
    with SessionLocal() as db:
        rows = db.scalars(
            select(ContactMessageRow)
            .order_by(ContactMessageRow.created_at.desc())
            .limit(20)
        ).all()
    if not rows:
        print("No messages yet.")
    for row in rows:
        print(f"{row.created_at.astimezone():%Y-%m-%d %H:%M}  {row.topic}")
        print(f"  {row.name} <{row.email}>")
        print("  " + row.message.replace("\n", "\n  ") + "\n")
