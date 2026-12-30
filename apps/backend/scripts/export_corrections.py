"""Writes the corrections of the coaches as training data for the AI team.

    uv run python -m scripts.export_corrections
    uv run python -m scripts.export_corrections --to corrections.jsonl

One line is one example. Only users who allowed it (allow_training) are included,
and there are no names, emails or notes in the file. Corrections of fake results
are left out: they would teach the AI nonsense.
"""

import argparse
import json
from collections import Counter
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from db import SessionLocal
from models import CorrectionRow, MatchRow, UserRow, VideoRow


def examples(db: Session) -> tuple[list[dict], Counter]:
    query = (
        select(CorrectionRow, VideoRow.id, UserRow.role, UserRow.allow_training)
        .join(MatchRow, MatchRow.id == CorrectionRow.match_id)
        .join(UserRow, UserRow.id == CorrectionRow.corrected_by)
        .join(VideoRow, VideoRow.match_id == MatchRow.id)
        .where(MatchRow.deleted_at.is_(None))
        .order_by(CorrectionRow.match_id, CorrectionRow.time_ms)
    )
    found, left_out = [], Counter[str]()
    for row, video_id, role, allowed in db.execute(query):
        if not allowed:
            left_out["the user did not allow it"] += 1
        elif (row.pipeline_release or "").startswith("stub"):
            left_out["it corrects a fake result"] += 1
        else:
            found.append(
                {
                    "video_id": str(video_id),
                    "time_ms": row.time_ms,
                    "event_type": row.event_type,
                    "player_id": row.player_id,
                    "verdict": row.verdict,
                    "ai_said": row.original,
                    "correct": row.correct,
                    "corrected_by_role": role,
                    "pipeline_release": row.pipeline_release,
                }
            )
    return found, left_out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--to", type=Path, default=Path("corrections.jsonl"))
    target = parser.parse_args().to
    with SessionLocal() as db:
        found, left_out = examples(db)
    lines = "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in found)
    target.write_text(lines, encoding="utf-8", newline="\n")
    print(f"Saved {len(found)} examples in {target}")
    for reason, count in left_out.items():
        print(f"  Left out {count}: {reason}")


if __name__ == "__main__":
    main()
