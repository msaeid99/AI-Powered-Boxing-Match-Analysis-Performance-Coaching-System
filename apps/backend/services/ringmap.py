"""The ring from above: where both boxers stood, and who held the centre.

The AI only says where the boxers are. The numbers are calculated here from those
positions, so they always fit the rounds the user entered.
"""

from math import hypot
from uuid import UUID

from sqlalchemy.orm import Session

from errors import AppError
from models import MatchRow, RingMapRow
from schemas import RingCorners
from services import matches

# Closer to a rope than this share of the ring counts as "near the ropes". This is
# our choice, so it is sent with the numbers.
NEAR_ROPES = 0.18

# Pressure: a boxer walks towards the other one, who backs up at the same time.
# Speeds are in ring sides per second, measured over STEP_MS.
STEP_MS = 400
FORWARD = 0.06
BACKWARD = 0.03

# How long something must last to be a key moment.
SHORTEST_MS = {"near_ropes": 2000, "pressure": 1000}
SHORT_BREAK_MS = 500  # shorter interruptions do not end a moment
BEFORE_MS, AFTER_MS, LONGEST_CLIP_MS = 1000, 1000, 15_000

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


def _who_pushes(positions: list[dict]) -> list[tuple[int, str | None]]:
    """For every time that can be measured: P1 or P2 if he pushes the other one
    back, None if nobody does."""
    found: list[tuple[int, str | None]] = []
    later = 0
    for now in positions:
        while (
            later < len(positions)
            and positions[later]["time_ms"] < now["time_ms"] + STEP_MS
        ):
            later += 1
        if later == len(positions):
            break
        then = positions[later]
        ms = then["time_ms"] - now["time_ms"]
        if ms > 2.5 * STEP_MS:  # for example the break between two rounds
            continue
        if not (now["P1"] and now["P2"] and then["P1"] and then["P2"]):
            continue
        # The direction from P1 to P2, and how fast each one moves along it.
        x, y = now["P2"][0] - now["P1"][0], now["P2"][1] - now["P1"][1]
        distance = hypot(x, y)
        if not distance:
            continue
        p1, p2 = (
            ((then[p][0] - now[p][0]) * x + (then[p][1] - now[p][1]) * y)
            / distance
            / (ms / 1000)
            for p in PLAYERS
        )
        pushes = None
        if p1 > FORWARD and p2 > BACKWARD:
            pushes = "P1"
        elif -p2 > FORWARD and -p1 > BACKWARD:
            pushes = "P2"
        found.append((now["time_ms"], pushes))
    return found


