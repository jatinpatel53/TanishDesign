"""Sourcing API: suppliers and their offers (prices).

Offers are always private to one organization. Their price fields never change: a new price is
a replacement offer, and the chain of replacements is the price history. Offers for the same
supplier, product, region and currency cannot overlap in time (database exclusion constraint).
Nothing here touches technical product data."""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import Response
from sqlalchemy import ColumnElement, Select, and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from app.api.errors import AppError
from app.api.pagination import decode_cursor, encode_cursor
from app.audit import record
from app.auth.deps import DbDep
from app.auth.sessions import now
from app.catalogue.normalize import normalize_name
from app.catalogue.visibility import like_pattern, product_visible
from app.db.models import Manufacturer, Product, ProductCategory, Supplier, SupplierOffer
from app.exports.csvfile import Cell, csv_response
from app.sourcing.schemas import (
    OfferIn,
    OfferOut,
    OfferPageOut,
    OfferPatch,
    OfferProduct,
    OfferSupplier,
    ReplaceIn,
    SupplierIn,
    SupplierOut,
    SupplierPatch,
)
from app.tenancy.context import TenantContext, TenantDep, require_role

router = APIRouter(prefix="/api/v1/sourcing", tags=["sourcing"])

WRITERS = ("owner", "admin", "procurement")
WriterDep = Annotated[TenantContext, Depends(require_role(*WRITERS))]
OfferState = Literal["current", "scheduled", "expired", "all"]
# (offer, supplier, product, category, manufacturer or None, id of the replacing offer or None)
OfferRow = tuple[Any, ...]
EXPORT_MAX_ROWS = 20000


def _audit(
    db: Session,
    tenant: TenantContext,
    action: str,
    rtype: str,
    rid: uuid.UUID | None,
    **meta: object,
) -> None:
    record(
        db,
        action=action,
        resource_type=rtype,
        resource_id=rid,
        organization_id=tenant.organization_id,
        actor_user_id=tenant.user_id,
        metadata=dict(meta),
    )


# ---------------------------------------------------------------- suppliers
def _supplier_out(s: Supplier) -> SupplierOut:
    return SupplierOut(
        id=s.id,
        scope="global" if s.organization_id is None else "organization",
        name=s.name,
        country_code=s.country_code,
        website_url=s.website_url,
        contact_email=s.contact_email,
        phone=s.phone,
        gstin=s.gstin,
        notes=s.notes,
        status=s.status,
        created_at=s.created_at,
    )


def _supplier_scope(org_id: uuid.UUID) -> ColumnElement[bool]:
    return or_(Supplier.organization_id == org_id, Supplier.organization_id.is_(None))


def _get_supplier(db: Session, tenant: TenantContext, sid: uuid.UUID) -> Supplier:
    s = db.scalar(
        select(Supplier).where(Supplier.id == sid, _supplier_scope(tenant.organization_id))
    )
    if s is None:
        raise AppError(404, "not_found", "Supplier not found")
    return s


def _duplicate_supplier(
    db: Session, tenant: TenantContext, norm: str, exclude: uuid.UUID | None
) -> None:
    stmt = select(Supplier.id).where(
        Supplier.normalized_name == norm, _supplier_scope(tenant.organization_id)
    )
    if exclude is not None:
        stmt = stmt.where(Supplier.id != exclude)
    dup = db.scalar(stmt)
    if dup is not None:
        raise AppError(
            409,
            "duplicate_supplier",
            "A supplier with this name already exists",
            {"existing_supplier_id": str(dup)},
        )


@router.get("/suppliers")
def list_suppliers(
    tenant: TenantDep,
    db: DbDep,
    q: Annotated[str | None, Query(max_length=100)] = None,
    include_inactive: bool = False,
) -> list[SupplierOut]:
    stmt = select(Supplier).where(_supplier_scope(tenant.organization_id))
    if not include_inactive:
        stmt = stmt.where(Supplier.status == "active")
    if q:
        stmt = stmt.where(Supplier.name.ilike(like_pattern(q), escape="\\"))
    return [_supplier_out(s) for s in db.scalars(stmt.order_by(Supplier.name).limit(500))]


