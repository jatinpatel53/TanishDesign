"""The supplier's side of the marketplace: sign-up, profile, listings, RFQs, proposals, orders.

Every query here is limited to the signed-in supplier's own organization. A supplier never sees
another supplier's listings, prices or proposals, nor the platform margin."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request, Response, status
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError

from app.api.errors import AppError
from app.audit import record
from app.auth.deps import DbDep, SettingsDep
from app.auth.router import create_account, me_response
from app.auth.schemas import MeOut
from app.auth.sessions import set_session_cookies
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
from app.market import service
from app.market.deps import SellerDep, SupplierDep, SupplierManagerDep
from app.market.payments import get_market_payments
from app.market.schemas import (
    ListingIn,
    ListingPatch,
    NoteIn,
    ProductRef,
    ProfileOut,
    ProfilePatch,
    ProposalIn,
    ReasonIn,
    RfqLineOut,
    SupplierListingOut,
    SupplierOrderOut,
    SupplierProposalLineOut,
    SupplierProposalOut,
    SupplierRegisterIn,
    SupplierRfqDetailOut,
    SupplierRfqOut,
    SupplierSummaryOut,
)
from app.market.views import lines_of, org_names, product_ref, supplier_order
from app.tenancy.context import TenantContext

router = APIRouter(prefix="/api/v1/market/supplier", tags=["marketplace: supplier"])


# ---------------------------------------------------------------- sign-up and profile
@router.post("/register", status_code=status.HTTP_201_CREATED)
def register_supplier(
    body: SupplierRegisterIn,
    request: Request,
    response: Response,
    db: DbDep,
    settings: SettingsDep,
) -> MeOut:
    """Self-service supplier sign-up. The account waits for the platform owner's approval
    before it can list products or answer RFQs."""
    if db.scalar(
        select(SupplierProfile.organization_id).where(SupplierProfile.gstin == body.gstin)
    ):
        raise AppError(409, "gstin_taken", "A supplier account with this GSTIN already exists")
    user, org, sess, token = create_account(db, settings, request, body, kind="supplier")
    db.add(
        SupplierProfile(
            organization_id=org.id,
            legal_name=body.legal_name,
            gstin=body.gstin,
            contact_email=str(body.email),
            contact_phone=body.contact_phone,
            address=body.address,
            about=(body.about or "").strip() or None,
        )
    )
    try:
        db.flush()
    except IntegrityError as e:  # the same GSTIN raced this sign-up
        db.rollback()
        raise AppError(
            409, "gstin_taken", "A supplier account with this GSTIN already exists"
        ) from e
    record(
        db,
        action="market.supplier_registered",
        resource_type="organization",
        resource_id=org.id,
        organization_id=org.id,
        actor_user_id=user.id,
        metadata={"gstin": body.gstin},
    )
    db.commit()
    set_session_cookies(response, settings, token)
    return me_response(db, settings, user, sess)


def _profile(db: DbDep, org_id: uuid.UUID) -> SupplierProfile:
    p = db.get(SupplierProfile, org_id)
    if p is None:  # pragma: no cover - made at sign-up
        raise AppError(404, "not_found", "Supplier profile not found")
    return p


def profile_out(db: DbDep, p: SupplierProfile) -> ProfileOut:
    org = db.get(Organization, p.organization_id)
    return ProfileOut(
        organization_id=p.organization_id,
        name=org.name if org else p.legal_name,
        legal_name=p.legal_name,
        gstin=p.gstin,
        contact_email=p.contact_email,
        contact_phone=p.contact_phone,
        address=p.address,
        about=p.about,
        status=p.status,
        review_note=p.review_note,
        reviewed_at=p.reviewed_at,
        payout_ready=bool(p.payout_account_id),
        created_at=p.created_at,
    )


@router.get("/profile")
def get_profile(tenant: SupplierDep, db: DbDep) -> ProfileOut:
    return profile_out(db, _profile(db, tenant.organization_id))


@router.patch("/profile")
def update_profile(body: ProfilePatch, tenant: SupplierManagerDep, db: DbDep) -> ProfileOut:
    p = db.get(SupplierProfile, tenant.organization_id, with_for_update=True)
    if p is None:  # pragma: no cover
        raise AppError(404, "not_found", "Supplier profile not found")
    changes = body.model_dump(exclude_unset=True)
    if "gstin" in changes and changes["gstin"] != p.gstin and p.status == "approved":
        raise AppError(
            409,
            "gstin_locked",
            "Your GSTIN was checked when you were approved. "
            "Contact Tanish Solar Design to change it.",
        )
    for k, v in changes.items():
        if v is None and k != "about":
            continue
        setattr(p, k, (str(v).strip() or None) if k == "about" and v is not None else v)
    resubmitted = p.status == "rejected"
    if resubmitted:  # a corrected profile goes back to the platform owner for review
        p.status = "pending"
    try:
        db.flush()
    except IntegrityError as e:
        db.rollback()
        raise AppError(
            409, "gstin_taken", "A supplier account with this GSTIN already exists"
        ) from e
    record(
        db,
        action="market.supplier_profile_updated",
        resource_type="supplier_profile",
        resource_id=p.organization_id,
        organization_id=p.organization_id,
        actor_user_id=tenant.user_id,
        metadata={"fields": sorted(changes), "resubmitted": resubmitted},
    )
    db.commit()
    return profile_out(db, p)


@router.get("/summary")
def summary(tenant: SupplierDep, db: DbDep) -> SupplierSummaryOut:
    org = tenant.organization_id
    p = _profile(db, org)
    active = db.scalar(
        select(func.count())
        .select_from(MarketListing)
        .where(MarketListing.supplier_id == org, MarketListing.status == "active")
    )
    to_answer = db.scalar(
        select(func.count())
        .select_from(MarketRfqInvite)
        .join(MarketRfq, MarketRfq.id == MarketRfqInvite.rfq_id)
        .outerjoin(
            MarketProposal,
            and_(
                MarketProposal.rfq_id == MarketRfqInvite.rfq_id,
                MarketProposal.supplier_id == org,
            ),
        )
        .where(
            MarketRfqInvite.supplier_id == org,
            MarketRfq.status == "open",
            MarketRfq.closes_at > service.now(),
            MarketProposal.id.is_(None),
        )
    )

    def count(st: str) -> int:
        return (
            db.scalar(
                select(func.count())
                .select_from(MarketOrder)
                .where(MarketOrder.supplier_id == org, MarketOrder.status == st)
            )
            or 0
        )

    paid = db.scalar(
        select(func.coalesce(func.sum(MarketOrder.payout_amount), 0)).where(
            MarketOrder.supplier_id == org,
            MarketOrder.status == "settled",
            MarketOrder.settled_at > service.now() - timedelta(days=30),
        )
    )
    return SupplierSummaryOut(
        profile=profile_out(db, p),
        active_listings=active or 0,
        rfqs_to_answer=to_answer or 0,
        orders_to_accept=count("paid"),
        orders_to_ship=count("accepted"),
        paid_out_30d=Decimal(paid or 0),
    )


# ---------------------------------------------------------------- catalogue and listings
@router.get("/products")
def search_products(
    tenant: SupplierDep,
    db: DbDep,
    q: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> list[ProductRef]:
    """Released products of the shared catalogue, which is what suppliers can list."""
    return search_products_in(db, q, limit)


def search_products_in(db: DbDep, q: str | None, limit: int) -> list[ProductRef]:
    stmt = (
        select(Product.id)
        .outerjoin(Manufacturer, Manufacturer.id == Product.manufacturer_id)
        .where(
            Product.owner_organization_id.is_(None),
            Product.lifecycle_status.in_(VISIBLE_GLOBAL),
        )
    )
    if q:
        pat = like_pattern(q.strip())
        stmt = stmt.where(
            or_(
                Product.model.ilike(pat, escape="\\"),
                Manufacturer.name.ilike(pat, escape="\\"),
                Product.mpn.ilike(pat, escape="\\"),
            )
        )
    ids = list(db.scalars(stmt.order_by(Product.model).limit(limit)))
    labels = service.product_labels(db, set(ids))
    return [product_ref(i, labels.get(i)) for i in ids]


def _listing_out(x: MarketListing, ref: ProductRef) -> SupplierListingOut:
    return SupplierListingOut(
        id=x.id,
        product=ref,
        unit_price=x.unit_price,
        gst_rate_bps=x.gst_rate_bps,
        min_order_qty=x.min_order_qty,
        stock_qty=x.stock_qty,
        lead_time_days=x.lead_time_days,
        note=x.note,
        status=x.status,
        updated_at=x.updated_at,
    )


def _own_listing(db: DbDep, tenant: TenantContext, listing_id: uuid.UUID) -> MarketListing:
    x = db.get(MarketListing, listing_id, with_for_update=True)
    if x is None or x.supplier_id != tenant.organization_id:
        raise AppError(404, "not_found", "Listing not found")
    return x


@router.get("/listings")
def list_listings(tenant: SupplierDep, db: DbDep) -> list[SupplierListingOut]:
    rows = list(
        db.scalars(
            select(MarketListing)
            .where(MarketListing.supplier_id == tenant.organization_id)
            .order_by(MarketListing.updated_at.desc())
            .limit(500)
        )
    )
    labels = service.product_labels(db, {x.product_id for x in rows})
    return [_listing_out(x, product_ref(x.product_id, labels.get(x.product_id))) for x in rows]


@router.post("/listings", status_code=status.HTTP_201_CREATED)
def create_listing(body: ListingIn, tenant: SellerDep, db: DbDep) -> SupplierListingOut:
    service.require_own_approval(db, tenant.organization_id)
    product = db.get(Product, body.product_id)
    if (
        product is None
        or product.owner_organization_id is not None
        or product.lifecycle_status != "active"
    ):
        raise AppError(422, "product_not_listable", "Choose a released product from the catalogue")
    x = MarketListing(
        supplier_id=tenant.organization_id,
        created_by=tenant.user_id,
        **body.model_dump(),
    )
    x.note = (x.note or "").strip() or None
    db.add(x)
    try:
        db.flush()
    except IntegrityError as e:
        db.rollback()
        raise AppError(
            409, "listing_exists", "You already list this product; edit that listing"
        ) from e
    record(
        db,
        action="market.listing_created",
        resource_type="market_listing",
        resource_id=x.id,
        organization_id=tenant.organization_id,
        actor_user_id=tenant.user_id,
        metadata={"product_id": str(x.product_id), "unit_price": str(x.unit_price)},
    )
    db.commit()
    db.refresh(x)
    lab = service.product_labels(db, {x.product_id}).get(x.product_id)
    return _listing_out(x, product_ref(x.product_id, lab))


@router.patch("/listings/{listing_id}")
def update_listing(
    listing_id: uuid.UUID, body: ListingPatch, tenant: SellerDep, db: DbDep
) -> SupplierListingOut:
    x = _own_listing(db, tenant, listing_id)
    changes = body.model_dump(exclude_unset=True)
    if changes.get("status") == "active" or "unit_price" in changes:
        service.require_own_approval(db, tenant.organization_id)
    nullable = {"stock_qty", "lead_time_days", "note"}
    for k, v in changes.items():
        if v is None and k not in nullable:
            continue
        setattr(x, k, (v.strip() or None) if k == "note" and isinstance(v, str) else v)
    meta: dict[str, object] = {"fields": sorted(changes)}
    if "unit_price" in changes:
        meta["unit_price"] = str(x.unit_price)
    record(
        db,
        action="market.listing_updated",
        resource_type="market_listing",
        resource_id=x.id,
        organization_id=tenant.organization_id,
        actor_user_id=tenant.user_id,
        metadata=meta,
    )
    db.commit()
    db.refresh(x)
    lab = service.product_labels(db, {x.product_id}).get(x.product_id)
    return _listing_out(x, product_ref(x.product_id, lab))


# ---------------------------------------------------------------- RFQs and proposals
def rfq_lines_out(db: DbDep, rfq_id: uuid.UUID) -> list[RfqLineOut]:
    lines = list(
        db.scalars(
            select(MarketRfqLine)
            .where(MarketRfqLine.rfq_id == rfq_id)
            .order_by(MarketRfqLine.line_no)
        )
    )
    labels = service.product_labels(db, {x.product_id for x in lines})
    return [
        RfqLineOut(
            id=x.id,
            line_no=x.line_no,
            product=product_ref(x.product_id, labels.get(x.product_id)),
            quantity=x.quantity,
            note=x.note,
        )
        for x in lines
    ]


def _open(rfq: MarketRfq) -> bool:
    return rfq.status == "open" and rfq.closes_at > service.now()


def _rfq_out(rfq: MarketRfq, inv: MarketRfqInvite, prop: MarketProposal | None) -> SupplierRfqOut:
    return SupplierRfqOut(
        id=rfq.id,
        number=rfq.number,
        title=rfq.title,
        delivery_location=rfq.delivery_location,
        needed_by=rfq.needed_by,
        closes_at=rfq.closes_at,
        note=rfq.note,
        status=rfq.status,
        open_for_proposals=_open(rfq),
        my_proposal_status=prop.status if prop else None,
        invited_at=inv.invited_at,
    )


def _invited(
    db: DbDep, tenant: TenantContext, rfq_id: uuid.UUID
) -> tuple[MarketRfq, MarketRfqInvite]:
    row = db.execute(
        select(MarketRfq, MarketRfqInvite)
        .join(MarketRfqInvite, MarketRfqInvite.rfq_id == MarketRfq.id)
        .where(MarketRfq.id == rfq_id, MarketRfqInvite.supplier_id == tenant.organization_id)
    ).first()
    if row is None:
        raise AppError(404, "not_found", "Request for quotation not found")
    return row[0], row[1]


def _my_proposal(
    db: DbDep, tenant: TenantContext, rfq_id: uuid.UUID, *, lock: bool = False
) -> MarketProposal | None:
    stmt = select(MarketProposal).where(
        MarketProposal.rfq_id == rfq_id, MarketProposal.supplier_id == tenant.organization_id
    )
    return db.scalars(stmt.with_for_update() if lock else stmt).first()


def _proposal_out(db: DbDep, p: MarketProposal) -> SupplierProposalOut:
    lines = db.scalars(select(MarketProposalLine).where(MarketProposalLine.proposal_id == p.id))
    return SupplierProposalOut(
        id=p.id,
        status=p.status,
        valid_until=p.valid_until,
        lead_time_days=p.lead_time_days,
        note=p.note,
        lines=[
            SupplierProposalLineOut(
                rfq_line_id=x.rfq_line_id, unit_price=x.unit_price, gst_rate_bps=x.gst_rate_bps
            )
            for x in lines
        ],
        updated_at=p.updated_at,
    )


@router.get("/rfqs")
def list_rfqs(
    tenant: SupplierDep,
    db: DbDep,
    state: Literal["open", "all"] = "open",
) -> list[SupplierRfqOut]:
    stmt = (
        select(MarketRfq, MarketRfqInvite, MarketProposal)
        .join(MarketRfqInvite, MarketRfqInvite.rfq_id == MarketRfq.id)
        .outerjoin(
            MarketProposal,
            and_(
                MarketProposal.rfq_id == MarketRfq.id,
                MarketProposal.supplier_id == tenant.organization_id,
            ),
        )
        .where(MarketRfqInvite.supplier_id == tenant.organization_id)
    )
    if state == "open":
        stmt = stmt.where(MarketRfq.status == "open", MarketRfq.closes_at > service.now())
    rows = db.execute(stmt.order_by(MarketRfqInvite.invited_at.desc()).limit(200)).all()
    return [_rfq_out(r, i, p) for r, i, p in rows]


@router.get("/rfqs/{rfq_id}")
def get_rfq(rfq_id: uuid.UUID, tenant: SupplierDep, db: DbDep) -> SupplierRfqDetailOut:
    rfq, inv = _invited(db, tenant, rfq_id)
    prop = _my_proposal(db, tenant, rfq_id)
    return SupplierRfqDetailOut(
        **_rfq_out(rfq, inv, prop).model_dump(),
        lines=rfq_lines_out(db, rfq.id),
        my_proposal=_proposal_out(db, prop) if prop else None,
    )


@router.put("/rfqs/{rfq_id}/proposal")
def submit_proposal(
    rfq_id: uuid.UUID, body: ProposalIn, tenant: SellerDep, db: DbDep
) -> SupplierRfqDetailOut:
    """Send or replace this supplier's proposal while the RFQ is open."""
    service.require_own_approval(db, tenant.organization_id)
    rfq, inv = _invited(db, tenant, rfq_id)
    db.refresh(rfq, with_for_update=True)
    if not _open(rfq):
        raise AppError(409, "rfq_closed", "This request for quotation no longer takes proposals")
    if body.valid_until < date.today():
        raise AppError(422, "valid_until_past", "The proposal must be valid until today or later")
    rfq_line_ids = set(db.scalars(select(MarketRfqLine.id).where(MarketRfqLine.rfq_id == rfq.id)))
    seen = [x.rfq_line_id for x in body.lines]
    if len(set(seen)) != len(seen) or not set(seen) <= rfq_line_ids:
        raise AppError(422, "invalid_lines", "Quote each line of this request at most once")
    prop = _my_proposal(db, tenant, rfq.id, lock=True)
    if prop is not None and prop.status in ("accepted", "lost"):
        raise AppError(409, "proposal_final", f"Your proposal was already {prop.status}")
    if prop is None:
        prop = MarketProposal(
            rfq_id=rfq.id,
            supplier_id=tenant.organization_id,
            valid_until=body.valid_until,
            submitted_by=tenant.user_id,
        )
        db.add(prop)
    prop.status = "submitted"
    prop.valid_until = body.valid_until
    prop.lead_time_days = body.lead_time_days
    prop.note = (body.note or "").strip() or None
    prop.submitted_by = tenant.user_id
    db.flush()
    for old in db.scalars(
        select(MarketProposalLine).where(MarketProposalLine.proposal_id == prop.id)
    ):
        db.delete(old)
    db.flush()
    db.add_all(
        MarketProposalLine(
            proposal_id=prop.id,
            rfq_line_id=x.rfq_line_id,
            unit_price=x.unit_price,
            gst_rate_bps=x.gst_rate_bps,
        )
        for x in body.lines
    )
    record(
        db,
        action="market.proposal_submitted",
        resource_type="market_proposal",
        resource_id=prop.id,
        organization_id=tenant.organization_id,
        actor_user_id=tenant.user_id,
        metadata={"rfq_number": rfq.number, "lines": len(body.lines)},
    )
    db.commit()
    return get_rfq(rfq_id, tenant, db)


