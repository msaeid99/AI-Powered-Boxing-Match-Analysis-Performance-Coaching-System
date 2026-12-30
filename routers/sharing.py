"""Links that show the results of one match to somebody without an account."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Response
from sqlalchemy.orm import Session

from deps import get_current_user, get_db
from models import UserRow
from routers.auth import address_of
from schemas import SharedOut, ShareLinkCreated, ShareLinkIn, ShareLinkOut
from services import sharing as service

router = APIRouter(tags=["sharing"])


@router.post(
    "/matches/{match_id}/share-links", response_model=ShareLinkCreated, status_code=201
)
def create_share_link(
    match_id: UUID,
    data: ShareLinkIn,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """Everybody who has the url can read this match until it ends or is removed."""
    return service.create(db, match_id, user.id, data)


@router.get("/matches/{match_id}/share-links", response_model=list[ShareLinkOut])
def list_share_links(
    match_id: UUID,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """The links that still work."""
    return service.list_active(db, match_id, user.id)


@router.delete("/matches/{match_id}/share-links/{link_id}", status_code=204)
def remove_share_link(
    match_id: UUID,
    link_id: UUID,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """The link stops working immediately. A video link that was already opened
    works for up to 60 minutes more."""
    service.remove(db, match_id, user.id, link_id)


@router.get("/shared", response_model=SharedOut)
def open_share_link(
    response: Response,
    x_share_token: Annotated[str, Header(min_length=1, max_length=200)],
    db: Session = Depends(get_db),
    address: str = Depends(address_of),
):
    """What the visitor sees. No login: send the part of the url after "token=" in
    the X-Share-Token header, never in an address, so it does not end up in logs."""
    response.headers["Cache-Control"] = "no-store"
    return service.open_link(db, x_share_token, address)
