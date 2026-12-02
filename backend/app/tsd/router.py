"""TSD stock: what a granted company sees, and the platform owner's access controls."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.errors import AppError
from app.api.schemas import StrictIn
from app.audit import record
from app.auth.deps import DbDep
from app.billing.platform import AdminDep
from app.db.models import (
    InventoryItem,
    Manufacturer,
    Organization,
    Product,
    TsdStockAccess,
    TsdStockSettings,
    User,
)
from app.tenancy.context import TenantDep
from app.tsd import service

router = APIRouter(tags=["tsd-stock"])


# ---------------------------------------------------------------- for companies
class StatusOut(BaseModel):
    available: bool  # this company may see TSD stock
    is_source: bool  # this company is TSD (its shared items are what others see)


class TsdItemOut(BaseModel):
    id: uuid.UUID
    product_id: uuid.UUID
    sku: str
    name: str
    manufacturer: str | None
    model: str | None
    unit_code: str
    on_hand: Decimal
    unit_price: Decimal | None
    currency_code: str


@router.get("/api/v1/tsd-stock/status")
def tsd_status(tenant: TenantDep, db: DbDep) -> StatusOut:
    a = service.access(db, tenant.organization_id)
    return StatusOut(available=a.allowed, is_source=a.is_source)


@router.get("/api/v1/tsd-stock")
def list_tsd_stock(
    tenant: TenantDep,
    db: DbDep,
    q: Annotated[str | None, Query(max_length=80)] = None,
    product_id: uuid.UUID | None = None,
) -> list[TsdItemOut]:
    if not service.access(db, tenant.organization_id).allowed:
        raise AppError(
            403,
            "tsd_stock_not_granted",
            "TSD stock is not available to this company. "
            "Ask Tanish Solar Design (TSD) to give you access.",
        )
    rows = service.items(db, tenant.organization_id, product_id=product_id)
    makers: dict[uuid.UUID, tuple[str | None, str | None]] = {}
    pids = list({r.product_id for r in rows})
    if pids:
        for p, m in db.execute(
            select(Product, Manufacturer)
            .outerjoin(Manufacturer, Manufacturer.id == Product.manufacturer_id)
            .where(Product.id.in_(pids))
        ):
            makers[p.id] = (m.name if m else None, p.model)
    out = []
    needle = (q or "").strip().lower()
    for r in rows:
        maker, model = makers.get(r.product_id, (None, None))
        hay = " ".join(x for x in (r.sku, r.name, maker, model) if x).lower()
        if needle and needle not in hay:
            continue
        out.append(
            TsdItemOut(
                id=r.id,
                product_id=r.product_id,
                sku=r.sku,
                name=r.name,
                manufacturer=maker,
                model=model,
                unit_code=r.unit_code,
                on_hand=r.on_hand,
                unit_price=r.unit_price,
                currency_code=r.currency_code,
            )
        )
    return out


# ---------------------------------------------------------------- platform owner
class CompanyAccess(BaseModel):
    organization_id: uuid.UUID
    name: str
    status: str
    is_source: bool
    granted: bool
    granted_at: datetime | None
    granted_by_name: str | None
    note: str | None


class HistoryRow(BaseModel):
    organization_name: str
    granted_at: datetime
    granted_by_name: str | None
    revoked_at: datetime | None
    revoked_by_name: str | None
    note: str | None


class PlatformTsdOut(BaseModel):
    source_organization_id: uuid.UUID | None
    source_name: str | None
    shared_items: int
    priced_items: int
    companies: list[CompanyAccess]
    history: list[HistoryRow]


def _platform_out(db: DbDep) -> PlatformTsdOut:
    src = service.source_org(db)
    grants = list(
        db.scalars(select(TsdStockAccess).order_by(TsdStockAccess.granted_at.desc()).limit(200))
    )
    uids = {g.granted_by for g in grants} | {g.revoked_by for g in grants if g.revoked_by}
    names = (
        {
            uid: name
            for uid, name in db.execute(select(User.id, User.full_name).where(User.id.in_(uids)))
        }
        if uids
        else {}
    )
    open_by_org = {g.organization_id: g for g in grants if g.revoked_at is None}
    orgs = list(db.scalars(select(Organization).order_by(Organization.name).limit(500)))
    org_names = {o.id: o.name for o in orgs}
    shared = priced = 0
    if src is not None:
        for it in db.scalars(
            select(InventoryItem).where(
                InventoryItem.organization_id == src,
                InventoryItem.shared,
                InventoryItem.is_active,
            )
        ):
            shared += 1
            priced += it.partner_price is not None
    history = [
        HistoryRow(
            organization_name=org_names.get(g.organization_id, "Unknown company"),
            granted_at=g.granted_at,
            granted_by_name=names.get(g.granted_by),
            revoked_at=g.revoked_at,
            revoked_by_name=names.get(g.revoked_by) if g.revoked_by else None,
            note=g.note,
        )
        for g in grants[:100]
    ]
    return PlatformTsdOut(
        source_organization_id=src,
        source_name=org_names.get(src) if src else None,
        shared_items=shared,
        priced_items=priced,
        companies=[
            CompanyAccess(
                organization_id=o.id,
                name=o.name,
                status=o.status,
                is_source=o.id == src,
                granted=o.id in open_by_org,
                granted_at=open_by_org[o.id].granted_at if o.id in open_by_org else None,
                granted_by_name=names.get(open_by_org[o.id].granted_by)
                if o.id in open_by_org
                else None,
                note=open_by_org[o.id].note if o.id in open_by_org else None,
            )
            for o in orgs
        ],
        history=history,
    )


@router.get("/api/v1/platform/tsd-stock")
def platform_tsd(admin: AdminDep, db: DbDep) -> PlatformTsdOut:
    return _platform_out(db)


class SourceIn(StrictIn):
    organization_id: uuid.UUID | None


@router.put("/api/v1/platform/tsd-stock/source")
def set_source(body: SourceIn, admin: AdminDep, db: DbDep) -> PlatformTsdOut:
    """Name the company whose stock is TSD stock (null switches TSD stock off for everyone)."""
    if body.organization_id is not None and db.get(Organization, body.organization_id) is None:
        raise AppError(404, "organization_not_found", "Company not found")
    row = db.get(TsdStockSettings, True, with_for_update=True)
    if row is None:  # pragma: no cover - the migration inserts it
        row = TsdStockSettings(id=True)
        db.add(row)
    before = row.source_organization_id
    row.source_organization_id = body.organization_id
    row.updated_by = admin.user.id
    record(
        db,
        action="tsd_stock.source_set",
        resource_type="tsd_stock",
        resource_id=body.organization_id,
        organization_id=None,
        actor_user_id=admin.user.id,
        metadata={
            "from": str(before) if before else None,
            "to": str(body.organization_id) if body.organization_id else None,
        },
    )
    db.commit()
    return _platform_out(db)


class GrantIn(StrictIn):
    note: str | None = Field(default=None, max_length=500)


@router.post(
    "/api/v1/platform/tsd-stock/companies/{org_id}/grant", status_code=status.HTTP_201_CREATED
)
def grant(org_id: uuid.UUID, body: GrantIn, admin: AdminDep, db: DbDep) -> PlatformTsdOut:
    if db.get(Organization, org_id) is None:
        raise AppError(404, "organization_not_found", "Company not found")
    if service.open_grant(db, org_id, lock=True) is not None:
        raise AppError(409, "already_granted", "This company can already see TSD stock")
    g = TsdStockAccess(
        organization_id=org_id,
        note=(body.note or "").strip() or None,
        granted_by=admin.user.id,
    )
    db.add(g)
    try:
        db.flush()
    except IntegrityError as e:  # a grant raced this one
        raise AppError(409, "already_granted", "This company can already see TSD stock") from e
    record(
        db,
        action="tsd_stock.access_granted",
        resource_type="tsd_stock_access",
        resource_id=g.id,
        organization_id=org_id,
        actor_user_id=admin.user.id,
        metadata={},
    )
    db.commit()
    return _platform_out(db)


@router.post("/api/v1/platform/tsd-stock/companies/{org_id}/revoke")
def revoke(org_id: uuid.UUID, admin: AdminDep, db: DbDep) -> PlatformTsdOut:
    g = service.open_grant(db, org_id, lock=True)
    if g is None:
        raise AppError(404, "not_granted", "This company does not have TSD stock access")
    g.revoked_at = datetime.now(UTC)
    g.revoked_by = admin.user.id
    record(
        db,
        action="tsd_stock.access_revoked",
        resource_type="tsd_stock_access",
        resource_id=g.id,
        organization_id=org_id,
        actor_user_id=admin.user.id,
        metadata={},
    )
    db.commit()
    return _platform_out(db)
