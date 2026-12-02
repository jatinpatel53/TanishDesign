"""The platform owner's marketplace controls. Everyone else gets 404 (AdminDep)."""

from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from sqlalchemy import Select, func, select

from app.api.errors import AppError
from app.audit import record
from app.auth.deps import DbDep
from app.billing.platform import AdminDep
from app.db.models import (
    MarketListing,
    MarketOrder,
    MarketRfq,
    Organization,
    SupplierProfile,
)
from app.market import service
from app.market.payments import get_market_payments
from app.market.schemas import (
    MarketSettingsIn,
    MarketSettingsOut,
    MarketSummaryOut,
    PayoutAccountIn,
    PlatformOrderOut,
    PlatformSupplierOut,
    ReasonIn,
    ReviewIn,
)
from app.market.views import lines_of, org_names, platform_order

router = APIRouter(prefix="/api/v1/platform/market", tags=["platform: marketplace"])
HELD = ("paid", "accepted", "shipped", "disputed", "delivered")
SOLD = (*HELD, "settled")


# ---------------------------------------------------------------- summary and settings
@router.get("/summary")
def summary(admin: AdminDep, db: DbDep) -> MarketSummaryOut:
    def n(stmt: Select[int]) -> int:
        return int(db.scalar(stmt) or 0)

    by_status = {
        s: c
        for s, c in db.execute(
            select(MarketOrder.status, func.count()).group_by(MarketOrder.status)
        )
    }
    since = service.now() - timedelta(days=30)
    recent = select(
        func.coalesce(func.sum(MarketOrder.total_amount), 0),
        func.coalesce(func.sum(MarketOrder.fee_amount), 0),
        func.coalesce(func.sum(MarketOrder.fee_gst), 0),
        func.coalesce(func.sum(MarketOrder.tcs_amount + MarketOrder.tds_amount), 0),
    ).where(MarketOrder.status.in_(SOLD), MarketOrder.paid_at > since)
    sales, margin, fee_gst, withheld = db.execute(recent).one()
    held = db.scalar(
        select(func.coalesce(func.sum(MarketOrder.payout_amount), 0)).where(
            MarketOrder.status.in_(HELD)
        )
    )
    return MarketSummaryOut(
        suppliers_pending=n(
            select(func.count())
            .select_from(SupplierProfile)
            .where(SupplierProfile.status == "pending")
        ),
        suppliers_approved=n(
            select(func.count())
            .select_from(SupplierProfile)
            .where(SupplierProfile.status == "approved")
        ),
        active_listings=n(
            select(func.count()).select_from(MarketListing).where(MarketListing.status == "active")
        ),
        open_rfqs=n(select(func.count()).select_from(MarketRfq).where(MarketRfq.status == "open")),
        orders_by_status={str(k): int(v) for k, v in by_status.items()},
        sales_30d=Decimal(sales),
        margin_30d=Decimal(margin),
        fee_gst_30d=Decimal(fee_gst),
        withheld_30d=Decimal(withheld),
        held_for_suppliers=Decimal(held or 0),
        payouts_failing=n(
            select(func.count())
            .select_from(MarketOrder)
            .where(MarketOrder.status == "delivered", MarketOrder.settle_error.is_not(None))
        ),
    )


def _settings_out(db: DbDep) -> MarketSettingsOut:
    s = service.settings_row(db)
    return MarketSettingsOut(
        commission_bps=s.commission_bps,
        fee_gst_bps=s.fee_gst_bps,
        gst_tcs_bps=s.gst_tcs_bps,
        income_tax_tds_bps=s.income_tax_tds_bps,
        auto_release_days=s.auto_release_days,
        updated_at=s.updated_at,
    )


@router.get("/settings")
def get_settings(admin: AdminDep, db: DbDep) -> MarketSettingsOut:
    return _settings_out(db)


@router.put("/settings")
def put_settings(body: MarketSettingsIn, admin: AdminDep, db: DbDep) -> MarketSettingsOut:
    """New rates apply to orders made from now on; existing orders keep theirs."""
    s = service.settings_row(db, lock=True)
    before = {k: getattr(s, k) for k in body.model_dump()}
    for k, v in body.model_dump().items():
        setattr(s, k, v)
    s.updated_by = admin.user.id
    record(
        db,
        action="market.settings_updated",
        resource_type="market_settings",
        resource_id=None,
        organization_id=None,
        actor_user_id=admin.user.id,
        metadata={"before": before, "after": body.model_dump()},
    )
    db.commit()
    db.refresh(s)
    return _settings_out(db)


# ---------------------------------------------------------------- suppliers
def _supplier_rows(
    db: DbDep, org_id: uuid.UUID | None = None, st: str | None = None
) -> list[PlatformSupplierOut]:
    listings = (
        select(MarketListing.supplier_id, func.count().label("n"))
        .where(MarketListing.status == "active")
        .group_by(MarketListing.supplier_id)
        .subquery()
    )
    orders = (
        select(MarketOrder.supplier_id, func.count().label("n"))
        .where(MarketOrder.payment_id.is_not(None))
        .group_by(MarketOrder.supplier_id)
        .subquery()
    )
    stmt = (
        select(SupplierProfile, Organization.name, Organization.status, listings.c.n, orders.c.n)
        .join(Organization, Organization.id == SupplierProfile.organization_id)
        .outerjoin(listings, listings.c.supplier_id == SupplierProfile.organization_id)
        .outerjoin(orders, orders.c.supplier_id == SupplierProfile.organization_id)
    )
    if org_id is not None:
        stmt = stmt.where(SupplierProfile.organization_id == org_id)
    if st:
        stmt = stmt.where(SupplierProfile.status == st)
    rows = db.execute(stmt.order_by(SupplierProfile.created_at.desc()).limit(500)).all()
    return [
        PlatformSupplierOut(
            organization_id=p.organization_id,
            name=name,
            account_status=acct,
            legal_name=p.legal_name,
            gstin=p.gstin,
            contact_email=p.contact_email,
            contact_phone=p.contact_phone,
            address=p.address,
            about=p.about,
            status=p.status,
            review_note=p.review_note,
            reviewed_at=p.reviewed_at,
            payout_account_id=p.payout_account_id,
            listings=nl or 0,
            orders=no or 0,
            created_at=p.created_at,
        )
        for p, name, acct, nl, no in rows
    ]


