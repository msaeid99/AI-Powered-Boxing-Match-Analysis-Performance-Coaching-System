"""The ring from above: where both boxers stood, and who held the centre.

The AI only says where the boxers are. The numbers are calculated here from those
positions, so they always fit the rounds the user entered.
"""

from uuid import UUID

from sqlalchemy.orm import Session

from errors import AppError
from models import MatchRow, RingMapRow
from schemas import RingCorners
from services import matches

# Closer to a rope than this share of the ring counts as "near the ropes". This is
# our choice, so it is sent with the numbers.
NEAR_ROPES = 0.18
PLAYERS = ("P1", "P2")


def save_corners(
    db: Session, match_id: UUID, owner_id: UUID, corners: RingCorners
) -> dict:
    match = matches.get_match(db, match_id, owner_id, lock=True)
    match.ring_corners = corners.model_dump()
    db.commit()
    return match.ring_corners


def read_corners(db: Session, match_id: UUID, owner_id: UUID) -> dict:
    corners = matches.get_match(db, match_id, owner_id).ring_corners
    if corners is None:
        raise AppError(404, "ring_corners_not_set", "Nobody marked the ring corners")
    return corners


def _from_centre(spot: list[float]) -> float:
    return (spot[0] - 0.5) ** 2 + (spot[1] - 0.5) ** 2


def _to_ropes(spot: list[float]) -> float:
    return min(spot[0], spot[1], 1 - spot[0], 1 - spot[1])


def numbers(positions: list[dict]) -> dict:
    """Counts only the moments when both positions are known."""
    known = [p for p in positions if p["P1"] and p["P2"]]

    def share(count: int) -> float | None:
        return round(count / len(known), 4) if known else None

    p1_nearer = sum(_from_centre(p["P1"]) < _from_centre(p["P2"]) for p in known)
    return {
        "coverage": round(len(known) / len(positions), 4) if positions else 0,
        "nearer_centre": {"P1": share(p1_nearer), "P2": share(len(known) - p1_nearer)},
        "near_ropes": {
            player: share(sum(_to_ropes(p[player]) < NEAR_ROPES for p in known))
            for player in PLAYERS
        },
    }


def _thinner(positions: list[dict], every_ms: int) -> list[dict]:
    """At most one position in every step, so the answer stays small."""
    kept, step = [], None
    for p in positions:
        if p["time_ms"] // every_ms != step:
            kept.append(p)
            step = p["time_ms"] // every_ms
    return kept


def read(db: Session, match: MatchRow, every_ms: int) -> dict | None:
    row = db.get(RingMapRow, match.id)
    if row is None:
        return None
    by_round = {
        r.round_number: [
            p for p in row.positions if r.start_ms <= p["time_ms"] < r.end_ms
        ]
        for r in match.rounds
    }
    counted = row.positions
    if by_round:  # the breaks between the rounds do not count
        counted = [p for part in by_round.values() for p in part]
    return {
        "model_version": row.model_version,
        "is_placeholder": row.model_version.startswith("stub"),
        "corners_changed": row.corners != match.ring_corners,
        "near_ropes_limit": NEAR_ROPES,
        "match": numbers(counted),
        "by_round": {str(n): numbers(part) for n, part in by_round.items()},
        "positions": _thinner(row.positions, every_ms),
    }


def ring_map(db: Session, match_id: UUID, owner_id: UUID, every_ms: int) -> dict:
    found = read(db, matches.get_match(db, match_id, owner_id), every_ms)
    if found is None:
        raise AppError(404, "ring_map_not_ready", "This match has no ring map yet")
    return found
