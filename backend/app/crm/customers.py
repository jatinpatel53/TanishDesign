"""Customers and their contacts.

Customers are always private to one organization. They are archived, never deleted, because
sites, projects and documents will point at them. Writers are owner, admin, sales and engineer;
every member can read. Audit events name the fields that changed, never personal data."""

import base64
import binascii
import json
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import Select, and_, func, or_, select, update
from sqlalchemy.orm import Session

from app.api.errors import AppError
from app.audit import record
from app.auth.deps import DbDep
from app.catalogue.visibility import like_pattern
from app.crm.schemas import (
    ContactIn,
    ContactOut,
    ContactPatch,
    CustomerIn,
    CustomerOut,
    CustomerPageOut,
    CustomerPatch,
    CustomerSummary,
)
from app.db.models import Customer, CustomerContact
from app.exports.csvfile import Cell, csv_response
from app.tenancy.context import TenantContext, TenantDep, require_role

router = APIRouter(prefix="/api/v1/customers", tags=["customers"])

WRITERS = ("owner", "admin", "sales", "engineer")
WriterDep = Annotated[TenantContext, Depends(require_role(*WRITERS))]
PAGE_MAX = 100
EXPORT_MAX_ROWS = 20000
_FIELDS = (
    "email",
    "phone",
    "gstin",
    "address_line1",
    "address_line2",
    "city",
    "region",
    "postal_code",
    "notes",
    "customer_type",
    "country_code",
    "status",
)


def _audit(db: Session, tenant: TenantContext, action: str, rid: uuid.UUID, **meta: object) -> None:
    record(
        db,
        action=action,
        resource_type="customer",
        resource_id=rid,
        organization_id=tenant.organization_id,
        actor_user_id=tenant.user_id,
        metadata=dict(meta),
    )


def _cursor(name: str, cid: uuid.UUID) -> str:
    raw = json.dumps([name.lower(), str(cid)]).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _uncursor(cursor: str) -> tuple[str, uuid.UUID]:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        name, cid = json.loads(raw)
        return str(name), uuid.UUID(cid)
    except (binascii.Error, ValueError, TypeError) as exc:
        raise AppError(422, "invalid_cursor", "The cursor is not valid") from exc


def _get(db: Session, tenant: TenantContext, cid: uuid.UUID) -> Customer:
    c = db.scalar(
        select(Customer).where(
            Customer.id == cid, Customer.organization_id == tenant.organization_id
        )
    )
    if c is None:
        raise AppError(404, "not_found", "Customer not found")
    return c


def _contacts(db: Session, c: Customer) -> list[CustomerContact]:
    return list(
        db.scalars(
            select(CustomerContact)
            .where(CustomerContact.customer_id == c.id)
            .order_by(CustomerContact.is_primary.desc(), CustomerContact.name)
        )
    )


def _contact_out(k: CustomerContact) -> ContactOut:
    return ContactOut(
        id=k.id,
        name=k.name,
        designation=k.designation,
        email=k.email,
        phone=k.phone,
        is_primary=k.is_primary,
    )


def _out(db: Session, c: Customer) -> CustomerOut:
    return CustomerOut(
        id=c.id,
        name=c.name,
        customer_type=c.customer_type,
        email=c.email,
        phone=c.phone,
        gstin=c.gstin,
        address_line1=c.address_line1,
        address_line2=c.address_line2,
        city=c.city,
        region=c.region,
        postal_code=c.postal_code,
        country_code=c.country_code,
        notes=c.notes,
        status=c.status,
        created_at=c.created_at,
        updated_at=c.updated_at,
        contacts=[_contact_out(k) for k in _contacts(db, c)],
    )


def _check_duplicate(
    db: Session,
    tenant: TenantContext,
    email: str | None,
    gstin: str | None,
    exclude: uuid.UUID | None,
) -> None:
    conds = []
    if email:
        conds.append(Customer.email == email)
    if gstin:
        conds.append(Customer.gstin == gstin)
    if not conds:
        return
    stmt = select(Customer.id, Customer.name).where(
        Customer.organization_id == tenant.organization_id, or_(*conds)
    )
    if exclude is not None:
        stmt = stmt.where(Customer.id != exclude)
    dup = db.execute(stmt.limit(1)).first()
    if dup is not None:
        raise AppError(
            409,
            "duplicate_customer",
            f"{dup.name} already has this email or GSTIN",
            {"existing_customer_id": str(dup.id), "existing_customer_name": dup.name},
        )


def _clear_primary(db: Session, customer_id: uuid.UUID, keep: uuid.UUID | None) -> None:
    stmt = update(CustomerContact).where(
        CustomerContact.customer_id == customer_id, CustomerContact.is_primary.is_(True)
    )
    if keep is not None:
        stmt = stmt.where(CustomerContact.id != keep)
    db.execute(stmt.values(is_primary=False))
    db.flush()


def _primary_name() -> Select[str]:
    return (
        select(CustomerContact.name)
        .where(CustomerContact.customer_id == Customer.id, CustomerContact.is_primary.is_(True))
        .limit(1)
    )


