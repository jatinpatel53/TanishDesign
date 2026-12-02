"""The company's side of the marketplace: browse, order and pay, RFQs, delivery.

Companies see one price per unit: the supplier's price plus the platform margin. The supplier's
own price, the margin and the payout are never part of these responses."""

from __future__ import annotations

import json
import uuid
from datetime import date, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request, status
from sqlalchemy import Select, func, or_, select

from app.api.errors import AppError
from app.api.schemas import StrictIn
from app.audit import record
from app.auth.deps import DbDep, SettingsDep
from app.billing.providers import ProviderUnavailable, WebhookRejected
from app.catalogue.visibility import VISIBLE_GLOBAL, like_pattern
from app.db.models import (
    Manufacturer,
    MarketListing,
    MarketOrder,
    MarketProposal,
    MarketProposalLine,
    MarketRfq,
    MarketRfqInvite,
    MarketRfqLine,
    Organization,
    Product,
    SupplierProfile,
)
from app.market import money, service
from app.market.deps import BuyerDep, ReceiverDep
from app.market.payments import TestMarketPayments, get_market_payments
from app.market.schemas import (
    BuyerListingOut,
    BuyerOrderOut,
    BuyerProposalLineOut,
    BuyerProposalOut,
    BuyerRfqDetailOut,
    BuyerRfqOut,
    DeliveryIn,
    DirectoryOut,
    DisputeIn,
    ListingPageOut,
    OrderIn,
    ProductRef,
    ReasonIn,
    RfqIn,
    SupplierRef,
)
from app.market.supplier_router import rfq_lines_out, search_products_in
from app.market.views import buyer_order, lines_of, org_names, product_ref
from app.tenancy.context import TenantContext, TenantDep

router = APIRouter(prefix="/api/v1/market", tags=["marketplace"])
MAX_WEBHOOK_BYTES = 256 * 1024


def _selling() -> Select[uuid.UUID]:
    """Suppliers that may take new business: approved profile, active account."""
    return (
        select(SupplierProfile.organization_id)
        .join(Organization, Organization.id == SupplierProfile.organization_id)
        .where(
            SupplierProfile.status == "approved",
            Organization.status == "active",
            Organization.kind == "supplier",
        )
    )


def _test_mode(settings: SettingsDep) -> bool:
    return (
        isinstance(get_market_payments(), TestMarketPayments) and settings.app_env != "production"
    )


# ---------------------------------------------------------------- browse
@router.get("/listings")
def browse(
    tenant: TenantDep,
    db: DbDep,
    q: Annotated[str | None, Query(max_length=100)] = None,
    product_id: uuid.UUID | None = None,
    supplier_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
) -> ListingPageOut:
    s = service.settings_row(db)
    stmt = (
        select(MarketListing, Organization.name)
        .join(Organization, Organization.id == MarketListing.supplier_id)
        .join(Product, Product.id == MarketListing.product_id)
        .outerjoin(Manufacturer, Manufacturer.id == Product.manufacturer_id)
        .where(
            MarketListing.status == "active",
            MarketListing.supplier_id.in_(_selling()),
            Product.owner_organization_id.is_(None),
            Product.lifecycle_status.in_(VISIBLE_GLOBAL),
        )
    )
    if product_id:
        stmt = stmt.where(MarketListing.product_id == product_id)
    if supplier_id:
        stmt = stmt.where(MarketListing.supplier_id == supplier_id)
    if q:
        pat = like_pattern(q.strip())
        stmt = stmt.where(
            or_(
                Product.model.ilike(pat, escape="\\"),
                Manufacturer.name.ilike(pat, escape="\\"),
                Product.mpn.ilike(pat, escape="\\"),
                Organization.name.ilike(pat, escape="\\"),
            )
        )
    rows = db.execute(
        stmt.order_by(Product.model, MarketListing.unit_price, MarketListing.id)
        .offset(offset)
        .limit(limit + 1)
    ).all()
    page = rows[:limit]
    labels = service.product_labels(db, {x.product_id for x, _ in page})
    return ListingPageOut(
        items=[
            BuyerListingOut(
                id=x.id,
                product=product_ref(x.product_id, labels.get(x.product_id)),
                supplier=SupplierRef(id=x.supplier_id, name=name),
                price=money.buyer_unit_price(x.unit_price, s.commission_bps),
                gst_rate_bps=x.gst_rate_bps,
                min_order_qty=x.min_order_qty,
                stock_qty=x.stock_qty,
                lead_time_days=x.lead_time_days,
                note=x.note,
            )
            for x, name in page
        ],
        next_offset=offset + limit if len(rows) > limit else None,
    )


