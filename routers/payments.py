"""The plans, and paying for one. Only in test mode for now: no real money."""

from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from deps import get_current_user, get_db
from models import UserRow
from schemas import PaymentIn, PaymentOut, PlansOut, TestResultIn
from services import payments as service

router = APIRouter(tags=["payments"])


@router.get("/plans", response_model=PlansOut)
def list_plans():
    """Prices in Egyptian pounds. No account needed."""
    return service.plans()


@router.post("/payments", response_model=PaymentOut, status_code=201)
def start_payment(
    data: PaymentIn,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """Never send card numbers here. An earlier unfinished payment is canceled."""
    return service.start(db, user, data)


@router.post("/payments/{payment_id}/test-result", response_model=PaymentOut)
def finish_test_payment(
    payment_id: UUID,
    data: TestResultIn,
    db: Session = Depends(get_db),
    user: UserRow = Depends(get_current_user),
):
    """Plays the part of the payment company. Works only for test payments."""
    return service.finish_test(db, user, payment_id, data.paid)


@router.get("/payments", response_model=list[PaymentOut])
def my_payments(
    db: Session = Depends(get_db), user: UserRow = Depends(get_current_user)
):
    """Your finished payments, newest first."""
    return service.mine(db, user)