@router.post("/suppliers", status_code=status.HTTP_201_CREATED)
def create_supplier(body: SupplierIn, tenant: WriterDep, db: DbDep) -> SupplierOut:
    norm = normalize_name(body.name)
    _duplicate_supplier(db, tenant, norm, None)
    s = Supplier(
        organization_id=tenant.organization_id,
        name=body.name,
        normalized_name=norm,
        country_code=body.country_code,
        website_url=body.website_url,
        contact_email=body.contact_email,
        phone=body.phone,
        gstin=body.gstin,
        notes=body.notes,
        created_by=tenant.user_id,
    )
    db.add(s)
    try:
        db.flush()
    except IntegrityError as exc:  # a concurrent insert won the race
        db.rollback()
        raise AppError(
            409, "duplicate_supplier", "A supplier with this name already exists"
        ) from exc
    _audit(db, tenant, "supplier.created", "supplier", s.id, name=s.name)
    db.commit()
    db.refresh(s)
    return _supplier_out(s)


@router.get("/suppliers/{supplier_id}")
def get_supplier(supplier_id: uuid.UUID, tenant: TenantDep, db: DbDep) -> SupplierOut:
    return _supplier_out(_get_supplier(db, tenant, supplier_id))


@router.patch("/suppliers/{supplier_id}")
def update_supplier(
    supplier_id: uuid.UUID, body: SupplierPatch, tenant: WriterDep, db: DbDep
) -> SupplierOut:
    s = _get_supplier(db, tenant, supplier_id)
    if s.organization_id is None:
        raise AppError(403, "global_read_only", "Platform suppliers cannot be changed")
    changed = body.model_fields_set
    if "name" in changed:
        name = (body.name or "").strip()
        if not name:
            raise AppError(422, "invalid_name", "The supplier name is required")
        norm = normalize_name(name)
        _duplicate_supplier(db, tenant, norm, s.id)
        s.name, s.normalized_name = name, norm
    for field in ("country_code", "website_url", "contact_email", "phone", "gstin", "notes"):
        if field in changed:
            setattr(s, field, getattr(body, field))
    if "status" in changed and body.status is not None:
        s.status = body.status
    if changed:
        _audit(db, tenant, "supplier.updated", "supplier", s.id, fields=sorted(changed))
    db.commit()
    db.refresh(s)
    return _supplier_out(s)


# ---------------------------------------------------------------- offers
_Successor = aliased(SupplierOffer)


_OfferSelect = Select[SupplierOffer, Supplier, Product, ProductCategory, Manufacturer, uuid.UUID]


def _offer_query() -> _OfferSelect:
    return (
        select(SupplierOffer, Supplier, Product, ProductCategory, Manufacturer, _Successor.id)
        .join(Supplier, Supplier.id == SupplierOffer.supplier_id)
        .join(Product, Product.id == SupplierOffer.product_id)
        .join(ProductCategory, ProductCategory.id == Product.category_id)
        .outerjoin(Manufacturer, Manufacturer.id == Product.manufacturer_id)
        .outerjoin(_Successor, _Successor.replaces_offer_id == SupplierOffer.id)
    )


def _state(o: SupplierOffer, at: datetime) -> Literal["current", "scheduled", "expired"]:
    if o.valid_from > at:
        return "scheduled"
    if o.valid_to is not None and o.valid_to <= at:
        return "expired"
    return "current"


def _offer_out(row: OfferRow, at: datetime) -> OfferOut:
    o, s, p, c, m, successor = row
    return OfferOut(
        id=o.id,
        supplier=OfferSupplier(
            id=s.id, name=s.name, scope="global" if s.organization_id is None else "organization"
        ),
        product=OfferProduct(
            id=p.id,
            model=p.model,
            manufacturer_name=m.name if m else None,
            category_name=c.name,
            mpn=p.mpn,
        ),
        region_code=o.region_code,
        currency_code=o.currency_code,
        unit_price=o.unit_price,
        tax_included=o.tax_included,
        moq=o.moq,
        lead_time_days=o.lead_time_days,
        valid_from=o.valid_from,
        valid_to=o.valid_to,
        state=_state(o, at),
        availability_status=o.availability_status,
        source=o.source,
        supplier_sku=o.supplier_sku,
        notes=o.notes,
        replaces_offer_id=o.replaces_offer_id,
        replaced_by_offer_id=successor,
        created_by=o.created_by,
        created_at=o.created_at,
    )


