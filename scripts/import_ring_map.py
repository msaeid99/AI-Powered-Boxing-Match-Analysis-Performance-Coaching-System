"""Puts a ring map from the AI team into the database.

    uv run python -m scripts.import_ring_map ring-positions.json --match MATCH_ID
    uv run python -m scripts.import_ring_map examples/ring-map.json --match MATCH_ID

The file is what ring_map.py (from the ring map kit) writes. Use it until the real
AI runs in the worker. The times in the file must fit the video of this match.
"""

import argparse
import json
import sys
from pathlib import Path
from uuid import UUID

from pydantic import ValidationError

from contracts import RingMap
from db import SessionLocal
from models import MatchRow
from worker.persist import save_ring_map


def read_file(path: Path, version: str) -> RingMap:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        positions = data["positions"]
    except FileNotFoundError:
        sys.exit(f"There is no file {path}")
    except (ValueError, KeyError, TypeError):
        sys.exit("This is not a file from ring_map.py")
    try:
        # The "summary" in the file is ignored: the backend calculates it again.
        return RingMap(
            model_version=data.get("model_version", version), positions=positions
        )
    except ValidationError as exc:
        first = exc.errors()[0]
        where = " > ".join(map(str, first["loc"]))
        sys.exit(f"The format is not correct at {where}: {first['msg']}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("file", type=Path)
    parser.add_argument("--match", type=UUID, required=True)
    parser.add_argument("--version", default="ring-map-kit-1")
    args = parser.parse_args()
    ring_map = read_file(args.file, args.version)
    with SessionLocal() as db:
        match = db.get(MatchRow, args.match)
        if match is None or match.deleted_at:
            sys.exit("There is no match with this id")
        save_ring_map(db, match.id, ring_map)
        db.commit()
        print(f"Saved {len(ring_map.positions)} positions for: {match.title}")


if __name__ == "__main__":
    main()