@router.post("/rfqs/{rfq_id}/proposal/withdraw")
def withdraw_proposal(rfq_id: uuid.UUID, tenant: SellerDep, db: DbDep) -> SupplierRfqDetailOut:
    rfq, _ = _invited(db, tenant, rfq_id)
    prop = _my_proposal(db, tenant, rfq.id, lock=True)
    if prop is None or prop.status != "submitted":
        raise AppError(409, "proposal_state", "There is no open proposal to withdraw")
    prop.status = "withdrawn"
    record(
        db,
        action="market.proposal_withdrawn",
        resource_type="market_proposal",
        resource_id=prop.id,
        organization_id=tenant.organization_id,
        actor_user_id=tenant.user_id,
        metadata={"rfq_number": rfq.number},
    )
    db.commit()
    return get_rfq(rfq_id, tenant, db)


# ---------------------------------------------------------------- orders
def _orders_out(
    db: DbDep, tenant: TenantContext, orders: list[MarketOrder]
) -> list[SupplierOrderOut]:
    lines = lines_of(db, [o.id for o in orders])
    names = org_names(db, {o.buyer_id for o in orders})
    prof = db.get(SupplierProfile, tenant.organization_id)
    return [supplier_order(o, lines[o.id], names, prof) for o in orders]


def _own_order(db: DbDep, tenant: TenantContext, order_id: uuid.UUID) -> MarketOrder:
    o = service.lock_order(db, order_id)
    if o is None or o.supplier_id != tenant.organization_id:
        raise AppError(404, "not_found", "Order not found")
    return o