def _load_offer_row(db: Session, tenant: TenantContext, offer_id: uuid.UUID) -> OfferRow:
    row = db.execute(
        _offer_query().where(
            SupplierOffer.id == offer_id, SupplierOffer.organization_id == tenant.organization_id
        )
    ).first()
    if row is None:
        raise AppError(404, "not_found", "Offer not found")
    return tuple(row)


def _overlap_error(db: Session, tenant: TenantContext, key: dict[str, Any]) -> AppError:
    end = key["valid_to"]
    clash = db.scalar(
        select(SupplierOffer.id).where(
            SupplierOffer.organization_id == tenant.organization_id,
            SupplierOffer.supplier_id == key["supplier_id"],
            SupplierOffer.product_id == key["product_id"],
            SupplierOffer.region_code == key["region_code"],
            SupplierOffer.currency_code == key["currency_code"],
            SupplierOffer.id != key["id"],
            or_(SupplierOffer.valid_to.is_(None), SupplierOffer.valid_to > key["valid_from"]),
            *([SupplierOffer.valid_from < end] if end is not None else []),
        )
    )
    return AppError(
        409,
        "offer_overlap",
        "This supplier already has a price for this product, region and currency in that "
        "period. Change that offer's price or end it first.",
        {"existing_offer_id": str(clash)} if clash else None,
    )


def _flush_offer(db: Session, tenant: TenantContext, o: SupplierOffer) -> None:
    # Copy the identifying values first: a rollback expires the object's attributes.
    key = {
        f: getattr(o, f)
        for f in (
            "id",
            "supplier_id",
            "product_id",
            "region_code",
            "currency_code",
            "valid_from",
            "valid_to",
        )
    }
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        if "ex_offer_no_overlap" in str(exc.orig):
            raise _overlap_error(db, tenant, key) from exc
        if "uq_offer_replaced_once" in str(exc.orig):
            raise AppError(409, "already_replaced", "This offer already has a newer price") from exc
        raise


def _in_state(stmt: _OfferSelect, state: OfferState, at: datetime) -> _OfferSelect:
    if state == "current":
        return stmt.where(
            SupplierOffer.valid_from <= at,
            or_(SupplierOffer.valid_to.is_(None), SupplierOffer.valid_to > at),
        )
    if state == "scheduled":
        return stmt.where(SupplierOffer.valid_from > at)
    if state == "expired":
        return stmt.where(SupplierOffer.valid_to <= at)
    return stmt


@router.get("/offers")
def list_offers(
    tenant: TenantDep,
    db: DbDep,
    product_id: uuid.UUID | None = None,
    supplier_id: uuid.UUID | None = None,
    region_code: Annotated[str | None, Query(pattern=r"^[A-Z]{2}(-[A-Z0-9]{1,3})?$")] = None,
    state: OfferState = "current",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: str | None = None,
) -> OfferPageOut:
    at = now()
    stmt = _offer_query().where(SupplierOffer.organization_id == tenant.organization_id)
    if product_id:
        stmt = stmt.where(SupplierOffer.product_id == product_id)
    if supplier_id:
        stmt = stmt.where(SupplierOffer.supplier_id == supplier_id)
    if region_code:
        stmt = stmt.where(SupplierOffer.region_code == region_code)
    stmt = _in_state(stmt, state, at)
    if cursor:
        ts, oid = decode_cursor(cursor)
        stmt = stmt.where(
            or_(
                SupplierOffer.created_at < ts,
                and_(SupplierOffer.created_at == ts, SupplierOffer.id < oid),
            )
        )
    rows = db.execute(
        stmt.order_by(SupplierOffer.created_at.desc(), SupplierOffer.id.desc()).limit(limit + 1)
    ).all()
    page = rows[:limit]
    nxt = encode_cursor(page[-1][0].created_at, page[-1][0].id) if len(rows) > limit else None
    return OfferPageOut(items=[_offer_out(tuple(r), at) for r in page], next_cursor=nxt)


