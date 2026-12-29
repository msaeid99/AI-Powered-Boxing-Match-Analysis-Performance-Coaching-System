"""The rules for matches. Knows nothing about HTTP routes."""

import base64
import binascii
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.orm import Session

from errors import AppError
from models import MatchRow, ParticipantRow, RoundRow
from repositories import matches as repo
from schemas import MatchCreate, RoundsIn, SeedIn, SeedOut, SeedsIn
from services import athletes, jobs

CORNERS = {"P1": "red", "P2": "blue"}


def _encode_cursor(row: MatchRow) -> str:
    raw = f"{row.created_at.isoformat()}|{row.id}"
    return base64.urlsafe_b64encode(raw.encode()).decode()


def _decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        raw = base64.b64decode(cursor, altchars=b"-_", validate=True).decode()
        created_at, match_id = raw.split("|")
        return datetime.fromisoformat(created_at), UUID(match_id)
    except (binascii.Error, ValueError):
        raise AppError(
            400, "invalid_cursor", "Start again from the first page"
        ) from None


def get_match(
    db: Session, match_id: UUID, owner_id: UUID, *, lock: bool = False
) -> MatchRow:
    row = repo.find_owned(db, match_id, owner_id, lock=lock)
    if row is None:
        # The same answer for "does not exist", "deleted" and "not yours".
        raise AppError(404, "match_not_found", "Match not found")
    return row


def _check_athletes(db: Session, owner_id: UUID, ids: list[UUID | None]) -> None:
    given = [i for i in ids if i]
    for athlete_id in given:
        athletes.get(db, athlete_id, owner_id)
    if len(set(given)) != len(given):
        raise AppError(422, "same_athlete_twice", "A boxer cannot fight himself")


def link_athlete(
    db: Session, match_id: UUID, owner_id: UUID, player_id: str, athlete_id: UUID | None
) -> MatchRow:
    row = get_match(db, match_id, owner_id, lock=True)
    others = [p.athlete_id for p in row.participants if p.player_id != player_id]
    _check_athletes(db, owner_id, [athlete_id, *others])
    for participant in row.participants:
        if participant.player_id == player_id:
            participant.athlete_id = athlete_id
    db.commit()
    return row


def create_match(db: Session, owner_id: UUID, data: MatchCreate) -> MatchRow:
    _check_athletes(db, owner_id, [p.athlete_id for p in data.participants])
    row = MatchRow(
        **data.model_dump(exclude={"participants"}),
        owner_user_id=owner_id,
        participants=[
            ParticipantRow(**p.model_dump(), corner=CORNERS[p.player_id])
            for p in sorted(data.participants, key=lambda p: p.player_id)
        ],
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def list_matches(
    db: Session, owner_id: UUID, limit: int, cursor: str | None
) -> tuple[list[MatchRow], str | None]:
    after = _decode_cursor(cursor) if cursor else None
    # Ask for one extra row, only to know whether another page exists.
    rows = repo.list_owned(db, owner_id, limit + 1, after)
    page = rows[:limit]
    return page, _encode_cursor(page[-1]) if len(rows) > limit else None


def delete_match(db: Session, match_id: UUID, owner_id: UUID) -> None:
    row = get_match(db, match_id, owner_id, lock=True)
    row.deleted_at = datetime.now(timezone.utc)
    jobs.stop_active(db, match_id)  # do not keep analyzing a deleted match
    db.commit()


def replace_rounds(
    db: Session, match_id: UUID, owner_id: UUID, data: RoundsIn
) -> tuple[list[RoundRow], UUID | None]:
    """Also returns the job that recalculates the results, if there is one."""
    row = get_match(db, match_id, owner_id, lock=True)
    if data.rounds[-1].round_number > row.rounds_planned:
        raise AppError(
            422,
            "round_out_of_range",
            f"This match has {row.rounds_planned} planned rounds",
        )
    row.rounds.clear()
    db.flush()  # remove the old rounds before adding the new ones
    row.rounds.extend(RoundRow(**r.model_dump(), source="manual") for r in data.rounds)
    rerun_job_id, message = jobs.inputs_changed(db, row)
    db.commit()
    jobs.send_later(message)
    return row.rounds, rerun_job_id


def replace_seeds(
    db: Session, match_id: UUID, owner_id: UUID, data: SeedsIn
) -> list[SeedOut]:
    row = get_match(db, match_id, owner_id, lock=True)
    seeds: dict[str, SeedIn] = {s.player_id: s for s in data.seeds}
    for participant in row.participants:
        seed = seeds.get(participant.player_id)
        participant.seed_timestamp_ms = seed.timestamp_ms if seed else None
        participant.seed_x_norm = seed.x_norm if seed else None
        participant.seed_y_norm = seed.y_norm if seed else None
    db.commit()
    return read_seeds(row)


def read_seeds(row: MatchRow) -> list[SeedOut]:
    return [
        SeedOut.model_validate(
            {
                "player_id": p.player_id,
                "timestamp_ms": p.seed_timestamp_ms,
                "x_norm": p.seed_x_norm,
                "y_norm": p.seed_y_norm,
            }
        )
        for p in row.participants
        if p.seed_timestamp_ms is not None
    ]
