"""Build the three order views and the shared product references."""

from __future__ import annotations

import uuid
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import MarketOrder, MarketOrderLine, Organization, SupplierProfile
from app.market import money
from app.market.schemas import (
    BuyerOrderLineOut,
    BuyerOrderOut,
    OrderParty,
    PlatformOrderLineOut,
    PlatformOrderOut,
    ProductRef,
    SupplierOrderLineOut,
    SupplierOrderOut,
    Timeline,
)
from app.market.service import ProductLabel


def product_ref(pid: uuid.UUID, lab: ProductLabel | None) -> ProductRef:
    if lab is None:
        return ProductRef(
            id=pid, description="Unknown product", manufacturer=None, model="", hsn_code=None
        )
    return ProductRef(
        id=pid,
        description=lab.description,
        manufacturer=lab.manufacturer,
        model=lab.model,
        hsn_code=lab.hsn_code,
    )


def org_names(db: Session, ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, str]:
    ids = set(ids)
    if not ids:
        return {}
    rows = db.execute(select(Organization.id, Organization.name).where(Organization.id.in_(ids)))
    return {i: n for i, n in rows}


def lines_of(db: Session, order_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[MarketOrderLine]]:
    out: dict[uuid.UUID, list[MarketOrderLine]] = {i: [] for i in order_ids}
    if order_ids:
        for ln in db.scalars(
            select(MarketOrderLine)
            .where(MarketOrderLine.order_id.in_(order_ids))
            .order_by(MarketOrderLine.order_id, MarketOrderLine.line_no)
        ):
            out[ln.order_id].append(ln)
    return out


def _base(o: MarketOrder) -> dict[str, object]:
    return {
        "id": o.id,
        "number": o.number,
        "status": o.status,
        "currency_code": o.currency_code,
        "delivery_address": o.delivery_address,
        "contact_name": o.contact_name,
        "contact_phone": o.contact_phone,
        "buyer_note": o.buyer_note,
        "shipment_note": o.shipment_note,
        "dispute_note": o.dispute_note,
        "cancel_reason": o.cancel_reason,
        "from_rfq": o.proposal_id is not None,
        "timeline": Timeline(
            created_at=o.created_at,
            paid_at=o.paid_at,
            accepted_at=o.accepted_at,
            shipped_at=o.shipped_at,
            disputed_at=o.disputed_at,
            delivered_at=o.delivered_at,
            settled_at=o.settled_at,
            refunded_at=o.refunded_at,
            cancelled_at=o.cancelled_at,
        ),
    }


def buyer_order(
    o: MarketOrder, lines: list[MarketOrderLine], names: dict[uuid.UUID, str], *, test_mode: bool
) -> BuyerOrderOut:
    waiting = o.status == "awaiting_payment"
    return BuyerOrderOut(
        **_base(o),
        supplier=OrderParty(id=o.supplier_id, name=names.get(o.supplier_id, "Supplier")),
        lines=[
            BuyerOrderLineOut(
                line_no=ln.line_no,
                product_id=ln.product_id,
                description=ln.description,
                hsn_code=ln.hsn_code,
                quantity=ln.quantity,
                price=money.buyer_unit_price(ln.unit_price, o.commission_bps),
                gst_rate_bps=ln.gst_rate_bps,
                amount=ln.goods_amount + ln.fee_amount,
            )
            for ln in lines
        ],
        subtotal=o.goods_amount + o.fee_amount,
        gst=o.goods_gst + o.fee_gst,
        total=o.total_amount,
        payment_url=o.payment_url if waiting else None,
        payment_expires_at=o.payment_expires_at if waiting else None,
        test_mode=test_mode and waiting,
    )


def supplier_order(
    o: MarketOrder,
    lines: list[MarketOrderLine],
    names: dict[uuid.UUID, str],
    profile: SupplierProfile | None,
) -> SupplierOrderOut:
    note = None
    if o.status == "delivered":
        note = (
            "Add your payout account with Tanish Solar Design to receive this payment"
            if profile is None or not profile.payout_account_id
            else "Payout is being sent"
        )
    return SupplierOrderOut(
        **_base(o),
        buyer=OrderParty(id=o.buyer_id, name=names.get(o.buyer_id, "Company")),
        lines=[
            SupplierOrderLineOut(
                line_no=ln.line_no,
                product_id=ln.product_id,
                description=ln.description,
                hsn_code=ln.hsn_code,
                quantity=ln.quantity,
                unit_price=ln.unit_price,
                gst_rate_bps=ln.gst_rate_bps,
                goods_amount=ln.goods_amount,
                goods_gst=ln.goods_gst,
            )
            for ln in lines
        ],
        goods_amount=o.goods_amount,
        goods_gst=o.goods_gst,
        tcs_amount=o.tcs_amount,
        tds_amount=o.tds_amount,
        payout_amount=o.payout_amount,
        payout_note=note,
    )


def platform_order(
    o: MarketOrder, lines: list[MarketOrderLine], names: dict[uuid.UUID, str]
) -> PlatformOrderOut:
    return PlatformOrderOut(
        **_base(o),
        buyer=OrderParty(id=o.buyer_id, name=names.get(o.buyer_id, "Company")),
        supplier=OrderParty(id=o.supplier_id, name=names.get(o.supplier_id, "Supplier")),
        lines=[
            PlatformOrderLineOut(
                line_no=ln.line_no,
                product_id=ln.product_id,
                description=ln.description,
                hsn_code=ln.hsn_code,
                quantity=ln.quantity,
                unit_price=ln.unit_price,
                gst_rate_bps=ln.gst_rate_bps,
                goods_amount=ln.goods_amount,
                goods_gst=ln.goods_gst,
                fee_amount=ln.fee_amount,
            )
            for ln in lines
        ],
        commission_bps=o.commission_bps,
        fee_gst_bps=o.fee_gst_bps,
        gst_tcs_bps=o.gst_tcs_bps,
        income_tax_tds_bps=o.income_tax_tds_bps,
        goods_amount=o.goods_amount,
        goods_gst=o.goods_gst,
        fee_amount=o.fee_amount,
        fee_gst=o.fee_gst,
        total_amount=o.total_amount,
        tcs_amount=o.tcs_amount,
        tds_amount=o.tds_amount,
        payout_amount=o.payout_amount,
        provider=o.provider,
        payment_id=o.payment_id,
        transfer_id=o.transfer_id,
        refund_id=o.refund_id,
        settle_error=o.settle_error,
    )