def _search(stmt: Select, q: str | None, state: str) -> Select:  # type: ignore[type-arg]
    if state != "all":
        stmt = stmt.where(Customer.status == state)
    if q:
        pat = like_pattern(q)
        contact_match = (
            select(CustomerContact.id)
            .where(
                CustomerContact.customer_id == Customer.id,
                or_(
                    CustomerContact.name.ilike(pat, escape="\\"),
                    CustomerContact.email.ilike(pat, escape="\\"),
                    CustomerContact.phone.ilike(pat, escape="\\"),
                ),
            )
            .exists()
        )
        stmt = stmt.where(
            or_(
                Customer.name.ilike(pat, escape="\\"),
                Customer.email.ilike(pat, escape="\\"),
                Customer.phone.ilike(pat, escape="\\"),
                Customer.city.ilike(pat, escape="\\"),
                Customer.gstin.ilike(pat, escape="\\"),
                contact_match,
            )
        )
    return stmt


# ---------------------------------------------------------------- customers
@router.get("")
def list_customers(
    tenant: TenantDep,
    db: DbDep,
    q: Annotated[str | None, Query(max_length=100)] = None,
    state: Annotated[str, Query(pattern="^(active|archived|all)$")] = "active",
    limit: Annotated[int, Query(ge=1, le=PAGE_MAX)] = 50,
    cursor: str | None = None,
) -> CustomerPageOut:
    stmt = select(Customer, _primary_name().scalar_subquery()).where(
        Customer.organization_id == tenant.organization_id
    )
    stmt = _search(stmt, q, state)
    if cursor:
        name, cid = _uncursor(cursor)
        key = func.lower(Customer.name)
        stmt = stmt.where(or_(key > name, and_(key == name, Customer.id > cid)))
    rows = db.execute(stmt.order_by(func.lower(Customer.name), Customer.id).limit(limit + 1)).all()
    items = [
        CustomerSummary(
            id=c.id,
            name=c.name,
            customer_type=c.customer_type,
            email=c.email,
            phone=c.phone,
            city=c.city,
            region=c.region,
            status=c.status,
            primary_contact=pc,
            created_at=c.created_at,
        )
        for c, pc in rows[:limit]
    ]
    nxt = _cursor(rows[limit - 1][0].name, rows[limit - 1][0].id) if len(rows) > limit else None
    return CustomerPageOut(items=items, next_cursor=nxt)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_customer(
    body: CustomerIn, tenant: WriterDep, db: DbDep, force: bool = False
) -> CustomerOut:
    """`force=true` creates the customer even when another one has the same email or GSTIN."""
    if not force:
        _check_duplicate(db, tenant, body.email, body.gstin, None)
    c = Customer(
        organization_id=tenant.organization_id,
        name=body.name,
        customer_type=body.customer_type,
        email=body.email,
        phone=body.phone,
        gstin=body.gstin,
        address_line1=body.address_line1,
        address_line2=body.address_line2,
        city=body.city,
        region=body.region,
        postal_code=body.postal_code,
        country_code=body.country_code,
        notes=body.notes,
        created_by=tenant.user_id,
    )
    db.add(c)
    db.flush()
    if body.primary_contact is not None:
        pc = body.primary_contact
        db.add(
            CustomerContact(
                organization_id=tenant.organization_id,
                customer_id=c.id,
                name=pc.name,
                designation=pc.designation,
                email=pc.email,
                phone=pc.phone,
                is_primary=True,
            )
        )
    _audit(db, tenant, "customer.created", c.id, customer_type=c.customer_type)
    db.commit()
    db.refresh(c)
    return _out(db, c)


@router.get("/export.csv")
def export_customers(
    tenant: TenantDep,
    db: DbDep,
    q: Annotated[str | None, Query(max_length=100)] = None,
    state: Annotated[str, Query(pattern="^(active|archived|all)$")] = "active",
) -> Response:
    """Customer list as CSV. Audited, because it is personal data."""
    if tenant.role == "viewer":
        raise AppError(403, "forbidden", "Your role does not allow exporting customers")
    stmt = select(Customer, _primary_name().scalar_subquery()).where(
        Customer.organization_id == tenant.organization_id
    )
    rows = db.execute(
        _search(stmt, q, state).order_by(func.lower(Customer.name)).limit(EXPORT_MAX_ROWS + 1)
    ).all()
    if len(rows) > EXPORT_MAX_ROWS:
        raise AppError(
            422, "export_too_large", f"More than {EXPORT_MAX_ROWS} customers match. Narrow it."
        )
    header = [
        "name",
        "customer_type",
        "primary_contact",
        "email",
        "phone",
        "gstin",
        "address_line1",
        "address_line2",
        "city",
        "region",
        "postal_code",
        "country_code",
        "status",
        "created_at",
        "customer_id",
    ]
    out: list[list[Cell]] = [
        [
            c.name,
            c.customer_type,
            pc,
            c.email,
            c.phone,
            c.gstin,
            c.address_line1,
            c.address_line2,
            c.city,
            c.region,
            c.postal_code,
            c.country_code,
            c.status,
            c.created_at,
            str(c.id),
        ]
        for c, pc in rows
    ]
    record(
        db,
        action="customers.exported",
        resource_type="customer",
        resource_id=None,
        organization_id=tenant.organization_id,
        actor_user_id=tenant.user_id,
        metadata={"rows": len(out), "state": state},
    )
    db.commit()
    return csv_response("customers.csv", header, out)