@router.post("/offers", status_code=status.HTTP_201_CREATED)
def create_offer(body: OfferIn, tenant: WriterDep, db: DbDep) -> OfferOut:
    supplier = _get_supplier(db, tenant, body.supplier_id)
    if supplier.status != "active":
        raise AppError(422, "supplier_inactive", "This supplier is marked inactive")
    product = db.scalar(
        select(Product).where(
            Product.id == body.product_id, product_visible(tenant.organization_id)
        )
    )
    if product is None:
        raise AppError(422, "unknown_product", "Product not found")
    valid_from = body.valid_from or now()
    if body.valid_to is not None and body.valid_to <= valid_from:
        raise AppError(422, "invalid_validity", "The end date must be after the start date")
    o = SupplierOffer(
        organization_id=tenant.organization_id,
        supplier_id=supplier.id,
        product_id=product.id,
        region_code=body.region_code,
        currency_code=body.currency_code,
        unit_price=body.unit_price,
        tax_included=body.tax_included,
        moq=body.moq,
        lead_time_days=body.lead_time_days,
        valid_from=valid_from,
        valid_to=body.valid_to,
        availability_status=body.availability_status,
        source=body.source,
        supplier_sku=body.supplier_sku,
        notes=body.notes,
        created_by=tenant.user_id,
        updated_by=tenant.user_id,
    )
    db.add(o)
    _flush_offer(db, tenant, o)
    _audit(
        db,
        tenant,
        "offer.created",
        "supplier_offer",
        o.id,
        supplier_id=str(supplier.id),
        product_id=str(product.id),
        region=o.region_code,
        currency=o.currency_code,
        unit_price=str(o.unit_price),
    )
    db.commit()
    return _offer_out(_load_offer_row(db, tenant, o.id), now())


@router.get("/offers/export.csv")
def export_offers(
    tenant: TenantDep,
    db: DbDep,
    supplier_id: uuid.UUID | None = None,
    state: OfferState = "current",
) -> Response:
    """This organization's prices as CSV. Exports are audited because prices are commercial data."""
    at = now()
    stmt = _in_state(
        _offer_query().where(SupplierOffer.organization_id == tenant.organization_id), state, at
    )
    if supplier_id:
        stmt = stmt.where(SupplierOffer.supplier_id == supplier_id)
    rows = db.execute(
        stmt.order_by(Supplier.name, Product.model, SupplierOffer.valid_from).limit(
            EXPORT_MAX_ROWS + 1
        )
    ).all()
    if len(rows) > EXPORT_MAX_ROWS:
        raise AppError(
            422, "export_too_large", f"More than {EXPORT_MAX_ROWS} prices match. Narrow the export."
        )
    header = [
        "supplier",
        "category",
        "manufacturer",
        "model",
        "mpn",
        "region_code",
        "currency_code",
        "unit_price",
        "tax_included",
        "moq",
        "lead_time_days",
        "availability_status",
        "valid_from",
        "valid_to",
        "state",
        "source",
        "supplier_sku",
        "notes",
        "offer_id",
        "product_id",
    ]
    out: list[list[Cell]] = []
    for o, s, p, c, m, _succ in rows:
        out.append(
            [
                s.name,
                c.code,
                m.name if m else None,
                p.model,
                p.mpn,
                o.region_code,
                o.currency_code,
                o.unit_price,
                o.tax_included,
                o.moq,
                o.lead_time_days,
                o.availability_status,
                o.valid_from,
                o.valid_to,
                _state(o, at),
                o.source,
                o.supplier_sku,
                o.notes,
                str(o.id),
                str(p.id),
            ]
        )
    _audit(db, tenant, "offers.exported", "offer", None, rows=len(out), state=state)
    db.commit()
    return csv_response(f"supplier-prices-{at.strftime('%Y%m%d')}.csv", header, out)


@router.get("/offers/{offer_id}")
def get_offer(offer_id: uuid.UUID, tenant: TenantDep, db: DbDep) -> OfferOut:
    return _offer_out(_load_offer_row(db, tenant, offer_id), now())


