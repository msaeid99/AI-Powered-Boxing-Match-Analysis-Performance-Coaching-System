"""Share links: somebody without an account reads the results of one match.

The visitor sees only what is in SharedOut. Never the owner's account, notes, judge
scores or other matches.
"""

from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

import config
import storage
from errors import AppError
from models import MatchRow, ShareLinkRow, VideoRow
from schemas import ShareLinkIn
from security import hash_token, new_token
from services import matches, ratelimit, results, ringmap

MAX_LINKS = 20  # active ones, for one match
VIDEO_SECONDS = 60 * 60


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _active(match_id: UUID):
    return select(ShareLinkRow).where(
        ShareLinkRow.match_id == match_id, ShareLinkRow.expires_at > _now()
    )


def create(db: Session, match_id: UUID, owner_id: UUID, data: ShareLinkIn) -> dict:
    matches.get_match(db, match_id, owner_id, lock=True)
    results.latest(db, match_id, owner_id)  # nothing to share before that
    count = db.scalar(select(func.count()).select_from(_active(match_id).subquery()))
    if count and count >= MAX_LINKS:
        raise AppError(409, "too_many_links", "Remove an old link of this match first")
    token = new_token()
    row = ShareLinkRow(
        match_id=match_id,
        token_hash=hash_token(token),
        expires_at=_now() + timedelta(days=data.expires_in_days),
        include_video=data.include_video,
        coach_report_for=data.coach_report_for,
    )
    db.add(row)
    db.commit()
    # Only now is the token known. The database keeps just its hash.
    return {
        "id": row.id,
        "url": f"{config.WEB_APP_URL}/shared#token={token}",
        "include_video": row.include_video,
        "coach_report_for": row.coach_report_for,
        "created_at": row.created_at,
        "expires_at": row.expires_at,
    }


def list_active(db: Session, match_id: UUID, owner_id: UUID) -> list[ShareLinkRow]:
    matches.get_match(db, match_id, owner_id)
    return list(db.scalars(_active(match_id).order_by(ShareLinkRow.created_at)))


def remove(db: Session, match_id: UUID, owner_id: UUID, link_id: UUID) -> None:
    matches.get_match(db, match_id, owner_id)
    row = db.get(ShareLinkRow, link_id)
    if row is None or row.match_id != match_id:
        raise AppError(404, "share_link_not_found", "Share link not found")
    db.delete(row)
    db.commit()


def open_link(db: Session, token: str, address: str) -> dict:
    ratelimit.check(f"shared:{address}", config.SHARED_VIEWS_PER_MINUTE)
    link = db.scalar(
        select(ShareLinkRow)
        .join(MatchRow, MatchRow.id == ShareLinkRow.match_id)
        .where(
            ShareLinkRow.token_hash == hash_token(token),
            ShareLinkRow.expires_at > _now(),
            MatchRow.deleted_at.is_(None),
        )
    )
    if link is None:
        # The same answer for wrong, too old, switched off and deleted.
        raise AppError(404, "share_link_not_valid", "This link does not work anymore")
    match = db.get_one(MatchRow, link.match_id)
    owner_id = match.owner_user_id
    _, job, result = results.latest(db, match.id, owner_id)
    video = None
    if link.include_video:
        row = db.get_one(VideoRow, job.video_id)
        video = storage.public_link(row.storage_key, VIDEO_SECONDS)
    return {
        **results.summary(db, match.id, owner_id),
        "title": match.title,
        "match_date": match.match_date,
        "coach_reports": [
            r for r in result.coach_reports if r["player_id"] == link.coach_report_for
        ],
        "ring_map": ringmap.read(db, match, every_ms=200),
        "video": video,
        "link_expires_at": link.expires_at,
    }
