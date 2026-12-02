"""TSD stock: one company's stock (TSD's) shown to the companies the platform owner allows.

Who sees it is decided only by platform admins (grant or revoke per company). What is shown is
decided by the source company: an item is shown when it is active, marked shared and linked to a
catalogue product. Its partner price (INR, before tax) is what a BOM line can be priced at; an
item without a price is shown as stock only. Quantities are the live on-hand totals.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import InventoryItem, StockBalance, TsdStockAccess, TsdStockSettings

CURRENCY = "INR"


def source_org(db: Session) -> uuid.UUID | None:
    row = db.get(TsdStockSettings, True)
    return row.source_organization_id if row else None


def open_grant(db: Session, org_id: uuid.UUID, *, lock: bool = False) -> TsdStockAccess | None:
    stmt = select(TsdStockAccess).where(
        TsdStockAccess.organization_id == org_id, TsdStockAccess.revoked_at.is_(None)
    )
    if lock:
        stmt = stmt.with_for_update()
    return db.scalars(stmt).first()


@dataclass(frozen=True)
class Access:
    source: uuid.UUID | None
    is_source: bool
    granted: bool

    @property
    def allowed(self) -> bool:
        return self.source is not None and (self.is_source or self.granted)


def access(db: Session, org_id: uuid.UUID) -> Access:
    src = source_org(db)
    return Access(
        source=src,
        is_source=src is not None and src == org_id,
        granted=src is not None and open_grant(db, org_id) is not None,
    )


@dataclass(frozen=True)
class TsdItem:
    id: uuid.UUID
    product_id: uuid.UUID
    sku: str
    name: str
    unit_code: str
    unit_price: Decimal | None
    on_hand: Decimal

    currency_code: str = CURRENCY

    @property
    def reference(self) -> str:
        return f"TSD stock · {self.sku}"


def items(
    db: Session,
    org_id: uuid.UUID,
    *,
    product_id: uuid.UUID | None = None,
    item_ids: list[uuid.UUID] | None = None,
) -> list[TsdItem]:
    """Shared TSD items this company may see; empty when it has no access."""
    a = access(db, org_id)
    if not a.allowed or a.source is None:
        return []
    on_hand = (
        select(StockBalance.item_id, func.sum(StockBalance.on_hand).label("q"))
        .where(StockBalance.organization_id == a.source)
        .group_by(StockBalance.item_id)
        .subquery()
    )
    stmt = (
        select(InventoryItem, func.coalesce(on_hand.c.q, 0))
        .outerjoin(on_hand, on_hand.c.item_id == InventoryItem.id)
        .where(
            InventoryItem.organization_id == a.source,
            InventoryItem.shared,
            InventoryItem.is_active,
            InventoryItem.product_id.is_not(None),
        )
        .order_by(InventoryItem.sku)
        .limit(1000)
    )
    if product_id is not None:
        stmt = stmt.where(InventoryItem.product_id == product_id)
    if item_ids is not None:
        stmt = stmt.where(InventoryItem.id.in_(item_ids))
    out = []
    for it, q in db.execute(stmt):
        assert it.product_id is not None  # noqa: S101 - filtered above
        out.append(
            TsdItem(
                id=it.id,
                product_id=it.product_id,
                sku=it.sku,
                name=it.name,
                unit_code=it.unit_code,
                unit_price=it.partner_price,
                on_hand=Decimal(q),
            )
        )
    return out


def priced(db: Session, org_id: uuid.UUID, item_ids: list[uuid.UUID]) -> dict[uuid.UUID, TsdItem]:
    """Items a BOM line may be priced from right now (visible and with a partner price)."""
    if not item_ids:
        return {}
    return {i.id: i for i in items(db, org_id, item_ids=item_ids) if i.unit_price is not None}