@router.get("/offers/{offer_id}/history")
def offer_history(offer_id: uuid.UUID, tenant: TenantDep, db: DbDep) -> list[OfferOut]:
    """Every price in this offer's chain of replacements, newest first."""
    _load_offer_row(db, tenant, offer_id)
    ids: list[uuid.UUID] = []
    seen: set[uuid.UUID] = set()
    # walk back to the first offer, then forward to the newest
    first = offer_id
    while True:
        prev = db.scalar(
            select(SupplierOffer.replaces_offer_id).where(
                SupplierOffer.id == first, SupplierOffer.organization_id == tenant.organization_id
            )
        )
        if prev is None or prev in seen:
            break
        seen.add(first)
        first = prev
    cur: uuid.UUID | None = first
    while cur is not None and cur not in ids and len(ids) < 500:
        ids.append(cur)
        cur = db.scalar(
            select(SupplierOffer.id).where(
                SupplierOffer.replaces_offer_id == cur,
                SupplierOffer.organization_id == tenant.organization_id,
            )
        )
    at = now()
    rows = db.execute(_offer_query().where(SupplierOffer.id.in_(ids))).all()
    order = {oid: i for i, oid in enumerate(ids)}
    return [
        _offer_out(tuple(r), at) for r in sorted(rows, key=lambda r: order[r[0].id], reverse=True)
    ]


@router.patch("/offers/{offer_id}")
def update_offer(offer_id: uuid.UUID, body: OfferPatch, tenant: WriterDep, db: DbDep) -> OfferOut:
    o = _load_offer_row(db, tenant, offer_id)[0]
    changed = body.model_fields_set
    if "valid_to" in changed and body.valid_to is not None and body.valid_to <= o.valid_from:
        raise AppError(422, "invalid_validity", "The end date must be after the start date")
    for field in ("moq", "lead_time_days", "valid_to", "supplier_sku", "notes"):
        if field in changed:
            setattr(o, field, getattr(body, field))
    if "availability_status" in changed and body.availability_status is not None:
        o.availability_status = body.availability_status
    if changed:
        o.updated_by = tenant.user_id
        _flush_offer(db, tenant, o)
        _audit(db, tenant, "offer.updated", "supplier_offer", o.id, fields=sorted(changed))
    db.commit()
    return _offer_out(_load_offer_row(db, tenant, o.id), now())


@router.post("/offers/{offer_id}/replace", status_code=status.HTTP_201_CREATED)
def replace_offer(offer_id: uuid.UUID, body: ReplaceIn, tenant: WriterDep, db: DbDep) -> OfferOut:
    """New price from a date: the old offer ends where the new one starts."""
    row = _load_offer_row(db, tenant, offer_id)
    old: SupplierOffer = row[0]
    if row[5] is not None:
        raise AppError(
            409,
            "already_replaced",
            "This offer already has a newer price",
            {"existing_offer_id": str(row[5])},
        )
    start = body.valid_from or now()
    if start <= old.valid_from:
        raise AppError(422, "invalid_validity", "The new price must start after the old one")
    if body.valid_to is not None and body.valid_to <= start:
        raise AppError(422, "invalid_validity", "The end date must be after the start date")
    if old.valid_to is None or old.valid_to > start:
        old.valid_to = start
        old.updated_by = tenant.user_id
        db.flush()  # end the old offer before inserting the new one (no-overlap constraint)
    new = SupplierOffer(
        organization_id=old.organization_id,
        supplier_id=old.supplier_id,
        product_id=old.product_id,
        region_code=old.region_code,
        currency_code=old.currency_code,
        unit_price=body.unit_price,
        tax_included=old.tax_included if body.tax_included is None else body.tax_included,
        moq=old.moq,
        lead_time_days=old.lead_time_days,
        valid_from=start,
        valid_to=body.valid_to,
        availability_status=old.availability_status,
        source=body.source,
        supplier_sku=old.supplier_sku,
        notes=old.notes,
        replaces_offer_id=old.id,
        created_by=tenant.user_id,
        updated_by=tenant.user_id,
    )
    db.add(new)
    _flush_offer(db, tenant, new)
    _audit(
        db,
        tenant,
        "offer.replaced",
        "supplier_offer",
        new.id,
        replaces_offer_id=str(old.id),
        old_price=str(old.unit_price),
        new_price=str(new.unit_price),
        currency=new.currency_code,
    )
    db.commit()
    return _offer_out(_load_offer_row(db, tenant, new.id), now())
