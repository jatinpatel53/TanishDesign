"""Marketplace orders and money (ADR-0004).

Order life:
    awaiting_payment --paid webhook--> paid --supplier accepts--> accepted --ships--> shipped
    shipped --company confirms, or auto_release_days pass--> delivered --transfer--> settled
    shipped --company reports a problem--> disputed --owner: release--> delivered / refund
    awaiting_payment --company cancels, or the link expires--> cancelled
    paid / accepted / shipped / disputed --refund--> refunded
A payment that arrives for an order already cancelled is refunded at once.

Money is only moved by: the webhook (paid), settle() (transfer to the supplier) and refund().
Each writes the provider's reference once (database trigger) before the order changes status.
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.api.errors import AppError
from app.audit import record
from app.billing.providers import ProviderUnavailable
from app.db.models import (
    Manufacturer,
    MarketOrder,
    MarketOrderLine,
    MarketPaymentEvent,
    MarketRfq,
    MarketSettings,
    Organization,
    Product,
    SupplierProfile,
    User,
)
from app.market import money
from app.market.payments import MarketEvent, MarketPayments

log = logging.getLogger(__name__)

PAYMENT_WINDOW = timedelta(days=2)
OPEN_FOR_REFUND = ("paid", "accepted", "shipped", "disputed")


def now() -> datetime:
    return datetime.now(UTC)


def unavailable(e: ProviderUnavailable) -> AppError:
    log.warning("marketplace payment call failed", extra={"detail": e.message})
    return AppError(
        502,
        "payment_provider_unavailable",
        "The payment provider could not be reached. No money moved; try again shortly.",
    )


# ---------------------------------------------------------------- settings and suppliers
def settings_row(db: Session, *, lock: bool = False) -> MarketSettings:
    row = db.get(MarketSettings, True, with_for_update=lock)
    if row is None:  # pragma: no cover - the migration inserts it
        row = MarketSettings(
            id=True,
            commission_bps=300,
            fee_gst_bps=1800,
            gst_tcs_bps=50,
            income_tax_tds_bps=10,
            auto_release_days=7,
        )
        db.add(row)
        db.flush()
    return row


def rates(s: MarketSettings) -> money.Rates:
    return money.Rates(s.commission_bps, s.fee_gst_bps, s.gst_tcs_bps, s.income_tax_tds_bps)


def approved_supplier(db: Session, supplier_id: uuid.UUID) -> SupplierProfile:
    """The supplier may take new business: approved, and its account not suspended."""
    row = db.execute(
        select(SupplierProfile, Organization.status)
        .join(Organization, Organization.id == SupplierProfile.organization_id)
        .where(SupplierProfile.organization_id == supplier_id, Organization.kind == "supplier")
    ).first()
    if row is None or row[0].status != "approved" or row[1] != "active":
        raise AppError(
            409, "supplier_not_approved", "This supplier is not approved to sell right now"
        )
    return row[0]


def require_own_approval(db: Session, supplier_id: uuid.UUID) -> SupplierProfile:
    prof = db.get(SupplierProfile, supplier_id)
    if prof is None or prof.status != "approved":
        raise AppError(
            409,
            "supplier_not_approved",
            "Your supplier account is waiting for approval by Tanish Solar Design",
        )
    return prof


# ---------------------------------------------------------------- products
@dataclass(frozen=True)
class ProductLabel:
    description: str
    manufacturer: str | None
    model: str
    hsn_code: str | None
    category_id: uuid.UUID


def product_labels(db: Session, ids: set[uuid.UUID]) -> dict[uuid.UUID, ProductLabel]:
    if not ids:
        return {}
    out: dict[uuid.UUID, ProductLabel] = {}
    for p, m in db.execute(
        select(Product, Manufacturer)
        .outerjoin(Manufacturer, Manufacturer.id == Product.manufacturer_id)
        .where(Product.id.in_(ids))
    ):
        maker = m.name if m else None
        out[p.id] = ProductLabel(
            description=(f"{maker} {p.model}" if maker else p.model)[:300],
            manufacturer=maker,
            model=p.model,
            hsn_code=p.hsn_code,
            category_id=p.category_id,
        )
    return out


# ---------------------------------------------------------------- creating orders
@dataclass(frozen=True)
class NewLine:
    product_id: uuid.UUID
    quantity: Decimal
    unit_price: Decimal
    gst_rate_bps: int
    listing_id: uuid.UUID | None = None


@dataclass(frozen=True)
class Delivery:
    address: str
    contact_name: str
    contact_phone: str
    note: str | None


def create_order(
    db: Session,
    payments: MarketPayments,
    *,
    buyer_id: uuid.UUID,
    supplier_id: uuid.UUID,
    actor: User,
    lines: list[NewLine],
    delivery: Delivery,
    return_base: str,
    proposal_id: uuid.UUID | None = None,
) -> MarketOrder:
    """Fix the amounts, store the order and open a payment link. The caller commits."""
    if not lines:
        raise AppError(422, "no_lines", "An order needs at least one line")
    approved_supplier(db, supplier_id)
    s = settings_row(db)
    r = rates(s)
    amounts = money.order_amounts(
        [money.LineIn(x.quantity, x.unit_price, x.gst_rate_bps) for x in lines], r
    )
    order = MarketOrder(
        buyer_id=buyer_id,
        supplier_id=supplier_id,
        proposal_id=proposal_id,
        delivery_address=delivery.address,
        contact_name=delivery.contact_name,
        contact_phone=delivery.contact_phone,
        buyer_note=delivery.note,
        commission_bps=r.commission_bps,
        fee_gst_bps=r.fee_gst_bps,
        gst_tcs_bps=r.gst_tcs_bps,
        income_tax_tds_bps=r.income_tax_tds_bps,
        goods_amount=amounts.goods_amount,
        goods_gst=amounts.goods_gst,
        fee_amount=amounts.fee_amount,
        fee_gst=amounts.fee_gst,
        total_amount=amounts.total_amount,
        tcs_amount=amounts.tcs_amount,
        tds_amount=amounts.tds_amount,
        payout_amount=amounts.payout_amount,
        provider=payments.name,
        payment_expires_at=now() + PAYMENT_WINDOW,
        created_by=actor.id,
    )
    db.add(order)
    db.flush()
    db.refresh(order, ["number"])
    labels = product_labels(db, {x.product_id for x in lines})
    for i, (x, a) in enumerate(zip(lines, amounts.lines, strict=True), start=1):
        lab = labels.get(x.product_id)
        if lab is None:
            raise AppError(422, "product_not_found", "A product on this order no longer exists")
        db.add(
            MarketOrderLine(
                order_id=order.id,
                line_no=i,
                product_id=x.product_id,
                description=lab.description,
                hsn_code=lab.hsn_code,
                listing_id=x.listing_id,
                quantity=x.quantity,
                unit_price=x.unit_price,
                gst_rate_bps=x.gst_rate_bps,
                goods_amount=a.goods_amount,
                goods_gst=a.goods_gst,
                fee_amount=a.fee_amount,
            )
        )
    db.flush()
    try:
        link = payments.create_link(
            order_id=order.id,
            number=order.number,
            amount=order.total_amount,
            customer_name=delivery.contact_name,
            customer_email=actor.email,
            expires_at=order.payment_expires_at,
            return_url=f"{return_base.rstrip('/')}/app/market/orders/{order.id}",
        )
    except ProviderUnavailable as e:
        raise unavailable(e) from e
    order.payment_link_id = link.link_id
    order.payment_url = link.url
    record(
        db,
        action="market.order_created",
        resource_type="market_order",
        resource_id=order.id,
        organization_id=buyer_id,
        actor_user_id=actor.id,
        metadata={"number": order.number, "lines": len(lines)},
    )
    return order


# ---------------------------------------------------------------- loading
def lock_order(db: Session, order_id: uuid.UUID) -> MarketOrder | None:
    return db.get(MarketOrder, order_id, with_for_update=True)


def event(
    db: Session,
    order: MarketOrder,
    action: str,
    actor: uuid.UUID | None,
    org: uuid.UUID | None,
    **meta: object,
) -> None:
    record(
        db,
        action=action,
        resource_type="market_order",
        resource_id=order.id,
        organization_id=org,
        actor_user_id=actor,
        metadata={"number": order.number, **meta},
        acting_as_platform=org is None and actor is not None,
    )


def need(order: MarketOrder, *states: str) -> None:
    if order.status not in states:
        raise AppError(409, "order_state", f"This order is {order.status.replace('_', ' ')}")


# ---------------------------------------------------------------- refunds and settlement
def refund(
    db: Session,
    payments: MarketPayments,
    order: MarketOrder,
    *,
    actor: uuid.UUID | None,
    org: uuid.UUID | None,
    reason: str,
) -> None:
    """Return the whole payment to the company. Only before any money went to the supplier."""
    if order.payment_id is None or order.transfer_id is not None:
        raise AppError(409, "order_state", "This order cannot be refunded")
    if order.refund_id is None:
        try:
            order.refund_id = payments.refund(
                payment_id=order.payment_id, amount=order.total_amount, order_id=order.id
            )
        except ProviderUnavailable as e:
            raise unavailable(e) from e
    order.status = "refunded"
    order.refunded_at = now()
    order.cancel_reason = reason[:500]
    event(db, order, "market.order_refunded", actor, org, reason=reason[:200])


def settle(
    db: Session, payments: MarketPayments, order: MarketOrder, *, actor: uuid.UUID | None
) -> bool:
    """Pay the supplier for a delivered order. A failure is kept on the order and retried by
    the daily sweep or the platform owner; the order stays 'delivered' until it works."""
    if order.status != "delivered" or order.payment_id is None:
        return False
    prof = db.get(SupplierProfile, order.supplier_id)
    account = prof.payout_account_id if prof else None
    if not account:
        order.settle_error = "The supplier has no payout account yet"
        return False
    try:
        order.transfer_id = payments.transfer(
            payment_id=order.payment_id,
            account_id=account,
            amount=order.payout_amount,
            order_id=order.id,
        )
    except ProviderUnavailable as e:
        order.settle_error = e.message[:500]
        event(db, order, "market.order_settle_failed", actor, None)
        return False
    order.status = "settled"
    order.settled_at = now()
    order.settle_error = None
    event(db, order, "market.order_settled", actor, order.supplier_id)
    return True


def mark_delivered(
    db: Session,
    payments: MarketPayments,
    order: MarketOrder,
    *,
    actor: uuid.UUID | None,
    org: uuid.UUID | None,
    auto: bool = False,
) -> None:
    order.status = "delivered"
    order.delivered_at = now()
    event(db, order, "market.order_delivered", actor, org, automatic=auto)
    db.flush()
    settle(db, payments, order, actor=actor)


# ---------------------------------------------------------------- webhooks
@dataclass
class WebhookResult:
    status: str  # processed, ignored, duplicate
    event_id: str
    detail: str | None = None


def receive(
    db: Session, payments: MarketPayments, headers: dict[str, str], body: bytes
) -> WebhookResult:
    """Verify, store once, then process. Safe to call again for the same delivery."""
    ev = payments.verify_webhook(headers, body, now())
    digest = hashlib.sha256(body).hexdigest()
    db.execute(
        insert(MarketPaymentEvent)
        .values(
            provider=payments.name,
            provider_event_id=ev.event_id,
            event_type=ev.type,
            payload=ev.payload,
            payload_sha256=digest,
            signed_at=ev.signed_at,
        )
        .on_conflict_do_nothing(index_elements=["provider", "provider_event_id"])
    )
    db.commit()
    row = db.scalars(
        select(MarketPaymentEvent)
        .where(
            MarketPaymentEvent.provider == payments.name,
            MarketPaymentEvent.provider_event_id == ev.event_id,
        )
        .with_for_update()
    ).one()
    if row.payload_sha256 != digest:
        db.rollback()
        raise AppError(400, "event_id_reused", "This event id was already used for another body")
    if row.outcome in ("processed", "ignored"):
        db.rollback()
        return WebhookResult("duplicate", ev.event_id)
    try:
        outcome, detail, order_id = _apply(db, payments, ev)
    except AppError as e:
        db.rollback()
        _mark(db, payments.name, ev.event_id, "failed", e.message)
        raise
    except Exception as e:
        db.rollback()
        log.exception("marketplace payment event failed", extra={"event_id": ev.event_id})
        _mark(db, payments.name, ev.event_id, "failed", type(e).__name__)
        raise
    row.outcome, row.error, row.order_id = outcome, detail, order_id
    row.processed_at = now()
    db.commit()
    return WebhookResult(outcome, ev.event_id, detail)


def _mark(db: Session, provider: str, event_id: str, outcome: str, err: str) -> None:
    row = db.scalars(
        select(MarketPaymentEvent).where(
            MarketPaymentEvent.provider == provider,
            MarketPaymentEvent.provider_event_id == event_id,
        )
    ).one()
    row.outcome, row.error, row.processed_at = outcome, err[:500], now()
    db.commit()


def _order_for(db: Session, ev: MarketEvent) -> MarketOrder | None:
    if ev.order_ref:
        try:
            oid = uuid.UUID(ev.order_ref)
        except ValueError:
            return None
        return lock_order(db, oid)
    if ev.link_id:
        return db.scalars(
            select(MarketOrder).where(MarketOrder.payment_link_id == ev.link_id).with_for_update()
        ).first()
    return None


def _apply(
    db: Session, payments: MarketPayments, ev: MarketEvent
) -> tuple[str, str | None, uuid.UUID | None]:
    if ev.type not in ("payment.paid", "payment.expired"):
        return "ignored", "not a marketplace event", None
    order = _order_for(db, ev)
    if order is None:
        return "ignored", "no matching order", None
    if ev.type == "payment.expired":
        if order.status == "awaiting_payment":
            order.status = "cancelled"
            order.cancelled_at = now()
            order.cancel_reason = "The payment link expired"
            event(db, order, "market.order_cancelled", None, order.buyer_id, reason="expired")
            return "processed", None, order.id
        return "ignored", f"order is {order.status}", order.id

    if not ev.payment_id or ev.amount is None:
        raise AppError(422, "payment_details_missing", "Event has no payment id or amount")
    if order.payment_id is not None:
        if order.payment_id == ev.payment_id:
            return "ignored", "payment already recorded", order.id
        # A second, different payment for the same order: give it straight back.
        try:
            payments.refund(payment_id=ev.payment_id, amount=ev.amount, order_id=order.id)
        except ProviderUnavailable as e:
            raise unavailable(e) from e
        return "processed", "duplicate payment refunded", order.id
    if ev.amount != order.total_amount or (ev.currency_code or "INR") != order.currency_code:
        raise AppError(
            422, "amount_mismatch", f"Paid {ev.amount} but the order is {order.total_amount}"
        )
    order.payment_id = ev.payment_id
    order.paid_at = now()
    if order.status == "cancelled":
        db.flush()
        refund(db, payments, order, actor=None, org=order.buyer_id, reason="Paid after cancelling")
        return "processed", "paid after cancelling; refunded", order.id
    order.status = "paid"
    event(db, order, "market.order_paid", None, order.buyer_id)
    return "processed", None, order.id


# ---------------------------------------------------------------- daily sweep
def sweep(db: Session, payments: MarketPayments, at: datetime | None = None) -> dict[str, int]:
    """Expire unpaid orders, close RFQs past their deadline, release shipped orders the company
    did not confirm within auto_release_days, and retry failed payouts."""
    at = at or now()
    s = settings_row(db)
    out = {"orders_expired": 0, "rfqs_closed": 0, "orders_released": 0, "payouts_retried": 0}
    for o in db.scalars(
        select(MarketOrder)
        .where(MarketOrder.status == "awaiting_payment", MarketOrder.payment_expires_at < at)
        .with_for_update(skip_locked=True)
    ).all():
        if o.payment_link_id:
            try:
                payments.cancel_link(o.payment_link_id)
            except ProviderUnavailable:
                continue  # try again tomorrow; the link may still be payable
        o.status = "cancelled"
        o.cancelled_at = at
        o.cancel_reason = "Not paid in time"
        event(db, o, "market.order_cancelled", None, o.buyer_id, reason="expired")
        out["orders_expired"] += 1
    db.commit()
    for rfq in db.scalars(
        select(MarketRfq)
        .where(MarketRfq.status == "open", MarketRfq.closes_at < at)
        .with_for_update(skip_locked=True)
    ).all():
        rfq.status = "closed"
        out["rfqs_closed"] += 1
    db.commit()
    cutoff = at - timedelta(days=s.auto_release_days)
    for o in db.scalars(
        select(MarketOrder)
        .where(MarketOrder.status == "shipped", MarketOrder.shipped_at < cutoff)
        .with_for_update(skip_locked=True)
    ).all():
        mark_delivered(db, payments, o, actor=None, org=o.buyer_id, auto=True)
        db.commit()
        out["orders_released"] += 1
    for o in db.scalars(
        select(MarketOrder)
        .where(MarketOrder.status == "delivered")
        .with_for_update(skip_locked=True)
    ).all():
        settle(db, payments, o, actor=None)
        db.commit()
        out["payouts_retried"] += 1
    return out
