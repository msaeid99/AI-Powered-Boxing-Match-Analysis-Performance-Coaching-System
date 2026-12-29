"""Database queries for matches. No business rules here."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from models import MatchRow


def find_owned(
    db: Session, match_id: UUID, owner_id: UUID, *, lock: bool = False
) -> MatchRow | None:
    """The match, only if it belongs to this user and is not deleted."""
    query = select(MatchRow).where(
        MatchRow.id == match_id,
        MatchRow.owner_user_id == owner_id,
        MatchRow.deleted_at.is_(None),
    )
    if lock:
        # Two edits of the same match at the same moment wait for each other.
        query = query.with_for_update()
    return db.scalar(query)


def list_owned(
    db: Session, owner_id: UUID, count: int, after: tuple[datetime, UUID] | None
) -> list[MatchRow]:
    """Newest first, starting after the given (created_at, id) position."""
    query = select(MatchRow).where(
        MatchRow.owner_user_id == owner_id, MatchRow.deleted_at.is_(None)
    )
    if after is not None:
        created_at, match_id = after
        query = query.where(
            or_(
                MatchRow.created_at < created_at,
                and_(MatchRow.created_at == created_at, MatchRow.id < match_id),
            )
        )
    query = query.order_by(MatchRow.created_at.desc(), MatchRow.id.desc())
    return list(db.scalars(query.limit(count)))