@router.get("/products")
def search_products(
    tenant: TenantDep,
    db: DbDep,
    q: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> list[ProductRef]:
    """Products a request for quotation can ask for: the released shared catalogue."""
    return search_products_in(db, q, limit)


@router.get("/suppliers")
def directory(tenant: TenantDep, db: DbDep) -> list[DirectoryOut]:
    counts = (
        select(MarketListing.supplier_id, func.count().label("n"))
        .where(MarketListing.status == "active")
        .group_by(MarketListing.supplier_id)
        .subquery()
    )
    rows = db.execute(
        select(Organization.id, Organization.name, SupplierProfile.about, counts.c.n)
        .join(SupplierProfile, SupplierProfile.organization_id == Organization.id)
        .outerjoin(counts, counts.c.supplier_id == Organization.id)
        .where(Organization.id.in_(_selling()))
        .order_by(Organization.name)
        .limit(500)
    ).all()
    return [DirectoryOut(id=i, name=n, about=a, listings=c or 0) for i, n, a, c in rows]


# ---------------------------------------------------------------- orders
def _orders_out(db: DbDep, orders: list[MarketOrder], *, test_mode: bool) -> list[BuyerOrderOut]:
    lines = lines_of(db, [o.id for o in orders])
    names = org_names(db, {o.supplier_id for o in orders})
    return [buyer_order(o, lines[o.id], names, test_mode=test_mode) for o in orders]


def _own_order(
    db: DbDep, tenant: TenantContext, order_id: uuid.UUID, *, lock: bool = True
) -> MarketOrder:
    o = service.lock_order(db, order_id) if lock else db.get(MarketOrder, order_id)
    if o is None or o.buyer_id != tenant.organization_id:
        raise AppError(404, "not_found", "Order not found")
    return o


def _delivery(body: DeliveryIn) -> service.Delivery:
    return service.Delivery(
        address=body.delivery_address,
        contact_name=body.contact_name,
        contact_phone=body.contact_phone,
        note=(body.note or "").strip() or None,
    )


@router.post("/orders", status_code=status.HTTP_201_CREATED)
def place_order(body: OrderIn, tenant: BuyerDep, db: DbDep, settings: SettingsDep) -> BuyerOrderOut:
    """Order listed products from one supplier. Returns the payment link to pay the platform."""
    ids = [x.listing_id for x in body.items]
    if len(set(ids)) != len(ids):
        raise AppError(422, "duplicate_items", "List each product once")
    listings = {
        x.id: x
        for x in db.scalars(
            select(MarketListing).where(
                MarketListing.id.in_(ids),
                MarketListing.supplier_id == body.supplier_id,
                MarketListing.status == "active",
            )
        )
    }
    lines: list[service.NewLine] = []
    for it in body.items:
        x = listings.get(it.listing_id)
        if x is None:
            raise AppError(
                422, "listing_unavailable", "A product is no longer offered by this supplier"
            )
        if it.quantity < x.min_order_qty:
            raise AppError(
                422, "below_minimum", f"The minimum order for a product is {x.min_order_qty}"
            )
        lines.append(service.NewLine(x.product_id, it.quantity, x.unit_price, x.gst_rate_bps, x.id))
    payments = get_market_payments()
    order = service.create_order(
        db,
        payments,
        buyer_id=tenant.organization_id,
        supplier_id=body.supplier_id,
        actor=tenant.auth.user,
        lines=lines,
        delivery=_delivery(body),
        return_base=settings.public_app_url,
    )
    db.commit()
    db.refresh(order)
    return _orders_out(db, [order], test_mode=_test_mode(settings))[0]


@router.get("/orders")
def list_orders(
    tenant: TenantDep,
    db: DbDep,
    settings: SettingsDep,
    status_: Annotated[str | None, Query(alias="status", max_length=30)] = None,
) -> list[BuyerOrderOut]:
    stmt = select(MarketOrder).where(MarketOrder.buyer_id == tenant.organization_id)
    if status_:
        stmt = stmt.where(MarketOrder.status == status_)
    orders = list(db.scalars(stmt.order_by(MarketOrder.created_at.desc()).limit(200)))
    return _orders_out(db, orders, test_mode=_test_mode(settings))


@router.get("/orders/{order_id}")
def get_order(
    order_id: uuid.UUID, tenant: TenantDep, db: DbDep, settings: SettingsDep
) -> BuyerOrderOut:
    o = _own_order(db, tenant, order_id, lock=False)
    return _orders_out(db, [o], test_mode=_test_mode(settings))[0]


def _done(db: DbDep, o: MarketOrder, settings: SettingsDep) -> BuyerOrderOut:
    db.commit()
    db.refresh(o)
    return _orders_out(db, [o], test_mode=_test_mode(settings))[0]


@router.post("/orders/{order_id}/cancel")
def cancel_order(
    order_id: uuid.UUID, body: ReasonIn, tenant: BuyerDep, db: DbDep, settings: SettingsDep
) -> BuyerOrderOut:
    """Before payment: the link stops working. After payment, until the supplier accepts:
    the whole payment is refunded."""
    o = _own_order(db, tenant, order_id)
    payments = get_market_payments()
    reason = body.reason.strip()
    if o.status == "awaiting_payment":
        if o.payment_link_id:
            try:
                payments.cancel_link(o.payment_link_id)
            except ProviderUnavailable as e:
                raise service.unavailable(e) from e
        o.status = "cancelled"
        o.cancelled_at = service.now()
        o.cancel_reason = reason
        service.event(db, o, "market.order_cancelled", tenant.user_id, tenant.organization_id)
    elif o.status == "paid":
        service.refund(
            db, payments, o, actor=tenant.user_id, org=tenant.organization_id, reason=reason
        )
    else:
        raise AppError(
            409,
            "order_state",
            "The supplier has already accepted this order. Report a problem instead.",
        )
    return _done(db, o, settings)


@router.post("/orders/{order_id}/confirm-delivery")
def confirm_delivery(
    order_id: uuid.UUID, tenant: ReceiverDep, db: DbDep, settings: SettingsDep
) -> BuyerOrderOut:
    """Everything arrived: the platform pays the supplier."""
    o = _own_order(db, tenant, order_id)
    service.need(o, "shipped", "disputed")
    service.mark_delivered(
        db, get_market_payments(), o, actor=tenant.user_id, org=tenant.organization_id
    )
    return _done(db, o, settings)


@router.post("/orders/{order_id}/dispute")
def dispute(
    order_id: uuid.UUID, body: DisputeIn, tenant: ReceiverDep, db: DbDep, settings: SettingsDep
) -> BuyerOrderOut:
    """Something is wrong: the money stays with the platform until Tanish Solar Design decides."""
    o = _own_order(db, tenant, order_id)
    service.need(o, "accepted", "shipped")
    o.status = "disputed"
    o.disputed_at = service.now()
    o.dispute_note = body.note.strip()
    service.event(db, o, "market.order_disputed", tenant.user_id, tenant.organization_id)
    return _done(db, o, settings)


class TestPayIn(StrictIn):
    outcome: Literal["paid", "expired"] = "paid"


@router.post("/orders/{order_id}/test-pay")
def test_pay(
    order_id: uuid.UUID, body: TestPayIn, tenant: BuyerDep, db: DbDep, settings: SettingsDep
) -> BuyerOrderOut:
    """Stands in for the hosted payment page with the built-in test provider. Sends a signed
    webhook through the normal path. Never available in production."""
    payments = get_market_payments()
    if not _test_mode(settings) or not isinstance(payments, TestMarketPayments):
        raise AppError(404, "not_found", "Not found")
    o = _own_order(db, tenant, order_id, lock=False)
    if o.status != "awaiting_payment" or not o.payment_link_id:
        raise AppError(409, "order_state", "This order is not waiting for payment")
    link_id = o.payment_link_id
    db.rollback()
    if body.outcome == "paid":
        raw = payments.paid_event(link_id)
    else:
        raw = json.dumps(
            {
                "id": f"tevt_{uuid.uuid4().hex[:20]}",
                "type": "payment.expired",
                "data": {"order_ref": str(order_id), "link_id": link_id},
            }
        ).encode()
    service.receive(db, payments, {"X-TSDC-Signature": payments.sign(raw, service.now())}, raw)
    o2 = _own_order(db, tenant, order_id, lock=False)
    return _orders_out(db, [o2], test_mode=True)[0]


# ---------------------------------------------------------------- RFQs
def _rfq_out(db: DbDep, rfq: MarketRfq) -> BuyerRfqOut:
    invited = db.scalar(
        select(func.count()).select_from(MarketRfqInvite).where(MarketRfqInvite.rfq_id == rfq.id)
    )
    props = db.scalar(
        select(func.count())
        .select_from(MarketProposal)
        .where(MarketProposal.rfq_id == rfq.id, MarketProposal.status != "withdrawn")
    )
    return BuyerRfqOut(
        id=rfq.id,
        number=rfq.number,
        title=rfq.title,
        delivery_location=rfq.delivery_location,
        needed_by=rfq.needed_by,
        closes_at=rfq.closes_at,
        note=rfq.note,
        status=rfq.status,
        invited=invited or 0,
        proposals_count=props or 0,
        created_at=rfq.created_at,
    )


def _own_rfq(
    db: DbDep, tenant: TenantContext, rfq_id: uuid.UUID, *, lock: bool = False
) -> MarketRfq:
    rfq = db.get(MarketRfq, rfq_id, with_for_update=lock)
    if rfq is None or rfq.buyer_id != tenant.organization_id:
        raise AppError(404, "not_found", "Request for quotation not found")
    return rfq


def _proposals_out(db: DbDep, rfq: MarketRfq) -> list[BuyerProposalOut]:
    s = service.settings_row(db)
    r = service.rates(s)
    qty = {
        i: q
        for i, q in db.execute(
            select(MarketRfqLine.id, MarketRfqLine.quantity).where(MarketRfqLine.rfq_id == rfq.id)
        )
    }
    props = list(
        db.scalars(
            select(MarketProposal)
            .where(MarketProposal.rfq_id == rfq.id, MarketProposal.status != "withdrawn")
            .order_by(MarketProposal.updated_at)
        )
    )
    names = org_names(db, {p.supplier_id for p in props})
    orders = {
        pid: oid
        for pid, oid in db.execute(
            select(MarketOrder.proposal_id, MarketOrder.id).where(
                MarketOrder.proposal_id.in_([p.id for p in props])
            )
        )
    }
    out = []
    for p in props:
        lines = list(
            db.scalars(select(MarketProposalLine).where(MarketProposalLine.proposal_id == p.id))
        )
        amounts = money.order_amounts(
            [money.LineIn(qty[x.rfq_line_id], x.unit_price, x.gst_rate_bps) for x in lines], r
        )
        out.append(
            BuyerProposalOut(
                id=p.id,
                supplier=SupplierRef(id=p.supplier_id, name=names.get(p.supplier_id, "Supplier")),
                status=p.status,
                valid_until=p.valid_until,
                lead_time_days=p.lead_time_days,
                note=p.note,
                lines=[
                    BuyerProposalLineOut(
                        rfq_line_id=x.rfq_line_id,
                        price=money.buyer_unit_price(x.unit_price, r.commission_bps),
                        gst_rate_bps=x.gst_rate_bps,
                        amount=a.buyer_amount,
                    )
                    for x, a in zip(lines, amounts.lines, strict=True)
                ],
                subtotal=amounts.buyer_subtotal,
                gst=amounts.buyer_gst,
                total=amounts.total_amount,
                order_id=orders.get(p.id),
                updated_at=p.updated_at,
            )
        )
    return out


def _rfq_detail(db: DbDep, rfq: MarketRfq) -> BuyerRfqDetailOut:
    return BuyerRfqDetailOut(
        **_rfq_out(db, rfq).model_dump(),
        lines=rfq_lines_out(db, rfq.id),
        proposals=_proposals_out(db, rfq),
    )


@router.post("/rfqs", status_code=status.HTTP_201_CREATED)
def create_rfq(body: RfqIn, tenant: BuyerDep, db: DbDep) -> BuyerRfqDetailOut:
    now = service.now()
    if body.closes_at <= now + timedelta(hours=1) or body.closes_at > now + timedelta(days=60):
        raise AppError(
            422, "closes_at_invalid", "Suppliers need between one hour and 60 days to answer"
        )
    if body.needed_by is not None and body.needed_by < date.today():
        raise AppError(422, "needed_by_past", "The date needed must not be in the past")
    pids = [x.product_id for x in body.lines]
    if len(set(pids)) != len(pids):
        raise AppError(422, "duplicate_products", "List each product once")
    found = set(
        db.scalars(
            select(Product.id).where(
                Product.id.in_(pids),
                Product.owner_organization_id.is_(None),
                Product.lifecycle_status.in_(VISIBLE_GLOBAL),
            )
        )
    )
    if found != set(pids):
        raise AppError(
            422, "product_not_listable", "Choose released products from the shared catalogue"
        )
    selling = set(db.scalars(_selling()))
    if body.supplier_ids is None:
        invite = selling
    else:
        invite = set(body.supplier_ids)
        if not invite or not invite <= selling:
            raise AppError(422, "supplier_not_approved", "Invite approved suppliers only")
    if not invite:
        raise AppError(409, "no_suppliers", "No approved suppliers are available yet")
    rfq = MarketRfq(
        buyer_id=tenant.organization_id,
        title=body.title.strip(),
        delivery_location=body.delivery_location.strip(),
        needed_by=body.needed_by,
        closes_at=body.closes_at,
        note=(body.note or "").strip() or None,
        created_by=tenant.user_id,
    )
    db.add(rfq)
    db.flush()
    db.refresh(rfq, ["number"])
    db.add_all(
        MarketRfqLine(
            rfq_id=rfq.id,
            line_no=i,
            product_id=x.product_id,
            quantity=x.quantity,
            note=(x.note or "").strip() or None,
        )
        for i, x in enumerate(body.lines, start=1)
    )
    db.add_all(MarketRfqInvite(rfq_id=rfq.id, supplier_id=sid) for sid in sorted(invite))
    record(
        db,
        action="market.rfq_created",
        resource_type="market_rfq",
        resource_id=rfq.id,
        organization_id=tenant.organization_id,
        actor_user_id=tenant.user_id,
        metadata={"number": rfq.number, "lines": len(body.lines), "invited": len(invite)},
    )
    db.commit()
    db.refresh(rfq)
    return _rfq_detail(db, rfq)


@router.get("/rfqs")
def list_rfqs(tenant: TenantDep, db: DbDep) -> list[BuyerRfqOut]:
    rows = db.scalars(
        select(MarketRfq)
        .where(MarketRfq.buyer_id == tenant.organization_id)
        .order_by(MarketRfq.created_at.desc())
        .limit(200)
    )
    return [_rfq_out(db, r) for r in rows]


@router.get("/rfqs/{rfq_id}")
def get_rfq(rfq_id: uuid.UUID, tenant: TenantDep, db: DbDep) -> BuyerRfqDetailOut:
    return _rfq_detail(db, _own_rfq(db, tenant, rfq_id))


def _end_rfq(db: DbDep, tenant: TenantContext, rfq: MarketRfq, to: str, action: str) -> None:
    finishing = to == "cancelled" or rfq.status == "awarded"
    rfq.status = to
    if finishing:  # the proposals still open did not win
        for p in db.scalars(
            select(MarketProposal)
            .where(MarketProposal.rfq_id == rfq.id, MarketProposal.status == "submitted")
            .with_for_update()
        ):
            p.status = "lost"
    record(
        db,
        action=action,
        resource_type="market_rfq",
        resource_id=rfq.id,
        organization_id=tenant.organization_id,
        actor_user_id=tenant.user_id,
        metadata={"number": rfq.number},
    )
    db.commit()


@router.post("/rfqs/{rfq_id}/close")
def close_rfq(rfq_id: uuid.UUID, tenant: BuyerDep, db: DbDep) -> BuyerRfqDetailOut:
    """Stop taking proposals; the ones received can still be accepted. Closing a request that
    already has an order finishes it: the other open proposals are marked lost."""
    rfq = _own_rfq(db, tenant, rfq_id, lock=True)
    if rfq.status not in ("open", "awarded"):
        raise AppError(409, "rfq_state", f"This request is {rfq.status}")
    _end_rfq(db, tenant, rfq, "closed", "market.rfq_closed")
    return _rfq_detail(db, rfq)


@router.post("/rfqs/{rfq_id}/cancel")
def cancel_rfq(rfq_id: uuid.UUID, tenant: BuyerDep, db: DbDep) -> BuyerRfqDetailOut:
    rfq = _own_rfq(db, tenant, rfq_id, lock=True)
    if rfq.status not in ("open", "closed"):
        raise AppError(409, "rfq_state", f"This request is {rfq.status}")
    _end_rfq(db, tenant, rfq, "cancelled", "market.rfq_cancelled")
    return _rfq_detail(db, rfq)


@router.post("/proposals/{proposal_id}/accept", status_code=status.HTTP_201_CREATED)
def accept_proposal(
    proposal_id: uuid.UUID, body: DeliveryIn, tenant: BuyerDep, db: DbDep, settings: SettingsDep
) -> BuyerOrderOut:
    """Order what this proposal quotes, at its prices. Other proposals stay open, so a company
    can buy different lines from different suppliers."""
    prop = db.get(MarketProposal, proposal_id, with_for_update=True)
    rfq = db.get(MarketRfq, prop.rfq_id, with_for_update=True) if prop else None
    if prop is None or rfq is None or rfq.buyer_id != tenant.organization_id:
        raise AppError(404, "not_found", "Proposal not found")
    if rfq.status == "cancelled":
        raise AppError(409, "rfq_state", "This request was cancelled")
    if prop.status != "submitted":
        raise AppError(409, "proposal_state", f"This proposal is {prop.status}")
    if prop.valid_until < date.today():
        raise AppError(409, "proposal_expired", "This proposal is no longer valid")
    rows = db.execute(
        select(MarketProposalLine, MarketRfqLine)
        .join(MarketRfqLine, MarketRfqLine.id == MarketProposalLine.rfq_line_id)
        .where(MarketProposalLine.proposal_id == prop.id)
        .order_by(MarketRfqLine.line_no)
    ).all()
    lines = [
        service.NewLine(rl.product_id, rl.quantity, pl.unit_price, pl.gst_rate_bps)
        for pl, rl in rows
    ]
    order = service.create_order(
        db,
        get_market_payments(),
        buyer_id=tenant.organization_id,
        supplier_id=prop.supplier_id,
        actor=tenant.auth.user,
        lines=lines,
        delivery=_delivery(body),
        return_base=settings.public_app_url,
        proposal_id=prop.id,
    )
    prop.status = "accepted"
    rfq.status = "awarded"
    record(
        db,
        action="market.proposal_accepted",
        resource_type="market_proposal",
        resource_id=prop.id,
        organization_id=tenant.organization_id,
        actor_user_id=tenant.user_id,
        metadata={"rfq_number": rfq.number, "order_number": order.number},
    )
    db.commit()
    db.refresh(order)
    return _orders_out(db, [order], test_mode=_test_mode(settings))[0]


# ---------------------------------------------------------------- webhook
@router.post("/webhooks/{provider_name}")
async def webhook(provider_name: str, request: Request, db: DbDep) -> dict[str, str]:
    """Called by the payment provider. No session: trust comes only from the signature."""
    payments = get_market_payments()
    if provider_name != payments.name:
        raise AppError(404, "not_found", "Unknown payment provider")
    body = await request.body()
    if len(body) > MAX_WEBHOOK_BYTES:
        raise AppError(413, "payload_too_large", "Event body is too large")
    try:
        res = service.receive(db, payments, dict(request.headers), body)
    except WebhookRejected as e:
        raise AppError(400, e.code, e.message) from e
    return {"status": res.status, "event_id": res.event_id}
