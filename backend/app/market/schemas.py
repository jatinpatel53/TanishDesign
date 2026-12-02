"""Marketplace request and response bodies.

Three views of the same order, so no response can leak the wrong number:
    BuyerOrderOut     company: one price per line (supplier price + margin), subtotal, GST, total
    SupplierOrderOut  supplier: its own prices, GST, withholdings and payout; never the margin
    PlatformOrderOut  platform owner: everything
"""

from __future__ import annotations

import re
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.api.schemas import StrictIn
from app.auth.schemas import RegisterIn

Money = Annotated[Decimal, Field(gt=0, le=Decimal("99999999.99"), decimal_places=2)]
Qty = Annotated[Decimal, Field(gt=0, le=Decimal("9999999"), decimal_places=3)]
GstBps = Annotated[int, Field(ge=0, le=4000)]  # 1800 = 18 %
GSTIN = re.compile(r"^[0-9]{2}[A-Z0-9]{13}$")


def _clean(v: str | None) -> str | None:
    if v is None:
        return None
    v = v.strip()
    return v or None


def _gstin(v: str) -> str:
    v = v.strip().upper()
    if not GSTIN.match(v):
        raise ValueError("GSTIN must be 15 characters: 2 digits, then letters and digits")
    return v


# ---------------------------------------------------------------- supplier account
class SupplierRegisterIn(RegisterIn):
    legal_name: str = Field(min_length=1, max_length=200)
    gstin: str = Field(min_length=15, max_length=15)
    contact_phone: str = Field(min_length=6, max_length=40)
    address: str = Field(min_length=1, max_length=1000)
    about: str | None = Field(default=None, max_length=2000)

    @field_validator("gstin")
    @classmethod
    def _g(cls, v: str) -> str:
        return _gstin(v)

    @field_validator("legal_name", "contact_phone", "address")
    @classmethod
    def _req(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("must not be blank")
        return v


class ProfilePatch(StrictIn):
    legal_name: str | None = Field(default=None, min_length=1, max_length=200)
    gstin: str | None = Field(default=None, min_length=15, max_length=15)
    contact_email: EmailStr | None = None
    contact_phone: str | None = Field(default=None, min_length=6, max_length=40)
    address: str | None = Field(default=None, min_length=1, max_length=1000)
    about: str | None = Field(default=None, max_length=2000)

    @field_validator("gstin")
    @classmethod
    def _g(cls, v: str | None) -> str | None:
        return _gstin(v) if v is not None else None


class ProfileOut(BaseModel):
    organization_id: uuid.UUID
    name: str
    legal_name: str
    gstin: str
    contact_email: str
    contact_phone: str
    address: str
    about: str | None
    status: str
    review_note: str | None
    reviewed_at: datetime | None
    payout_ready: bool
    created_at: datetime


class SupplierSummaryOut(BaseModel):
    profile: ProfileOut
    active_listings: int
    rfqs_to_answer: int
    orders_to_accept: int
    orders_to_ship: int
    paid_out_30d: Decimal


# ---------------------------------------------------------------- products and listings
class ProductRef(BaseModel):
    id: uuid.UUID
    description: str
    manufacturer: str | None
    model: str
    hsn_code: str | None


class ListingIn(StrictIn):
    product_id: uuid.UUID
    unit_price: Money
    gst_rate_bps: GstBps
    min_order_qty: Qty = Decimal(1)
    stock_qty: Annotated[Decimal, Field(ge=0, le=Decimal("9999999"), decimal_places=3)] | None = (
        None
    )
    lead_time_days: Annotated[int, Field(ge=0, le=365)] | None = None
    note: str | None = Field(default=None, max_length=1000)


class ListingPatch(StrictIn):
    unit_price: Money | None = None
    gst_rate_bps: GstBps | None = None
    min_order_qty: Qty | None = None
    stock_qty: Annotated[Decimal, Field(ge=0, le=Decimal("9999999"), decimal_places=3)] | None = (
        None
    )
    lead_time_days: Annotated[int, Field(ge=0, le=365)] | None = None
    note: str | None = Field(default=None, max_length=1000)
    status: Literal["active", "paused"] | None = None


class SupplierListingOut(BaseModel):
    id: uuid.UUID
    product: ProductRef
    unit_price: Decimal  # the supplier's own price
    gst_rate_bps: int
    min_order_qty: Decimal
    stock_qty: Decimal | None
    lead_time_days: int | None
    note: str | None
    status: str
    updated_at: datetime


class SupplierRef(BaseModel):
    id: uuid.UUID
    name: str


class BuyerListingOut(BaseModel):
    id: uuid.UUID
    product: ProductRef
    supplier: SupplierRef
    price: Decimal  # per unit, before GST, margin included
    gst_rate_bps: int
    min_order_qty: Decimal
    stock_qty: Decimal | None
    lead_time_days: int | None
    note: str | None


class ListingPageOut(BaseModel):
    items: list[BuyerListingOut]
    next_offset: int | None


class DirectoryOut(BaseModel):
    id: uuid.UUID
    name: str
    about: str | None
    listings: int


# ---------------------------------------------------------------- RFQs and proposals
class RfqLineIn(StrictIn):
    product_id: uuid.UUID
    quantity: Qty
    note: str | None = Field(default=None, max_length=500)


class RfqIn(StrictIn):
    title: str = Field(min_length=1, max_length=200)
    delivery_location: str = Field(min_length=1, max_length=200)
    needed_by: date | None = None
    closes_at: datetime
    note: str | None = Field(default=None, max_length=2000)
    lines: list[RfqLineIn] = Field(min_length=1, max_length=100)
    supplier_ids: list[uuid.UUID] | None = Field(default=None, max_length=200)  # None = all


class RfqLineOut(BaseModel):
    id: uuid.UUID
    line_no: int
    product: ProductRef
    quantity: Decimal
    note: str | None


class BuyerProposalLineOut(BaseModel):
    rfq_line_id: uuid.UUID
    price: Decimal  # per unit, before GST, margin included
    gst_rate_bps: int
    amount: Decimal  # quantity x price


class BuyerProposalOut(BaseModel):
    id: uuid.UUID
    supplier: SupplierRef
    status: str
    valid_until: date
    lead_time_days: int | None
    note: str | None
    lines: list[BuyerProposalLineOut]
    subtotal: Decimal
    gst: Decimal
    total: Decimal
    order_id: uuid.UUID | None
    updated_at: datetime


class BuyerRfqOut(BaseModel):
    id: uuid.UUID
    number: int
    title: str
    delivery_location: str
    needed_by: date | None
    closes_at: datetime
    note: str | None
    status: str
    invited: int
    proposals_count: int
    created_at: datetime


class BuyerRfqDetailOut(BuyerRfqOut):
    lines: list[RfqLineOut]
    proposals: list[BuyerProposalOut]


class ProposalLineIn(StrictIn):
    rfq_line_id: uuid.UUID
    unit_price: Money
    gst_rate_bps: GstBps


class ProposalIn(StrictIn):
    valid_until: date
    lead_time_days: Annotated[int, Field(ge=0, le=365)] | None = None
    note: str | None = Field(default=None, max_length=2000)
    lines: list[ProposalLineIn] = Field(min_length=1, max_length=100)


class SupplierProposalLineOut(BaseModel):
    rfq_line_id: uuid.UUID
    unit_price: Decimal
    gst_rate_bps: int


class SupplierProposalOut(BaseModel):
    id: uuid.UUID
    status: str
    valid_until: date
    lead_time_days: int | None
    note: str | None
    lines: list[SupplierProposalLineOut]
    updated_at: datetime


class SupplierRfqOut(BaseModel):
    """What an invited supplier sees: never the company's name before it orders, never any
    other supplier's proposal."""

    id: uuid.UUID
    number: int
    title: str
    delivery_location: str
    needed_by: date | None
    closes_at: datetime
    note: str | None
    status: str
    open_for_proposals: bool
    my_proposal_status: str | None
    invited_at: datetime


class SupplierRfqDetailOut(SupplierRfqOut):
    lines: list[RfqLineOut]
    my_proposal: SupplierProposalOut | None


# ---------------------------------------------------------------- orders
class DeliveryIn(StrictIn):
    delivery_address: str = Field(min_length=1, max_length=1000)
    contact_name: str = Field(min_length=1, max_length=200)
    contact_phone: str = Field(min_length=6, max_length=40)
    note: str | None = Field(default=None, max_length=1000)

    @field_validator("delivery_address", "contact_name", "contact_phone")
    @classmethod
    def _req(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("must not be blank")
        return v


class OrderItemIn(StrictIn):
    listing_id: uuid.UUID
    quantity: Qty


class OrderIn(DeliveryIn):
    supplier_id: uuid.UUID
    items: list[OrderItemIn] = Field(min_length=1, max_length=100)


class ReasonIn(StrictIn):
    reason: str = Field(min_length=1, max_length=500)


class NoteIn(StrictIn):
    note: str | None = Field(default=None, max_length=500)


class DisputeIn(StrictIn):
    note: str = Field(min_length=1, max_length=1000)


class OrderParty(BaseModel):
    id: uuid.UUID
    name: str


class Timeline(BaseModel):
    created_at: datetime
    paid_at: datetime | None
    accepted_at: datetime | None
    shipped_at: datetime | None
    disputed_at: datetime | None
    delivered_at: datetime | None
    settled_at: datetime | None
    refunded_at: datetime | None
    cancelled_at: datetime | None


class _OrderBase(BaseModel):
    id: uuid.UUID
    number: int
    status: str
    currency_code: str
    delivery_address: str
    contact_name: str
    contact_phone: str
    buyer_note: str | None
    shipment_note: str | None
    dispute_note: str | None
    cancel_reason: str | None
    from_rfq: bool
    timeline: Timeline


class BuyerOrderLineOut(BaseModel):
    line_no: int
    product_id: uuid.UUID
    description: str
    hsn_code: str | None
    quantity: Decimal
    price: Decimal  # per unit, margin included
    gst_rate_bps: int
    amount: Decimal


class BuyerOrderOut(_OrderBase):
    supplier: OrderParty
    lines: list[BuyerOrderLineOut]
    subtotal: Decimal
    gst: Decimal
    total: Decimal
    payment_url: str | None
    payment_expires_at: datetime | None
    test_mode: bool


class SupplierOrderLineOut(BaseModel):
    line_no: int
    product_id: uuid.UUID
    description: str
    hsn_code: str | None
    quantity: Decimal
    unit_price: Decimal
    gst_rate_bps: int
    goods_amount: Decimal
    goods_gst: Decimal


class SupplierOrderOut(_OrderBase):
    buyer: OrderParty
    lines: list[SupplierOrderLineOut]
    goods_amount: Decimal
    goods_gst: Decimal
    tcs_amount: Decimal
    tds_amount: Decimal
    payout_amount: Decimal
    payout_note: str | None


class PlatformOrderLineOut(SupplierOrderLineOut):
    fee_amount: Decimal


class PlatformOrderOut(_OrderBase):
    buyer: OrderParty
    supplier: OrderParty
    lines: list[PlatformOrderLineOut]
    commission_bps: int
    fee_gst_bps: int
    gst_tcs_bps: int
    income_tax_tds_bps: int
    goods_amount: Decimal
    goods_gst: Decimal
    fee_amount: Decimal
    fee_gst: Decimal
    total_amount: Decimal
    tcs_amount: Decimal
    tds_amount: Decimal
    payout_amount: Decimal
    provider: str
    payment_id: str | None
    transfer_id: str | None
    refund_id: str | None
    settle_error: str | None


# ---------------------------------------------------------------- platform owner
class ReviewIn(StrictIn):
    status: Literal["approved", "rejected", "suspended"]
    note: str | None = Field(default=None, max_length=500)


class PayoutAccountIn(StrictIn):
    account_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_]{3,64}$")


class PlatformSupplierOut(BaseModel):
    organization_id: uuid.UUID
    name: str
    account_status: str
    legal_name: str
    gstin: str
    contact_email: str
    contact_phone: str
    address: str
    about: str | None
    status: str
    review_note: str | None
    reviewed_at: datetime | None
    payout_account_id: str | None
    listings: int
    orders: int
    created_at: datetime


class MarketSettingsIn(StrictIn):
    commission_bps: int = Field(ge=0, le=5000)
    fee_gst_bps: int = Field(ge=0, le=10000)
    gst_tcs_bps: int = Field(ge=0, le=1000)
    income_tax_tds_bps: int = Field(ge=0, le=1000)
    auto_release_days: int = Field(ge=1, le=60)


class MarketSettingsOut(MarketSettingsIn):
    updated_at: datetime


class MarketSummaryOut(BaseModel):
    suppliers_pending: int
    suppliers_approved: int
    active_listings: int
    open_rfqs: int
    orders_by_status: dict[str, int]
    sales_30d: Decimal  # what companies paid, settled or in progress
    margin_30d: Decimal  # the platform's fee before GST
    fee_gst_30d: Decimal
    withheld_30d: Decimal  # TCS + TDS to pay to the government
    held_for_suppliers: Decimal  # paid by companies, not yet transferred
    payouts_failing: int