@router.get("/suppliers")
def list_suppliers(
    admin: AdminDep,
    db: DbDep,
    status_: Annotated[
        Literal["pending", "approved", "rejected", "suspended"] | None, Query(alias="status")
    ] = None,
) -> list[PlatformSupplierOut]:
    return _supplier_rows(db, st=status_)


def _one(db: DbDep, org_id: uuid.UUID) -> PlatformSupplierOut:
    rows = _supplier_rows(db, org_id)
    if not rows:
        raise AppError(404, "not_found", "Supplier not found")
    return rows[0]


@router.patch("/suppliers/{org_id}")
def review_supplier(
    org_id: uuid.UUID, body: ReviewIn, admin: AdminDep, db: DbDep
) -> PlatformSupplierOut:
    p = db.get(SupplierProfile, org_id, with_for_update=True)
    if p is None:
        raise AppError(404, "not_found", "Supplier not found")
    if body.status in ("rejected", "suspended") and not (body.note or "").strip():
        raise AppError(422, "note_required", "Say why, so the supplier knows what to fix")
    before = p.status
    p.status = body.status
    p.review_note = (body.note or "").strip() or None
    p.reviewed_by = admin.user.id
    p.reviewed_at = service.now()
    record(
        db,
        action="market.supplier_reviewed",
        resource_type="supplier_profile",
        resource_id=org_id,
        organization_id=org_id,
        actor_user_id=admin.user.id,
        metadata={"from": before, "to": body.status},
        acting_as_platform=True,
    )
    db.commit()
    return _one(db, org_id)


@router.put("/suppliers/{org_id}/payout-account")
def set_payout_account(
    org_id: uuid.UUID, body: PayoutAccountIn, admin: AdminDep, db: DbDep
) -> PlatformSupplierOut:
    """The Razorpay Route linked account (acc_...) made for this supplier in the Razorpay
    dashboard. Bank details stay with Razorpay."""
    p = db.get(SupplierProfile, org_id, with_for_update=True)
    if p is None:
        raise AppError(404, "not_found", "Supplier not found")
    p.payout_account_id = body.account_id
    record(
        db,
        action="market.payout_account_set",
        resource_type="supplier_profile",
        resource_id=org_id,
        organization_id=org_id,
        actor_user_id=admin.user.id,
        metadata={"set": body.account_id is not None},
        acting_as_platform=True,
    )
    db.commit()
    return _one(db, org_id)


# ---------------------------------------------------------------- orders
def _out(db: DbDep, orders: list[MarketOrder]) -> list[PlatformOrderOut]:
    lines = lines_of(db, [o.id for o in orders])
    names = org_names(db, {o.buyer_id for o in orders} | {o.supplier_id for o in orders})
    return [platform_order(o, lines[o.id], names) for o in orders]


@router.get("/orders")
def list_orders(
    admin: AdminDep,
    db: DbDep,
    status_: Annotated[str | None, Query(alias="status", max_length=30)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> list[PlatformOrderOut]:
    stmt = select(MarketOrder)
    if status_:
        stmt = stmt.where(MarketOrder.status == status_)
    return _out(db, list(db.scalars(stmt.order_by(MarketOrder.created_at.desc()).limit(limit))))


def _order(db: DbDep, order_id: uuid.UUID) -> MarketOrder:
    o = service.lock_order(db, order_id)
    if o is None:
        raise AppError(404, "not_found", "Order not found")
    return o


@router.post("/orders/{order_id}/refund")
def refund_order(
    order_id: uuid.UUID, body: ReasonIn, admin: AdminDep, db: DbDep
) -> PlatformOrderOut:
    """Give the company all its money back, for example after a dispute. Only possible before
    the supplier was paid."""
    o = _order(db, order_id)
    service.need(o, *service.OPEN_FOR_REFUND, "delivered")
    service.refund(
        db, get_market_payments(), o, actor=admin.user.id, org=None, reason=body.reason.strip()
    )
    db.commit()
    db.refresh(o)
    return _out(db, [o])[0]


@router.post("/orders/{order_id}/release")
def release_order(order_id: uuid.UUID, admin: AdminDep, db: DbDep) -> PlatformOrderOut:
    """Pay the supplier: closes a dispute in the supplier's favour, or retries a failed payout."""
    o = _order(db, order_id)
    payments = get_market_payments()
    if o.status == "disputed":
        service.mark_delivered(db, payments, o, actor=admin.user.id, org=None)
    elif o.status == "delivered":
        service.settle(db, payments, o, actor=admin.user.id)
    else:
        service.need(o, "disputed", "delivered")
    db.commit()
    db.refresh(o)
    return _out(db, [o])[0]
