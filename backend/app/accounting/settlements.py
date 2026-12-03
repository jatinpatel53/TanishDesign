"""Receipts from customers and payments to suppliers (Phase 9.2, Basic accounting).

Each is set against invoices or bills when it is recorded: either the ones the person picks, or
oldest first. What is left over stays on the party's account as an advance. Cancelling a
receipt or payment reverses it and frees what it had settled.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.accounting import ledger, posting, tiers
from app.accounting.purchases import CancelIn, visible_supplier
from app.api.errors import AppError
from app.api.schemas import StrictIn
from app.audit import record
from app.auth.deps import DbDep
from app.db.models import (
    Customer,
    SalesInvoice,
    Settlement,
    SettlementAllocation,
    Supplier,
    SupplierBill,
    TdsEntry,
)
from app.tenancy.context import TenantContext, require_role

router = APIRouter(prefix="/api/v1/accounting", tags=["accounting"])

BookDep = Annotated[TenantContext, Depends(require_role("owner", "admin"))]
Mode = Literal["cash", "bank_transfer", "upi", "cheque", "card", "other"]
Money = Annotated[Decimal, Field(gt=0, max_digits=16, decimal_places=2)]


class AllocIn(StrictIn):
    document_id: uuid.UUID
    amount: Money


class SettlementIn(StrictIn):
    party_id: uuid.UUID
    settle_date: date
    amount: Money
    mode: Mode
    account_id: uuid.UUID
    reference: str | None = Field(default=None, max_length=80)
    notes: str | None = Field(default=None, max_length=2000)
    # None: settle the oldest open invoices or bills first. []: keep it all as an advance.
    allocations: list[AllocIn] | None = Field(default=None, max_length=200)


class AllocOut(BaseModel):
    document_id: uuid.UUID
    document_number: str
    amount: Decimal


class SettlementOut(BaseModel):
    id: uuid.UUID
    number: str
    direction: str
    status: str
    party_id: uuid.UUID
    party_name: str
    settle_date: date
    amount: Decimal
    allocated: Decimal
    unallocated: Decimal
    mode: str
    account_id: uuid.UUID
    reference: str | None
    notes: str | None
    journal_entry_id: uuid.UUID
    cancelled_at: datetime | None
    created_at: datetime
    allocations: list[AllocOut]


def _out(db: Session, s: Settlement) -> SettlementOut:
    allocs = []
    for a in db.scalars(
        select(SettlementAllocation).where(SettlementAllocation.settlement_id == s.id)
    ):
        if a.invoice_id is not None:
            num = db.scalar(select(SalesInvoice.number).where(SalesInvoice.id == a.invoice_id))
            allocs.append(
                AllocOut(document_id=a.invoice_id, document_number=num or "", amount=a.amount)
            )
        else:
            assert a.bill_id is not None  # noqa: S101 - check constraint
            num = db.scalar(select(SupplierBill.number).where(SupplierBill.id == a.bill_id))
            allocs.append(
                AllocOut(document_id=a.bill_id, document_number=num or "", amount=a.amount)
            )
    if s.direction == "in":
        assert s.customer_id is not None  # noqa: S101 - check constraint
        party_id = s.customer_id
        party = db.scalar(select(Customer.name).where(Customer.id == s.customer_id)) or ""
    else:
        assert s.supplier_id is not None  # noqa: S101 - check constraint
        party_id = s.supplier_id
        party = db.scalar(select(Supplier.name).where(Supplier.id == s.supplier_id)) or ""
    total = sum((a.amount for a in allocs), Decimal("0.00"))
    return SettlementOut(
        id=s.id,
        number=s.number,
        direction=s.direction,
        status=s.status,
        party_id=party_id,
        party_name=party,
        settle_date=s.settle_date,
        amount=s.amount,
        allocated=total,
        unallocated=s.amount - total,
        mode=s.mode,
        account_id=s.account_id,
        reference=s.reference,
        notes=s.notes,
        journal_entry_id=s.journal_entry_id,
        cancelled_at=s.cancelled_at,
        created_at=s.created_at,
        allocations=allocs,
    )


def _open_docs(
    db: Session, org: uuid.UUID, direction: str, party: uuid.UUID
) -> list[tuple[uuid.UUID, Decimal]]:
    """Open invoices or bills of the party with what is still due, oldest due first."""
    if direction == "in":
        rows = db.scalars(
            select(SalesInvoice)
            .where(
                SalesInvoice.organization_id == org,
                SalesInvoice.customer_id == party,
                SalesInvoice.status == "issued",
            )
            .order_by(SalesInvoice.invoice_date, SalesInvoice.number)
            .with_for_update()
        ).all()
        return [(i.id, i.total - posting.allocated(db, invoice_id=i.id)) for i in rows]
    bills = db.scalars(
        select(SupplierBill)
        .where(
            SupplierBill.organization_id == org,
            SupplierBill.supplier_id == party,
            SupplierBill.status == "posted",
        )
        .order_by(SupplierBill.bill_date, SupplierBill.number)
        .with_for_update()
    ).all()
    return [(b.id, b.total - posting.allocated(db, bill_id=b.id)) for b in bills]


def _record(
    db: Session, tenant: TenantContext, body: SettlementIn, direction: str
) -> SettlementOut:
    org = tenant.organization_id
    tiers.require(db, org, "settlements")
    ledger.settings_of(db, org)
    posting.check_account(
        db, org, body.account_id, types=("asset",), kinds=("bank", "cash"),
        label="bank or cash account",
    )  # fmt: skip
    if direction == "in":
        c = db.scalars(
            select(Customer).where(Customer.id == body.party_id, Customer.organization_id == org)
        ).first()
        if c is None:
            raise AppError(422, "customer_not_found", "Customer not found")
        party_name = c.name
    else:
        party_name = visible_supplier(db, org, body.party_id).name
    open_docs = dict(_open_docs(db, org, direction, body.party_id))
    plan: list[tuple[uuid.UUID, Decimal]] = []
    if body.allocations is None:
        left = body.amount
        for doc, due in open_docs.items():
            if left <= 0:
                break
            take = min(due, left)
            if take > 0:
                plan.append((doc, take))
                left -= take
    else:
        seen: set[uuid.UUID] = set()
        for a in body.allocations:
            if a.document_id in seen:
                raise AppError(422, "duplicate_allocation", "Each document can be listed once")
            seen.add(a.document_id)
            if a.document_id not in open_docs:
                raise AppError(
                    422, "document_not_open", "Allocations must be to this party's open documents"
                )
            if a.amount > open_docs[a.document_id]:
                raise AppError(
                    422, "over_allocation", "An allocation is more than what is due on it"
                )
            plan.append((a.document_id, a.amount))
        if sum((amt for _, amt in plan), Decimal(0)) > body.amount:
            raise AppError(422, "over_allocation", "Allocations add up to more than the amount")
    series = "RCT" if direction == "in" else "PAY"
    s = Settlement(
        id=uuid.uuid4(),
        organization_id=org,
        number=ledger.next_number(db, org, series, body.settle_date),
        direction=direction,
        customer_id=body.party_id if direction == "in" else None,
        supplier_id=body.party_id if direction == "out" else None,
        settle_date=body.settle_date,
        amount=body.amount,
        mode=body.mode,
        account_id=body.account_id,
        reference=body.reference,
        notes=body.notes,
        created_by=tenant.user_id,
    )
    entry = posting.post_settlement(db, s, party_name, tenant.user_id)
    s.journal_entry_id = entry.id
    db.add(s)
    db.flush()
    db.add_all(
        SettlementAllocation(
            organization_id=org,
            settlement_id=s.id,
            invoice_id=doc if direction == "in" else None,
            bill_id=doc if direction == "out" else None,
            amount=amt,
        )
        for doc, amt in plan
    )
    db.flush()
    record(
        db,
        action="accounting.receipt_recorded"
        if direction == "in"
        else "accounting.payment_recorded",
        resource_type="settlement",
        resource_id=s.id,
        organization_id=org,
        actor_user_id=tenant.user_id,
        metadata={"number": s.number, "amount": str(s.amount)},
    )
    db.commit()
    db.refresh(s)
    return _out(db, s)


@router.post("/receipts", status_code=status.HTTP_201_CREATED)
def record_receipt(body: SettlementIn, tenant: BookDep, db: DbDep) -> SettlementOut:
    return _record(db, tenant, body, "in")


@router.post("/supplier-payments", status_code=status.HTTP_201_CREATED)
def record_payment(body: SettlementIn, tenant: BookDep, db: DbDep) -> SettlementOut:
    return _record(db, tenant, body, "out")


@router.get("/settlements")
def list_settlements(
    tenant: BookDep,
    db: DbDep,
    direction: Literal["in", "out"] | None = None,
    party_id: uuid.UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> list[SettlementOut]:
    org = tenant.organization_id
    tiers.require(db, org, "settlements")
    q = select(Settlement).where(Settlement.organization_id == org)
    if direction:
        q = q.where(Settlement.direction == direction)
    if party_id:
        q = q.where((Settlement.customer_id == party_id) | (Settlement.supplier_id == party_id))
    if date_from:
        q = q.where(Settlement.settle_date >= date_from)
    if date_to:
        q = q.where(Settlement.settle_date <= date_to)
    q = q.order_by(Settlement.settle_date.desc(), Settlement.created_at.desc())
    return [_out(db, s) for s in db.scalars(q.limit(limit).offset(offset))]


@router.post("/settlements/{settlement_id}/cancel")
def cancel_settlement(
    settlement_id: uuid.UUID, body: CancelIn, tenant: BookDep, db: DbDep
) -> SettlementOut:
    org = tenant.organization_id
    tiers.require(db, org, "settlements")
    s = db.scalars(
        select(Settlement)
        .where(Settlement.id == settlement_id, Settlement.organization_id == org)
        .with_for_update()
    ).first()
    if s is None:
        raise AppError(404, "settlement_not_found", "Receipt or payment not found")
    if s.status != "posted":
        raise AppError(409, "settlement_cancelled", "This is already cancelled")
    if db.scalar(select(TdsEntry.id).where(TdsEntry.settlement_id == s.id)):
        raise AppError(409, "is_tds", "This is a TDS entry; cancel it on the TDS screen")
    rev = posting.reverse_document(
        db, org, s.journal_entry_id, body.cancel_date or date.today(), tenant.user_id,
        f"{'receipt' if s.direction == 'in' else 'payment'} {s.number}",
    )  # fmt: skip
    s.status = "cancelled"
    s.cancel_journal_entry_id = rev.id
    s.cancelled_at = posting.now()
    db.flush()
    record(
        db,
        action="accounting.settlement_cancelled",
        resource_type="settlement",
        resource_id=s.id,
        organization_id=org,
        actor_user_id=tenant.user_id,
        metadata={"number": s.number, "reason": body.reason},
    )
    db.commit()
    db.refresh(s)
    return _out(db, s)