@router.get("/orders")
def list_orders(
    tenant: SupplierDep,
    db: DbDep,
    status_: Annotated[str | None, Query(alias="status", max_length=30)] = None,
) -> list[SupplierOrderOut]:
    # Unpaid orders are between the company and the platform; the supplier sees paid ones.
    stmt = select(MarketOrder).where(
        MarketOrder.supplier_id == tenant.organization_id,
        MarketOrder.payment_id.is_not(None),
    )
    if status_:
        stmt = stmt.where(MarketOrder.status == status_)
    orders = list(db.scalars(stmt.order_by(MarketOrder.created_at.desc()).limit(200)))
    return _orders_out(db, tenant, orders)


@router.get("/orders/{order_id}")
def get_order(order_id: uuid.UUID, tenant: SupplierDep, db: DbDep) -> SupplierOrderOut:
    o = db.get(MarketOrder, order_id)
    if o is None or o.supplier_id != tenant.organization_id or o.payment_id is None:
        raise AppError(404, "not_found", "Order not found")
    return _orders_out(db, tenant, [o])[0]


def _done(db: DbDep, tenant: TenantContext, o: MarketOrder) -> SupplierOrderOut:
    db.commit()
    db.refresh(o)
    return _orders_out(db, tenant, [o])[0]


@router.post("/orders/{order_id}/accept")
def accept_order(order_id: uuid.UUID, tenant: SellerDep, db: DbDep) -> SupplierOrderOut:
    o = _own_order(db, tenant, order_id)
    service.need(o, "paid")
    o.status = "accepted"
    o.accepted_at = service.now()
    service.event(db, o, "market.order_accepted", tenant.user_id, tenant.organization_id)
    return _done(db, tenant, o)


@router.post("/orders/{order_id}/decline")
def decline_order(
    order_id: uuid.UUID, body: ReasonIn, tenant: SellerDep, db: DbDep
) -> SupplierOrderOut:
    """The supplier cannot fulfil a paid order: the company gets all its money back."""
    o = _own_order(db, tenant, order_id)
    service.need(o, "paid", "accepted")
    service.refund(
        db,
        get_market_payments(),
        o,
        actor=tenant.user_id,
        org=tenant.organization_id,
        reason=f"Declined by the supplier: {body.reason.strip()}",
    )
    return _done(db, tenant, o)


@router.post("/orders/{order_id}/ship")
def ship_order(order_id: uuid.UUID, body: NoteIn, tenant: SellerDep, db: DbDep) -> SupplierOrderOut:
    o = _own_order(db, tenant, order_id)
    service.need(o, "accepted")
    o.status = "shipped"
    o.shipped_at = service.now()
    o.shipment_note = (body.note or "").strip() or None
    service.event(db, o, "market.order_shipped", tenant.user_id, tenant.organization_id)
    return _done(db, tenant, o)
