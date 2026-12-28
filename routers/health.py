import logging

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

import queue_client
import storage
from deps import get_db
from errors import AppError

logger = logging.getLogger("bas")
router = APIRouter(tags=["health"])


@router.get("/health")
def health():
    """Is the server process alive?"""
    return {"status": "ok"}


@router.get("/ready")
def ready(db: Session = Depends(get_db)):
    """Can the server reach its database, queue and storage?"""
    checks = {
        "database": lambda: db.execute(text("SELECT 1")),
        "queue": queue_client.check,
        "storage": storage.check,
    }
    down = []
    for name, check in checks.items():
        try:
            check()
        except Exception as exc:  # any failure means "not ready"
            logger.warning("%s is not reachable: %s", name, type(exc).__name__)
            down.append(name)
    if down:
        raise AppError(503, "not_ready", "Not reachable: " + ", ".join(down))
    return {"status": "ready"}
