"""Sites: the places where systems are installed. Each site belongs to one customer.

Sites are archived, never deleted, because projects and released designs point at them.
Writers are the CRM writers (owner, admin, sales, engineer); every member can read."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.orm import Session

from app.api.errors import AppError
from app.audit import record
from app.auth.deps import DbDep
from app.catalogue.visibility import like_pattern
from app.crm.customers import get_customer_row
from app.crm.paging import name_cursor, read_name_cursor
from app.crm.schemas import SiteIn, SiteOut, SitePageOut, SitePatch
from app.db.models import Customer, Site
from app.tenancy.context import TenantContext, TenantDep, require_role

router = APIRouter(prefix="/api/v1", tags=["sites"])

WRITERS = ("owner", "admin", "sales", "engineer")
WriterDep = Annotated[TenantContext, Depends(require_role(*WRITERS))]
PAGE_MAX = 100
_FIELDS = (
    "address_line1",
    "address_line2",
    "city",
    "region",
    "postal_code",
    "country_code",
    "latitude",
    "longitude",
    "utility_name",
    "grid_connection_type",
    "supply_phase",
    "sanctioned_load_kw",
    "consumer_number",
    "tariff_category",
    "monthly_consumption_kwh",
    "roof_type",
    "roof_area_m2",
    "building_height_m",
    "notes",
    "status",
)


def _audit(db: Session, tenant: TenantContext, action: str, rid: uuid.UUID, **meta: object) -> None:
    record(
        db,
        action=action,
        resource_type="site",
        resource_id=rid,
        organization_id=tenant.organization_id,
        actor_user_id=tenant.user_id,
        metadata=dict(meta),
    )


def _out(s: Site, customer_name: str) -> SiteOut:
    return SiteOut(
        id=s.id,
        customer_id=s.customer_id,
        customer_name=customer_name,
        name=s.name,
        address_line1=s.address_line1,
        address_line2=s.address_line2,
        city=s.city,
        region=s.region,
        postal_code=s.postal_code,
        country_code=s.country_code,
        latitude=s.latitude,
        longitude=s.longitude,
        timezone=s.timezone,
        utility_name=s.utility_name,
        grid_connection_type=s.grid_connection_type,
        supply_phase=s.supply_phase,
        sanctioned_load_kw=s.sanctioned_load_kw,
        consumer_number=s.consumer_number,
        tariff_category=s.tariff_category,
        monthly_consumption_kwh=s.monthly_consumption_kwh,
        roof_type=s.roof_type,
        roof_area_m2=s.roof_area_m2,
        building_height_m=s.building_height_m,
        notes=s.notes,
        status=s.status,
        created_at=s.created_at,
        updated_at=s.updated_at,
    )


def get_site_row(db: Session, tenant: TenantContext, sid: uuid.UUID) -> tuple[Site, str]:
    row = db.execute(
        select(Site, Customer.name)
        .join(Customer, Customer.id == Site.customer_id)
        .where(Site.id == sid, Site.organization_id == tenant.organization_id)
    ).first()
    if row is None:
        raise AppError(404, "not_found", "Site not found")
    return row[0], row[1]


def _check_location(s: Site) -> None:
    if (s.latitude is None) != (s.longitude is None):
        raise AppError(
            422, "invalid_location", "Give both latitude and longitude, or leave both empty"
        )


@router.get("/sites")
def list_sites(
    tenant: TenantDep,
    db: DbDep,
    q: Annotated[str | None, Query(max_length=100)] = None,
    customer_id: uuid.UUID | None = None,
    state: Annotated[str, Query(pattern="^(active|archived|all)$")] = "active",
    limit: Annotated[int, Query(ge=1, le=PAGE_MAX)] = 50,
    cursor: str | None = None,
) -> SitePageOut:
    stmt: Select[Site, str] = (
        select(Site, Customer.name)
        .join(Customer, Customer.id == Site.customer_id)
        .where(Site.organization_id == tenant.organization_id)
    )
    if state != "all":
        stmt = stmt.where(Site.status == state)
    if customer_id is not None:
        stmt = stmt.where(Site.customer_id == customer_id)
    if q:
        pat = like_pattern(q)
        stmt = stmt.where(
            or_(
                Site.name.ilike(pat, escape="\\"),
                Site.city.ilike(pat, escape="\\"),
                Site.address_line1.ilike(pat, escape="\\"),
                Site.consumer_number.ilike(pat, escape="\\"),
                Site.postal_code.ilike(pat, escape="\\"),
                Customer.name.ilike(pat, escape="\\"),
            )
        )
    if cursor:
        name, sid = read_name_cursor(cursor)
        key = func.lower(Site.name)
        stmt = stmt.where(or_(key > name, and_(key == name, Site.id > sid)))
    rows = db.execute(stmt.order_by(func.lower(Site.name), Site.id).limit(limit + 1)).all()
    items = [_out(s, cname) for s, cname in rows[:limit]]
    last = rows[limit - 1][0] if len(rows) > limit else None
    return SitePageOut(items=items, next_cursor=name_cursor(last.name, last.id) if last else None)


@router.post("/customers/{customer_id}/sites", status_code=status.HTTP_201_CREATED)
def create_site(customer_id: uuid.UUID, body: SiteIn, tenant: WriterDep, db: DbDep) -> SiteOut:
    c = get_customer_row(db, tenant, customer_id)
    if c.status != "active":
        raise AppError(409, "customer_archived", "Restore the customer before adding a site")
    s = Site(
        organization_id=tenant.organization_id,
        customer_id=c.id,
        name=body.name,
        created_by=tenant.user_id,
        **{f: getattr(body, f) for f in _FIELDS if f != "status"},
    )
    _check_location(s)
    db.add(s)
    db.flush()
    _audit(db, tenant, "site.created", s.id, customer_id=str(c.id))
    db.commit()
    db.refresh(s)
    return _out(s, c.name)


@router.get("/sites/{site_id}")
def get_site(site_id: uuid.UUID, tenant: TenantDep, db: DbDep) -> SiteOut:
    s, cname = get_site_row(db, tenant, site_id)
    return _out(s, cname)


@router.patch("/sites/{site_id}")
def update_site(site_id: uuid.UUID, body: SitePatch, tenant: WriterDep, db: DbDep) -> SiteOut:
    s, cname = get_site_row(db, tenant, site_id)
    changed = body.model_fields_set
    if "name" in changed:
        if not (body.name or "").strip():
            raise AppError(422, "invalid_name", "The site name is required")
        s.name = (body.name or "").strip()
    for field in ("country_code", "status"):
        if field in changed and getattr(body, field) is None:
            raise AppError(422, "invalid_value", f"{field} cannot be empty")
    for field in _FIELDS:
        if field in changed:
            setattr(s, field, getattr(body, field))
    _check_location(s)
    if changed:
        action = (
            "site.archived"
            if changed == {"status"} and body.status == "archived"
            else "site.updated"
        )
        _audit(db, tenant, action, s.id, fields=sorted(changed))
    db.commit()
    db.refresh(s)
    return _out(s, cname)
