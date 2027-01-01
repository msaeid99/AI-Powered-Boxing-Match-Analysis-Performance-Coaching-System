"""Plans and payments.

For now only in test mode: everything works, but no money moves. For real money, a
payment company opens its own page for the card number, and tells this server the
result with a signed message. The website must never be believed about a payment.
"""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

import config
from errors import AppError
from models import PaymentRow, UserRow
from schemas import PaymentIn, PaymentOut, PlanOut, PlansOut

# The same prices as on the website. The server decides what a plan costs.
PLANS = {
    "coach": PlanOut(id="coach", price_egp=199, period="month", matches=6),
    "club": PlanOut(id="club", price_egp=500, period="month", matches=15),
    "event": PlanOut(id="event", price_egp=100, period="match", matches=1),
}


def plans() -> PlansOut:
    return PlansOut(
        payments="test" if config.PAYMENTS == "test" else "off",
        plans=list(PLANS.values()),
        methods=["card", "wallet", "kiosk"],
    )


def _only_in_test_mode() -> None:
    if config.PAYMENTS != "test":
        raise AppError(503, "payments_off", "Nobody can pay at the moment")


def start(db: Session, user: UserRow, data: PaymentIn) -> PaymentRow:
    _only_in_test_mode()
    db.execute(  # an earlier one he did not finish
        update(PaymentRow)
        .where(PaymentRow.user_id == user.id, PaymentRow.status == "pending")
        .values(status="canceled", finished_at=datetime.now(timezone.utc))
    )
    row = PaymentRow(
        user_id=user.id,
        plan=data.plan,
        method=data.method,
        amount_egp=PLANS[data.plan].price_egp,
        is_test=True,
    )
    db.add(row)
    db.commit()
    return row


def finish_test(db: Session, user: UserRow, payment_id: UUID, paid: bool) -> PaymentRow:
    _only_in_test_mode()
    row = db.scalar(
        select(PaymentRow)
        .where(PaymentRow.id == payment_id, PaymentRow.user_id == user.id)
        .with_for_update()
    )
    if row is None or not row.is_test:
        raise AppError(404, "payment_not_found", "Payment not found")
    if row.status != "pending":
        raise AppError(409, "payment_finished", "This payment has already ended")
    row.status = "paid" if paid else "canceled"
    row.finished_at = datetime.now(timezone.utc)
    db.commit()
    return row


def mine(db: Session, user: UserRow) -> list[PaymentOut]:
    rows = db.scalars(
        select(PaymentRow)
        .where(PaymentRow.user_id == user.id, PaymentRow.status != "pending")
        .order_by(PaymentRow.created_at.desc())
        .limit(50)
    )
    return [PaymentOut.model_validate(row) for row in rows]