@router.get("/{customer_id}")
def get_customer(customer_id: uuid.UUID, tenant: TenantDep, db: DbDep) -> CustomerOut:
    return _out(db, _get(db, tenant, customer_id))


@router.patch("/{customer_id}")
def update_customer(
    customer_id: uuid.UUID,
    body: CustomerPatch,
    tenant: WriterDep,
    db: DbDep,
    force: bool = False,
) -> CustomerOut:
    c = _get(db, tenant, customer_id)
    changed = body.model_fields_set
    if "name" in changed:
        if not (body.name or "").strip():
            raise AppError(422, "invalid_name", "The customer name is required")
        c.name = (body.name or "").strip()
    for field in ("customer_type", "country_code", "status"):
        if field in changed and getattr(body, field) is None:
            raise AppError(422, "invalid_value", f"{field} cannot be empty")
    if not force and ({"email", "gstin"} & changed):
        _check_duplicate(
            db,
            tenant,
            body.email if "email" in changed else None,
            body.gstin if "gstin" in changed else None,
            c.id,
        )
    for field in _FIELDS:
        if field in changed:
            setattr(c, field, getattr(body, field))
    if changed:
        action = (
            "customer.archived"
            if changed == {"status"} and body.status == "archived"
            else "customer.updated"
        )
        _audit(db, tenant, action, c.id, fields=sorted(changed))
    db.commit()
    db.refresh(c)
    return _out(db, c)


# ---------------------------------------------------------------- contacts
def _get_contact(db: Session, c: Customer, contact_id: uuid.UUID) -> CustomerContact:
    k = db.scalar(
        select(CustomerContact).where(
            CustomerContact.id == contact_id, CustomerContact.customer_id == c.id
        )
    )
    if k is None:
        raise AppError(404, "not_found", "Contact not found")
    return k


@router.post("/{customer_id}/contacts", status_code=status.HTTP_201_CREATED)
def add_contact(
    customer_id: uuid.UUID, body: ContactIn, tenant: WriterDep, db: DbDep
) -> ContactOut:
    c = _get(db, tenant, customer_id)
    has_primary = db.scalar(
        select(CustomerContact.id).where(
            CustomerContact.customer_id == c.id, CustomerContact.is_primary.is_(True)
        )
    )
    make_primary = body.is_primary or has_primary is None
    if make_primary:
        _clear_primary(db, c.id, None)
    k = CustomerContact(
        organization_id=tenant.organization_id,
        customer_id=c.id,
        name=body.name,
        designation=body.designation,
        email=body.email,
        phone=body.phone,
        is_primary=make_primary,
    )
    db.add(k)
    db.flush()
    _audit(db, tenant, "customer.contact_added", c.id, contact_id=str(k.id))
    db.commit()
    db.refresh(k)
    return _contact_out(k)


@router.patch("/{customer_id}/contacts/{contact_id}")
def update_contact(
    customer_id: uuid.UUID,
    contact_id: uuid.UUID,
    body: ContactPatch,
    tenant: WriterDep,
    db: DbDep,
) -> ContactOut:
    c = _get(db, tenant, customer_id)
    k = _get_contact(db, c, contact_id)
    changed = body.model_fields_set
    if "name" in changed:
        if not (body.name or "").strip():
            raise AppError(422, "invalid_name", "The contact name is required")
        k.name = (body.name or "").strip()
    for field in ("designation", "email", "phone"):
        if field in changed:
            setattr(k, field, getattr(body, field))
    if "is_primary" in changed and body.is_primary:
        _clear_primary(db, c.id, k.id)
        k.is_primary = True
    if changed:
        _audit(
            db,
            tenant,
            "customer.contact_updated",
            c.id,
            contact_id=str(k.id),
            fields=sorted(changed),
        )
    db.commit()
    db.refresh(k)
    return _contact_out(k)


@router.delete("/{customer_id}/contacts/{contact_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_contact(
    customer_id: uuid.UUID, contact_id: uuid.UUID, tenant: WriterDep, db: DbDep
) -> Response:
    c = _get(db, tenant, customer_id)
    k = _get_contact(db, c, contact_id)
    was_primary = k.is_primary
    db.delete(k)
    db.flush()
    if was_primary:  # the oldest remaining contact becomes primary
        nxt = db.scalar(
            select(CustomerContact)
            .where(CustomerContact.customer_id == c.id)
            .order_by(CustomerContact.created_at)
            .limit(1)
        )
        if nxt is not None:
            nxt.is_primary = True
    _audit(db, tenant, "customer.contact_removed", c.id, contact_id=str(contact_id))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
