from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from deps import get_db
from errors import AppError

router = APIRouter(tags=["health"])


@router.get("/health")
def health():
    """Is the server process alive?"""
    return {"status": "ok"}


@router.get("/ready")
def ready(db: Session = Depends(get_db)):
    """Can the server reach its database?"""
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        raise AppError(503, "database_unavailable", "Database not reachable")
    return {"status": "ready"}
