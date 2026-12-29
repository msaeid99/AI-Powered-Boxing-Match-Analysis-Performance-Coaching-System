"""The user's boxers, how their numbers change, and comparing two matches.

Every number is read from saved results. Nothing is measured again here.
"""

from uuid import UUID

from sqlalchemy.orm import Session

from errors import AppError
from models import AthleteRow
from repositories import athletes as repo
from repositories.athletes import Analyzed
from services import results


def get(db: Session, athlete_id: UUID, owner_id: UUID) -> AthleteRow:
    row = repo.find_owned(db, athlete_id, owner_id)
    if row is None:
        raise AppError(404, "athlete_not_found", "Athlete not found")
    return row


def create(db: Session, owner_id: UUID, name: str) -> AthleteRow:
    row = AthleteRow(owner_user_id=owner_id, display_name=name)
    db.add(row)
    db.commit()
    return row


def rename(db: Session, athlete_id: UUID, owner_id: UUID, name: str) -> AthleteRow:
    row = get(db, athlete_id, owner_id)
    row.display_name = name
    db.commit()
    return row


def delete(db: Session, athlete_id: UUID, owner_id: UUID) -> None:
    """The matches stay. The database only removes the connection."""
    db.delete(get(db, athlete_id, owner_id))
    db.commit()


def _info(found: Analyzed) -> dict:
    match, player_id, job, result = found
    return {
        **results.info(job),
        "match_id": match.id,
        "title": match.title,
        "match_date": match.match_date,
        "created_at": match.created_at,
        "player_id": player_id,
        "metrics_catalog_version": result.analytics["metrics_catalog_version"],
    }


def _metrics(found: Analyzed) -> dict[str, dict]:
    for player in found.result.analytics["players"]:
        if player["player_id"] == found.player_id:
            return {m["metric_key"]: m for m in player["match"]}
    return {}


def _warnings(infos: list[dict]) -> list[str]:
    """Numbers from different versions must never be mixed without saying so."""
    found = []
    if any(i["is_placeholder"] for i in infos):
        found.append("placeholder_data")
    if len({i["pipeline_release"] for i in infos}) > 1:
        found.append("different_pipelines")
    if len({i["metrics_catalog_version"] for i in infos}) > 1:
        found.append("different_metric_definitions")
    return found


def history(db: Session, athlete_id: UUID, owner_id: UUID, metric_key: str) -> dict:
    athlete = get(db, athlete_id, owner_id)
    points, unit = [], None
    for found in repo.analyzed_matches(db, owner_id, athlete_id):
        metric = _metrics(found).get(metric_key)
        if metric is None:
            continue  # this version did not measure it
        unit = metric["unit"]
        points.append(
            {
                **_info(found),
                "value": metric["value"],
                "sample_size": metric["sample_size"],
                "reliability": metric["reliability"],
            }
        )
    # The day of the fight, or the day it was entered if nobody wrote the date.
    points.sort(
        key=lambda p: (p["match_date"] or p["created_at"].date(), p["created_at"])
    )
    return {
        "athlete": athlete,
        "metric_key": metric_key,
        "unit": unit,
        "points": points,
        "warnings": _warnings(points),
    }


def _changes(a: dict[str, dict], b: dict[str, dict], comparable: bool) -> list[dict]:
    changes = []
    for key in sorted(a.keys() & b.keys()):
        before, after = a[key]["value"], b[key]["value"]
        diff = None
        if comparable and before is not None and after is not None:
            diff = round(after - before, 6)
        changes.append(
            {
                "metric_key": key,
                "unit": b[key]["unit"],
                "a": before,
                "b": after,
                "diff": diff,
            }
        )
    return changes


def compare(db: Session, a_id: UUID, b_id: UUID, owner_id: UUID) -> dict:
    if a_id == b_id:
        raise AppError(422, "same_match", "Choose two different matches")
    sides = []
    for match_id in (a_id, b_id):
        match, job, result = results.latest(db, match_id, owner_id)
        sides.append(
            {
                p.athlete_id: Analyzed(match, p.player_id, job, result)
                for p in match.participants
                if p.athlete_id
            }
        )
    a, b = sides
    both = [athlete_id for athlete_id in a if athlete_id in b]
    if not both:
        raise AppError(
            409, "no_common_athlete", "Connect the same athlete to both matches first"
        )
    infos = [_info(side[both[0]]) for side in sides]
    warnings = _warnings(infos)
    comparable = "different_metric_definitions" not in warnings
    return {
        "athletes": [
            {
                "athlete": get(db, i, owner_id),
                "a": _info(a[i]),
                "b": _info(b[i]),
                "metrics": _changes(_metrics(a[i]), _metrics(b[i]), comparable),
            }
            for i in both
        ],
        "warnings": warnings,
    }
