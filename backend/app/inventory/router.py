"""Inventory API: warehouses, stock items, stock movements (Phase 7.4).

Stock only changes by posting a movement. The database keeps the ledger append-only, updates the
balance in the same transaction and refuses anything that would take stock below zero, so the
rules hold even for code that bypasses this module. Mistakes are corrected by reversal.
Every member can read stock; owners, admins, warehouse and procurement staff can post."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.api.errors import AppError
from app.api.pagination import decode_cursor, encode_cursor
from app.api.schemas import StrictIn
from app.audit import record
from app.auth.deps import DbDep
from app.catalogue.visibility import like_pattern, product_visible
from app.db.models import (
    InventoryItem,
    Manufacturer,
    Product,
    StockBalance,
    StockMovement,
    User,
    Warehouse,
)
from app.jnm import service as jnm
from app.tenancy.context import TenantContext, TenantDep, require_role

router = APIRouter(prefix="/api/v1/inventory", tags=["inventory"])

WRITERS = ("owner", "admin", "warehouse", "procurement")
WriterDep = Annotated[TenantContext, Depends(require_role(*WRITERS))]
UnitCode = Literal["nos", "set", "m", "kg", "lot"]
Qty = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=3)]
SignedQty = Annotated[Decimal, Field(max_digits=14, decimal_places=3)]
IdemKey = Annotated[str, Field(min_length=8, max_length=80, pattern=r"^[A-Za-z0-9_.:-]+$")]


def _audit(
    db: Session, tenant: TenantContext, action: str, rtype: str, rid: uuid.UUID, **meta: object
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


def _constraint(e: DBAPIError) -> str | None:
    diag = getattr(e.orig, "diag", None)
    return getattr(diag, "constraint_name", None)


# ---------------------------------------------------------------- warehouses
class WarehouseIn(StrictIn):
    code: str = Field(pattern=r"^[A-Z0-9][A-Z0-9-]{0,19}$")
    name: str = Field(min_length=1, max_length=120)
    city: str | None = Field(default=None, max_length=80)
    state: str | None = Field(default=None, max_length=80)


class WarehousePatch(StrictIn):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    city: str | None = Field(default=None, max_length=80)
    state: str | None = Field(default=None, max_length=80)
    is_active: bool | None = None


class WarehouseOut(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    city: str | None
    state: str | None
    is_active: bool
    created_at: datetime


def _warehouse(db: Session, tenant: TenantContext, wid: uuid.UUID) -> Warehouse:
    w = db.get(Warehouse, wid)
    if w is None or w.organization_id != tenant.organization_id:
        raise AppError(404, "warehouse_not_found", "Warehouse not found")
    return w


@router.get("/warehouses")
def list_warehouses(tenant: TenantDep, db: DbDep) -> list[WarehouseOut]:
    rows = db.scalars(
        select(Warehouse)
        .where(Warehouse.organization_id == tenant.organization_id)
        .order_by(Warehouse.is_active.desc(), Warehouse.code)
    )
    return [WarehouseOut.model_validate(w, from_attributes=True) for w in rows]


@router.post("/warehouses", status_code=status.HTTP_201_CREATED)
def create_warehouse(body: WarehouseIn, tenant: WriterDep, db: DbDep) -> WarehouseOut:
    w = Warehouse(
        organization_id=tenant.organization_id, created_by=tenant.user_id, **body.model_dump()
    )
    db.add(w)
    try:
        db.flush()
    except IntegrityError as e:
        raise AppError(409, "warehouse_code_taken", "A warehouse with this code exists") from e
    _audit(db, tenant, "inventory.warehouse_created", "warehouse", w.id, code=w.code)
    db.commit()
    db.refresh(w)
    return WarehouseOut.model_validate(w, from_attributes=True)


@router.patch("/warehouses/{warehouse_id}")
def update_warehouse(
    warehouse_id: uuid.UUID, body: WarehousePatch, tenant: WriterDep, db: DbDep
) -> WarehouseOut:
    w = _warehouse(db, tenant, warehouse_id)
    changed = body.model_fields_set
    if "name" in changed and body.name is None:
        raise AppError(422, "invalid_value", "name cannot be empty")
    if body.is_active is False:
        stock = db.scalar(
            select(func.coalesce(func.sum(StockBalance.on_hand), 0)).where(
                StockBalance.warehouse_id == w.id
            )
        )
        if stock and Decimal(stock) > 0:
            raise AppError(
                409,
                "warehouse_has_stock",
                "Move or issue the stock in this warehouse before closing it",
            )
    for f in changed:
        setattr(w, f, getattr(body, f))
    _audit(db, tenant, "inventory.warehouse_updated", "warehouse", w.id, fields=sorted(changed))
    db.commit()
    db.refresh(w)
    return WarehouseOut.model_validate(w, from_attributes=True)


# ---------------------------------------------------------------- items
class ItemIn(StrictIn):
    product_id: uuid.UUID | None = None
    sku: str = Field(min_length=1, max_length=60)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    unit_code: UnitCode = "nos"
    reorder_level: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=3)

    @model_validator(mode="after")
    def _named(self) -> ItemIn:
        if self.product_id is None and self.name is None:
            raise ValueError("give a catalogue product or a name")
        return self


class ItemPatch(StrictIn):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    reorder_level: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=3)
    is_active: bool | None = None
    # JNM's own company only (owner or admin): show the item to granted companies, and its price.
    shared: bool | None = None
    partner_price: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=6)


class BalanceOut(BaseModel):
    warehouse_id: uuid.UUID
    warehouse_code: str
    warehouse_name: str
    on_hand: Decimal


class ItemOut(BaseModel):
    id: uuid.UUID
    product_id: uuid.UUID | None
    sku: str
    name: str
    unit_code: str
    reorder_level: Decimal | None
    is_active: bool
    shared: bool
    partner_price: Decimal | None
    on_hand: Decimal
    below_reorder: bool
    balances: list[BalanceOut]
    created_at: datetime


def _item(db: Session, tenant: TenantContext, item_id: uuid.UUID) -> InventoryItem:
    it = db.get(InventoryItem, item_id)
    if it is None or it.organization_id != tenant.organization_id:
        raise AppError(404, "item_not_found", "Stock item not found")
    return it


def _items_out(db: Session, items: list[InventoryItem]) -> list[ItemOut]:
    ids = [i.id for i in items]
    by_item: dict[uuid.UUID, list[BalanceOut]] = {i: [] for i in ids}
    if ids:
        for b, w in db.execute(
            select(StockBalance, Warehouse)
            .join(Warehouse, Warehouse.id == StockBalance.warehouse_id)
            .where(StockBalance.item_id.in_(ids))
            .order_by(Warehouse.code)
        ):
            if b.on_hand != 0 or w.is_active:
                by_item[b.item_id].append(
                    BalanceOut(
                        warehouse_id=w.id,
                        warehouse_code=w.code,
                        warehouse_name=w.name,
                        on_hand=b.on_hand,
                    )
                )
    out = []
    for i in items:
        total = sum((b.on_hand for b in by_item[i.id]), Decimal(0))
        out.append(
            ItemOut(
                id=i.id,
                product_id=i.product_id,
                sku=i.sku,
                name=i.name,
                unit_code=i.unit_code,
                reorder_level=i.reorder_level,
                is_active=i.is_active,
                shared=i.shared,
                partner_price=i.partner_price,
                on_hand=total,
                below_reorder=i.reorder_level is not None and total < i.reorder_level,
                balances=by_item[i.id],
                created_at=i.created_at,
            )
        )
    return out


@router.get("/items")
def list_items(
    tenant: TenantDep,
    db: DbDep,
    q: Annotated[str | None, Query(max_length=80)] = None,
    include_inactive: bool = False,
) -> list[ItemOut]:
    stmt = select(InventoryItem).where(InventoryItem.organization_id == tenant.organization_id)
    if not include_inactive:
        stmt = stmt.where(InventoryItem.is_active)
    if q:
        pat = like_pattern(q)
        stmt = stmt.where(
            or_(
                InventoryItem.sku.ilike(pat, escape="\\"),
                InventoryItem.name.ilike(pat, escape="\\"),
            )
        )
    items = list(db.scalars(stmt.order_by(InventoryItem.sku).limit(500)))
    return _items_out(db, items)


@router.get("/items/{item_id}")
def get_item(item_id: uuid.UUID, tenant: TenantDep, db: DbDep) -> ItemOut:
    return _items_out(db, [_item(db, tenant, item_id)])[0]


@router.post("/items", status_code=status.HTTP_201_CREATED)
def create_item(body: ItemIn, tenant: WriterDep, db: DbDep) -> ItemOut:
    name = body.name
    if body.product_id is not None:
        row = db.execute(
            select(Product, Manufacturer)
            .outerjoin(Manufacturer, Manufacturer.id == Product.manufacturer_id)
            .where(Product.id == body.product_id, product_visible(tenant.organization_id))
        ).first()
        if row is None:
            raise AppError(422, "product_not_found", "That catalogue product is not available")
        p, m = row
        name = name or " ".join(x for x in (m.name if m else None, p.model) if x)
    it = InventoryItem(
        organization_id=tenant.organization_id,
        product_id=body.product_id,
        sku=body.sku.strip(),
        name=(name or "").strip(),
        unit_code=body.unit_code,
        reorder_level=body.reorder_level,
        created_by=tenant.user_id,
    )
    db.add(it)
    try:
        db.flush()
    except IntegrityError as e:
        which = "product" if "product" in str(e.orig) else "SKU"
        raise AppError(409, "item_exists", f"A stock item with this {which} already exists") from e
    _audit(db, tenant, "inventory.item_created", "inventory_item", it.id, sku=it.sku)
    db.commit()
    db.refresh(it)
    return _items_out(db, [it])[0]


@router.patch("/items/{item_id}")
def update_item(item_id: uuid.UUID, body: ItemPatch, tenant: WriterDep, db: DbDep) -> ItemOut:
    it = _item(db, tenant, item_id)
    changed = body.model_fields_set
    if "name" in changed and body.name is None:
        raise AppError(422, "invalid_value", "name cannot be empty")
    if changed & {"shared", "partner_price"}:
        if not jnm.access(db, tenant.organization_id).is_source:
            raise AppError(
                403, "not_jnm_source", "Only JNM's own company can share stock with other companies"
            )
        if tenant.role not in ("owner", "admin"):
            raise AppError(403, "forbidden", "Only an owner or admin can share stock or set prices")
        if "shared" in changed and body.shared is None:
            raise AppError(422, "invalid_value", "shared must be true or false")
        if body.shared and it.product_id is None:
            raise AppError(
                422,
                "product_required",
                "Only stock items linked to a catalogue product can be shared",
            )
    for f in changed:
        setattr(it, f, getattr(body, f))
    _audit(db, tenant, "inventory.item_updated", "inventory_item", it.id, fields=sorted(changed))
    db.commit()
    db.refresh(it)
    return _items_out(db, [it])[0]


# ---------------------------------------------------------------- movements
class MovementIn(StrictIn):
    warehouse_id: uuid.UUID
    item_id: uuid.UUID
    kind: Literal["receipt", "issue", "adjustment"]
    quantity: SignedQty = Field(
        description="Receipts and issues: a positive amount. Adjustments: signed (+ found, - lost)."
    )
    unit_cost: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=6)
    currency_code: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    reference: str | None = Field(default=None, max_length=120)
    note: str | None = Field(default=None, max_length=500)
    idempotency_key: IdemKey | None = None

    @model_validator(mode="after")
    def _rules(self) -> MovementIn:
        if self.quantity == 0:
            raise ValueError("quantity cannot be zero")
        if self.kind != "adjustment" and self.quantity < 0:
            raise ValueError("give receipts and issues as a positive quantity")
        if self.kind == "adjustment" and not (self.note and self.note.strip()):
            raise ValueError("say why stock is being adjusted")
        if (self.unit_cost is None) != (self.currency_code is None):
            raise ValueError("give unit cost and currency together")
        if self.unit_cost is not None and self.kind != "receipt":
            raise ValueError("unit cost is recorded on receipts only")
        return self


class TransferIn(StrictIn):
    item_id: uuid.UUID
    from_warehouse_id: uuid.UUID
    to_warehouse_id: uuid.UUID
    quantity: Qty
    reference: str | None = Field(default=None, max_length=120)
    note: str | None = Field(default=None, max_length=500)
    idempotency_key: IdemKey | None = None


class ReverseIn(StrictIn):
    note: str = Field(min_length=3, max_length=500)
    idempotency_key: IdemKey | None = None


class MovementOut(BaseModel):
    id: uuid.UUID
    warehouse_id: uuid.UUID
    warehouse_code: str
    item_id: uuid.UUID
    item_sku: str
    item_name: str
    unit_code: str
    kind: str
    quantity: Decimal
    balance_after: Decimal
    unit_cost: Decimal | None
    currency_code: str | None
    reference: str | None
    note: str | None
    transfer_id: uuid.UUID | None
    reverses_id: uuid.UUID | None
    reversed_by_id: uuid.UUID | None
    created_by_name: str
    created_at: datetime


class MovementPageOut(BaseModel):
    items: list[MovementOut]
    next_cursor: str | None


class PostedOut(BaseModel):
    movements: list[MovementOut]
    replayed: bool


def _movements_out(db: Session, rows: list[StockMovement]) -> list[MovementOut]:
    if not rows:
        return []
    wh = {
        w.id: w
        for w in db.scalars(
            select(Warehouse).where(Warehouse.id.in_({r.warehouse_id for r in rows}))
        )
    }
    items = {
        i.id: i
        for i in db.scalars(
            select(InventoryItem).where(InventoryItem.id.in_({r.item_id for r in rows}))
        )
    }
    users = dict(
        db.execute(
            select(User.id, User.full_name).where(User.id.in_({r.created_by for r in rows}))
        ).all()
    )
    reversed_by = dict(
        db.execute(
            select(StockMovement.reverses_id, StockMovement.id).where(
                StockMovement.reverses_id.in_([r.id for r in rows])
            )
        ).all()
    )
    return [
        MovementOut(
            id=r.id,
            warehouse_id=r.warehouse_id,
            warehouse_code=wh[r.warehouse_id].code,
            item_id=r.item_id,
            item_sku=items[r.item_id].sku,
            item_name=items[r.item_id].name,
            unit_code=items[r.item_id].unit_code,
            kind=r.kind,
            quantity=r.quantity,
            balance_after=r.balance_after,
            unit_cost=r.unit_cost,
            currency_code=r.currency_code,
            reference=r.reference,
            note=r.note,
            transfer_id=r.transfer_id,
            reverses_id=r.reverses_id,
            reversed_by_id=reversed_by.get(r.id),
            created_by_name=users.get(r.created_by, ""),
            created_at=r.created_at,
        )
        for r in rows
    ]


def _replay(db: Session, tenant: TenantContext, key: str | None) -> PostedOut | None:
    if key is None:
        return None
    rows = list(
        db.scalars(
            select(StockMovement)
            .where(
                StockMovement.organization_id == tenant.organization_id,
                or_(
                    StockMovement.idempotency_key == key,
                    StockMovement.idempotency_key == f"{key}:in",
                ),
            )
            .order_by(StockMovement.created_at)
        )
    )
    return PostedOut(movements=_movements_out(db, rows), replayed=True) if rows else None


def post_movements(db: Session, rows: list[StockMovement]) -> None:
    """Insert in order; the database updates balances and refuses negative stock."""
    try:
        for r in rows:
            db.add(r)
            db.flush()
    except DBAPIError as e:
        c = _constraint(e)
        if c == "ck_stock_not_negative":
            raise AppError(
                409,
                "insufficient_stock",
                "There is not enough stock in that warehouse for this movement",
            ) from e
        if c and "idempotency" in c:
            raise AppError(
                409, "duplicate_request", "This movement was already posted; reload to see it"
            ) from e
        if c == "stock_movements_reverses_id_key":
            raise AppError(409, "already_reversed", "This movement was already reversed") from e
        if c == "ck_po_line_received_within_order":
            raise AppError(
                409, "over_receipt", "That is more than is still outstanding on the order"
            ) from e
        if c == "ck_po_open_for_receipt":
            raise AppError(409, "order_not_open", "That purchase order is not open") from e
        raise
    for r in rows:
        db.refresh(r)


@router.post("/movements", status_code=status.HTTP_201_CREATED)
def post_movement(body: MovementIn, tenant: WriterDep, db: DbDep) -> PostedOut:
    if (done := _replay(db, tenant, body.idempotency_key)) is not None:
        return done
    w = _warehouse(db, tenant, body.warehouse_id)
    it = _item(db, tenant, body.item_id)
    if not w.is_active or not it.is_active:
        raise AppError(409, "inactive", "That warehouse or item is closed")
    qty = -body.quantity if body.kind == "issue" else body.quantity
    m = StockMovement(
        organization_id=tenant.organization_id,
        warehouse_id=w.id,
        item_id=it.id,
        kind=body.kind,
        quantity=qty,
        unit_cost=body.unit_cost,
        currency_code=body.currency_code,
        reference=body.reference,
        note=body.note.strip() if body.note else None,
        idempotency_key=body.idempotency_key,
        created_by=tenant.user_id,
    )
    post_movements(db, [m])
    _audit(
        db, tenant, "inventory.movement_posted", "stock_movement", m.id,
        kind=m.kind, item=it.sku, warehouse=w.code, quantity=str(m.quantity),
    )  # fmt: skip
    db.commit()
    return PostedOut(movements=_movements_out(db, [m]), replayed=False)


@router.post("/transfers", status_code=status.HTTP_201_CREATED)
def post_transfer(body: TransferIn, tenant: WriterDep, db: DbDep) -> PostedOut:
    if (done := _replay(db, tenant, body.idempotency_key)) is not None:
        return done
    if body.from_warehouse_id == body.to_warehouse_id:
        raise AppError(422, "same_warehouse", "Choose two different warehouses")
    src = _warehouse(db, tenant, body.from_warehouse_id)
    dst = _warehouse(db, tenant, body.to_warehouse_id)
    it = _item(db, tenant, body.item_id)
    if not (src.is_active and dst.is_active and it.is_active):
        raise AppError(409, "inactive", "That warehouse or item is closed")
    tid = uuid.uuid4()
    common = {
        "organization_id": tenant.organization_id,
        "item_id": it.id,
        "transfer_id": tid,
        "reference": body.reference,
        "note": body.note,
        "created_by": tenant.user_id,
    }
    out_m = StockMovement(
        warehouse_id=src.id, kind="transfer_out", quantity=-body.quantity,
        idempotency_key=body.idempotency_key, **common,
    )  # fmt: skip
    in_m = StockMovement(
        warehouse_id=dst.id, kind="transfer_in", quantity=body.quantity,
        idempotency_key=f"{body.idempotency_key}:in" if body.idempotency_key else None, **common,
    )  # fmt: skip
    post_movements(db, [out_m, in_m])
    _audit(
        db, tenant, "inventory.transfer_posted", "stock_movement", out_m.id,
        item=it.sku, source=src.code, destination=dst.code, quantity=str(body.quantity),
    )  # fmt: skip
    db.commit()
    return PostedOut(movements=_movements_out(db, [out_m, in_m]), replayed=False)


@router.post("/movements/{movement_id}/reverse", status_code=status.HTTP_201_CREATED)
def reverse_movement(
    movement_id: uuid.UUID, body: ReverseIn, tenant: WriterDep, db: DbDep
) -> PostedOut:
    if (done := _replay(db, tenant, body.idempotency_key)) is not None:
        return done
    m = db.get(StockMovement, movement_id)
    if m is None or m.organization_id != tenant.organization_id:
        raise AppError(404, "movement_not_found", "Stock movement not found")
    if m.kind == "reversal":
        raise AppError(409, "cannot_reverse_reversal", "A reversal cannot itself be reversed")
    # A transfer is undone as a whole: take the stock back out of the destination first.
    legs = [m]
    if m.transfer_id is not None:
        legs = list(
            db.scalars(
                select(StockMovement)
                .where(
                    StockMovement.organization_id == tenant.organization_id,
                    StockMovement.transfer_id == m.transfer_id,
                )
                .order_by(StockMovement.quantity.desc())
            )
        )
    if db.scalar(
        select(StockMovement.id).where(StockMovement.reverses_id.in_([leg.id for leg in legs]))
    ):
        raise AppError(409, "already_reversed", "This movement was already reversed")
    rows = [
        StockMovement(
            organization_id=tenant.organization_id,
            warehouse_id=leg.warehouse_id,
            item_id=leg.item_id,
            kind="reversal",
            quantity=-leg.quantity,
            reverses_id=leg.id,
            reference=leg.reference,
            note=body.note.strip(),
            idempotency_key=(
                None
                if body.idempotency_key is None
                else body.idempotency_key + ("" if n == 0 else ":in")
            ),
            created_by=tenant.user_id,
        )
        for n, leg in enumerate(legs)
    ]
    post_movements(db, rows)
    _audit(
        db, tenant, "inventory.movement_reversed", "stock_movement", m.id,
        reversals=[str(r.id) for r in rows],
    )  # fmt: skip
    db.commit()
    return PostedOut(movements=_movements_out(db, rows), replayed=False)


@router.get("/movements")
def list_movements(
    tenant: TenantDep,
    db: DbDep,
    item_id: uuid.UUID | None = None,
    warehouse_id: uuid.UUID | None = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> MovementPageOut:
    stmt = select(StockMovement).where(StockMovement.organization_id == tenant.organization_id)
    if item_id:
        stmt = stmt.where(StockMovement.item_id == item_id)
    if warehouse_id:
        stmt = stmt.where(StockMovement.warehouse_id == warehouse_id)
    if cursor:
        ts, rid = decode_cursor(cursor)
        stmt = stmt.where(
            or_(
                StockMovement.created_at < ts,
                and_(StockMovement.created_at == ts, StockMovement.id < rid),
            )
        )
    rows = list(
        db.scalars(
            stmt.order_by(StockMovement.created_at.desc(), StockMovement.id.desc()).limit(limit + 1)
        )
    )
    more = len(rows) > limit
    rows = rows[:limit]
    return MovementPageOut(
        items=_movements_out(db, rows),
        next_cursor=encode_cursor(rows[-1].created_at, rows[-1].id) if more and rows else None,
    )