def numbers(positions: list[dict]) -> dict:
    """Counts only the moments when both positions are known."""
    known = [p for p in positions if p["P1"] and p["P2"]]

    def share(count: int) -> float | None:
        return round(count / len(known), 4) if known else None

    pushes = _who_pushes(positions)
    p1_nearer = sum(_from_centre(p["P1"]) < _from_centre(p["P2"]) for p in known)
    return {
        "coverage": round(len(known) / len(positions), 4) if positions else 0,
        "nearer_centre": {"P1": share(p1_nearer), "P2": share(len(known) - p1_nearer)},
        "near_ropes": {
            player: share(sum(_to_ropes(p[player]) < NEAR_ROPES for p in known))
            for player in PLAYERS
        },
        "pressure": {
            player: round(sum(who == player for _, who in pushes) / len(pushes), 4)
            if pushes
            else None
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


def _in_rounds(match: MatchRow, positions: list[dict]) -> dict[int | None, list[dict]]:
    return {
        r.round_number: [p for p in positions if r.start_ms <= p["time_ms"] < r.end_ms]
        for r in match.rounds
    }


def _shown(match: MatchRow, row: RingMapRow, every_ms: int) -> dict:
    by_round = _in_rounds(match, row.positions)
    counted = row.positions
    if by_round:  # the breaks between the rounds do not count
        counted = [p for part in by_round.values() for p in part]
    return {
        "model_version": row.model_version,
        "is_placeholder": _is_fake(row),
        "corners_changed": row.corners != match.ring_corners,
        "near_ropes_limit": NEAR_ROPES,
        "match": numbers(counted),
        "by_round": {str(n): numbers(part) for n, part in by_round.items()},
        "positions": _thinner(row.positions, every_ms),
    }


def for_visitor(db: Session, match: MatchRow) -> dict | None:
    row = db.get(RingMapRow, match.id)
    return _shown(match, row, every_ms=200) if row else None


def _is_fake(row: RingMapRow) -> bool:
    return row.model_version.startswith("stub")


def _find(db: Session, match: MatchRow) -> RingMapRow:
    row = db.get(RingMapRow, match.id)
    if row is None:
        raise AppError(404, "ring_map_not_ready", "This match has no ring map yet")
    return row


def ring_map(db: Session, match_id: UUID, owner_id: UUID, every_ms: int) -> dict:
    match = matches.get_match(db, match_id, owner_id)
    return _shown(match, _find(db, match), every_ms)


def _stretches(marked: list[tuple[int, bool]], shortest: int) -> list[tuple[int, int]]:
    """Joins the marked times into stretches from start to end."""
    found: list[list[int]] = []
    for time_ms, yes in marked:
        if not yes:
            continue
        if found and time_ms - found[-1][1] <= SHORT_BREAK_MS:
            found[-1][1] = time_ms
        else:
            found.append([time_ms, time_ms])
    return [(start, end) for start, end in found if end - start >= shortest]


def _moments_in(positions: list[dict], round_number: int | None) -> list[dict]:
    found = []
    pushes = _who_pushes(positions)
    for player in PLAYERS:
        marks = {
            "near_ropes": [
                (p["time_ms"], bool(p[player]) and _to_ropes(p[player]) < NEAR_ROPES)
                for p in positions
            ],
            "pressure": [(time_ms, who == player) for time_ms, who in pushes],
        }
        for kind, marked in marks.items():
            for start, end in _stretches(marked, SHORTEST_MS[kind]):
                if kind == "pressure":
                    end += STEP_MS  # the last step also belongs to it
                clip_start = max(0, start - BEFORE_MS)
                found.append(
                    {
                        "kind": kind,
                        "player_id": player,
                        "round_number": round_number,
                        "start_ms": start,
                        "end_ms": end,
                        "clip_start_ms": clip_start,
                        "clip_end_ms": min(
                            end + AFTER_MS, clip_start + LONGEST_CLIP_MS
                        ),
                    }
                )
    return found


def _mostly_the_same(a: dict, b: dict) -> bool:
    shared = min(a["end_ms"], b["end_ms"]) - max(a["start_ms"], b["start_ms"])
    shorter = min(m["end_ms"] - m["start_ms"] for m in (a, b))
    return shared > shorter / 2


def moments(db: Session, match_id: UUID, owner_id: UUID, limit: int) -> dict:
    match = matches.get_match(db, match_id, owner_id)
    row = _find(db, match)
    parts = _in_rounds(match, row.positions) or {None: row.positions}
    found = [m for n, part in parts.items() for m in _moments_in(part, n)]
    # The clearest first: how much longer it lasts than it must.
    found.sort(key=lambda m: (m["start_ms"] - m["end_ms"]) / SHORTEST_MS[m["kind"]])
    chosen: list[dict] = []
    for moment in found:
        # "Blue pushes" and "red is on the ropes" are often one and the same moment.
        if len(chosen) < limit and not any(_mostly_the_same(moment, c) for c in chosen):
            chosen.append(moment)
    return {
        "is_placeholder": _is_fake(row),
        "corners_changed": row.corners != match.ring_corners,
        "items": sorted(chosen, key=lambda m: m["start_ms"]),
    }
