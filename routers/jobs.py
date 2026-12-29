from uuid import UUID

from fastapi import APIRouter, Depends, Header
from sqlalchemy.orm import Session

from deps import get_current_user, get_db
from models import UserRow
from schemas import JobCreate, JobOut
from services import jobs as service

router = APIRouter(tags=["jobs"])


@router.post(
    "/matches/{match_id}/analysis-jobs", response_model=JobOut, status_code=202
)
def start_analysis(
    match_id: UUID,
    data: JobCreate,
    idempotency_key: str = Header(min_length=8, max_length=100),
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """Starts the analysis. Sending the same Idempotency-Key again is safe."""
    return service.create(db, match_id, user.id, idempotency_key, data)


@router.get("/jobs/{job_id}", response_model=JobOut)
def get_job(
    job_id: UUID,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """Ask every 5 seconds to show the progress."""
    return service.get(db, job_id, user.id)


@router.post("/jobs/{job_id}/cancel", response_model=JobOut, status_code=202)
def cancel_job(
    job_id: UUID,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """A running job stops at its next step, so keep asking for its status."""
    return service.cancel(db, job_id, user.id)


@router.post("/jobs/{job_id}/retry", response_model=JobOut, status_code=202)
def retry_job(
    job_id: UUID,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """Continues a failed job after its last finished stage."""
    return service.retry(db, job_id, user.id)
