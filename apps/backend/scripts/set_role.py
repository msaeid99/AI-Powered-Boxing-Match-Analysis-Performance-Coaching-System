"""Changes the role of an account. The only way to make someone a judge.

uv run python -m scripts.set_role person@example.com judge
"""

import argparse

from db import SessionLocal
from services.users import find_by_email

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("email")
    parser.add_argument("role", choices=["coach", "judge", "athlete"])
    args = parser.parse_args()
    with SessionLocal() as db:
        user = find_by_email(db, args.email)
        if user is None:
            raise SystemExit("There is no account with this email")
        user.role = args.role
        db.commit()
    print(f"{args.email} is now: {args.role}")
