"""Reads the saved results. Nothing is calculated here, only read."""

import base64
import binascii
from datetime import timedelta
from uuid import UUID

from sqlalchemy.orm import Session

import storage
from errors import AppError
from models import JobRow, MatchRow, ResultRow, VideoRow
from repositories import jobs as jobs_repo
from repositories import results as repo
from services import jobs, matches

MEDIA_SECONDS = 60 * 60
TOTALS = {
    "punches": "M01",
    "punches_per_minute": "M02",
    "landed_ratio": "M11",
    "blocked_ratio": "M12",
    "missed_ratio": "M13",
    "combinations": "M14",
}


def latest(
    db: Session, match_id: UUID, owner_id: UUID
) -> tuple[MatchRow, JobRow, ResultRow]:
    match = matches.get_match(db, match_id, owner_id)
    job = jobs_repo.latest_with_results(db, match_id)
    if job is None:
        raise AppError(404, "results_not_ready", "This match has no results yet")
    return match, job, db.get_one(ResultRow, job.id)


def info(job: JobRow) -> dict:
    return {
        "job_id": job.id,
        "pipeline_release": job.pipeline_release,
        "is_placeholder": job.pipeline_release.startswith("stub"),
    }


def summary(db: Session, match_id: UUID, owner_id: UUID) -> dict:
    match, job, result = latest(db, match_id, owner_id)
    names = {p.player_id: p.display_name for p in match.participants}
    players = []
    for player in result.analytics["players"]:
        values = {m["metric_key"]: m["value"] for m in player["match"]}
        players.append(
            {
                "player_id": player["player_id"],
                "display_name": names[player["player_id"]],
                "totals": {name: values[key] for name, key in TOTALS.items()},
            }
        )
    return {
        **info(job),
        "players": players,
        "rounds": result.analytics["rounds"],
        "scoring_overview": repo.round_assessments(db, job.id),
    }


def _decode_cursor(cursor: str, job_id: UUID) -> tuple[int, UUID]:
    try:
        raw = base64.b64decode(cursor, altchars=b"-_", validate=True).decode()
        job, peak_ms, event_id = raw.split("|")
        same_job = UUID(job) == job_id
        position = int(peak_ms), UUID(event_id)
    except (binascii.Error, ValueError):
        raise AppError(
            400, "invalid_cursor", "Start again from the first page"
        ) from None
    if not same_job:
        raise AppError(
            409, "results_changed", "There are new results. Start from the first page"
        )
    return position


def events(
    db: Session,
    match_id: UUID,
    owner_id: UUID,
    filters: dict,
    limit: int,
    cursor: str | None,
    with_combinations: bool,
) -> dict:
    _, job, result = latest(db, match_id, owner_id)
    after = _decode_cursor(cursor, job.id) if cursor else None
    rows = repo.events(db, job.id, filters, limit + 1, after)
    page, next_cursor = rows[:limit], None
    if len(rows) > limit:
        raw = f"{job.id}|{page[-1].peak_ms}|{page[-1].event_id}"
        next_cursor = base64.urlsafe_b64encode(raw.encode()).decode()
    combinations = None
    if with_combinations:
        combinations = [
            c
            for c in result.combinations
            if filters["player_id"] in (None, c["player_id"])
            and filters["round_number"] in (None, c["round_number"])
        ]
    return {
        **info(job),
        "items": [row.document for row in page],
        "corrections": repo.corrections_of(db, match_id, page),
        "next_cursor": next_cursor,
        "combinations": combinations,
    }


def analytics(db: Session, match_id: UUID, owner_id: UUID) -> dict:
    _, job, result = latest(db, match_id, owner_id)
    return {**info(job), **result.analytics}


def coach_report(
    db: Session, match_id: UUID, owner_id: UUID, player_id: str, language: str
) -> dict:
    _, job, result = latest(db, match_id, owner_id)
    for report in result.coach_reports:
        if (report["player_id"], report["language"]) == (player_id, language):
            return {**info(job), **report}
    raise AppError(404, "report_not_found", "There is no report in this language")


def media(db: Session, match_id: UUID, owner_id: UUID) -> dict:
    _, job, _ = latest(db, match_id, owner_id)
    video = db.get_one(VideoRow, job.video_id)
    return {
        **info(job),
        "original": storage.public_link(video.storage_key, MEDIA_SECONDS),
        # Made by the real S0 and S14, which do not exist yet.
        "proxy": None,
        "annotated": None,
        "thumbnails": [],
        "expires_at": jobs.now() + timedelta(seconds=MEDIA_SECONDS),
    }
