from uuid import UUID

from fastapi import APIRouter, Depends, Header
from sqlalchemy.orm import Session

from deps import get_current_user, get_db
from models import UserRow
from schemas import (
    PartsToSign,
    SignedParts,
    UploadComplete,
    UploadCompleted,
    UploadCreate,
    UploadCreated,
    UploadState,
)
from services import uploads as service

router = APIRouter(tags=["uploads"])


@router.post(
    "/matches/{match_id}/uploads", response_model=UploadCreated, status_code=201
)
def start_upload(
    match_id: UUID,
    data: UploadCreate,
    idempotency_key: str = Header(min_length=8, max_length=100),
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """Step 1. Sending the same Idempotency-Key again returns the same upload."""
    row = service.start(db, match_id, user.id, idempotency_key, data)
    return UploadCreated(
        upload_id=row.id,
        part_size=row.part_size,
        parts_total=row.parts_total,
        expires_at=row.expires_at,
    )


@router.post("/uploads/{upload_id}/parts:sign", response_model=SignedParts)
def sign_parts(
    upload_id: UUID,
    data: PartsToSign,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """Step 2. Links for sending parts straight to storage with PUT (15 minutes)."""
    return {"parts": service.sign_parts(db, upload_id, user.id, data.part_numbers)}


@router.get("/uploads/{upload_id}", response_model=UploadState)
def upload_state(
    upload_id: UUID,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """Which parts arrived. Use this to resume."""
    return service.state(db, upload_id, user.id)


@router.post("/uploads/{upload_id}/complete", response_model=UploadCompleted)
def complete_upload(
    upload_id: UUID,
    data: UploadComplete,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """Step 3. Joins the parts into one video. Safe to send again."""
    video = service.complete(db, upload_id, user.id, data.parts)
    return UploadCompleted(video_id=video.id, size_bytes=video.size_bytes)


@router.delete("/uploads/{upload_id}", status_code=204)
def cancel_upload(
    upload_id: UUID,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    service.cancel(db, upload_id, user.id)
