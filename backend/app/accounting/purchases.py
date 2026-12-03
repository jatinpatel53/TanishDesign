"""Supplier bills and expenses (Phase 9.2, Basic accounting).

Both are posted when recorded and cancelled by reversal. Input GST is claimed (kept as input tax
credit) only when the company is registered for regular GST and the vendor's GSTIN is known; the
person recording it can also mark it as not claimable (blocked credit), in which case the GST is
part of the cost.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.accounting import gst, ledger, posting, tiers
from app.api.errors import AppError
from app.api.schemas import StrictIn
from app.audit import record
from app.auth.deps import DbDep
from app.db.models import (
    AccountingSettings,
    Expense,
    InventoryItem,
    Project,
    PurchaseOrder,
    PurchaseOrderLine,
    StoredFile,
    Supplier,
    SupplierBill,
    SupplierBillLine,
)
from app.tenancy.context import TenantContext, require_role

router = APIRouter(prefix="/api/v1/accounting", tags=["accounting"])

BillDep = Annotated[TenantContext, Depends(require_role("owner", "admin", "procurement"))]
BookDep = Annotated[TenantContext, Depends(require_role("owner", "admin"))]
Gstin = Annotated[str, Field(pattern=r"^[0-9]{2}[A-Z0-9]{10}[0-9A-Z]Z[0-9A-Z]$")]
Hsn = Annotated[str, Field(pattern=r"^[0-9]{4,8}$")]
COST_TYPES = ("expense", "asset")
COST_KINDS = ("general", "stock")


class CancelIn(StrictIn):
    reason: str = Field(min_length=3, max_length=300)
    cancel_date: date | None = None


def _audit(
    db: Session, t: TenantContext, action: str, rtype: str, rid: uuid.UUID, **m: object
) -> None:
    record(
        db,
        action=action,
        resource_type=rtype,
        resource_id=rid,
        organization_id=t.organization_id,
        actor_user_id=t.user_id,
        metadata=dict(m),
    )


def _project(db: Session, org: uuid.UUID, project_id: uuid.UUID | None) -> None:
    if (
        project_id is not None
        and db.scalar(
            select(Project.id).where(Project.id == project_id, Project.organization_id == org)
        )
        is None
    ):
        raise AppError(422, "project_not_found", "Project not found")


def _itc(s: AccountingSettings, vendor_gstin: str | None, asked: bool | None) -> bool:
    can = s.gst_registration == "regular" and vendor_gstin is not None
    if asked and not can:
        raise AppError(
            422,
            "itc_not_allowed",
            "Input tax credit needs a regular GST registration and the vendor's GSTIN",
        )
    return can if asked is None else asked


def _supply(s: AccountingSettings, vendor_gstin: str | None) -> str:
    # Without the vendor's GSTIN we cannot tell; a local purchase (CGST + SGST) is the usual case.
    return gst.supply_type(s.gst_state_code, vendor_gstin[:2] if vendor_gstin else s.gst_state_code)


# ---------------------------------------------------------------- supplier bills
class BillLineIn(StrictIn):
    description: str = Field(min_length=1, max_length=500)
    hsn_sac: Hsn | None = None
    quantity: Decimal = Field(gt=0, max_digits=15, decimal_places=3)
    unit_price: Decimal = Field(ge=0, max_digits=16, decimal_places=2)
    gst_rate: Decimal = Field(ge=0, le=40, decimal_places=2)
    account_id: uuid.UUID | None = None


class BillIn(StrictIn):
    supplier_id: uuid.UUID
    supplier_invoice_number: str = Field(min_length=1, max_length=40)
    bill_date: date
    due_date: date | None = None
    supplier_gstin: Gstin | None = None
    purchase_order_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None
    itc_claimed: bool | None = None
    notes: str | None = Field(default=None, max_length=2000)
    lines: list[BillLineIn] = Field(min_length=1, max_length=200)


class BillLineOut(BaseModel):
    line_no: int
    description: str
    hsn_sac: str | None
    quantity: Decimal
    unit_price: Decimal
    taxable_value: Decimal
    gst_rate: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    account_id: uuid.UUID


class BillOut(BaseModel):
    id: uuid.UUID
    number: str
    status: str
    supplier_id: uuid.UUID
    supplier_name: str
    supplier_gstin: str | None
    supplier_invoice_number: str
    bill_date: date
    due_date: date | None
    purchase_order_id: uuid.UUID | None
    project_id: uuid.UUID | None
    supply_type: str
    itc_claimed: bool
    subtotal: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    round_off: Decimal
    total: Decimal
    paid: Decimal
    credited: Decimal
    balance: Decimal
    notes: str | None
    journal_entry_id: uuid.UUID
    cancel_reason: str | None
    cancelled_at: datetime | None
    created_at: datetime
    lines: list[BillLineOut] | None = None


def bill_out(db: Session, b: SupplierBill, *, with_lines: bool) -> BillOut:
    live = b.status == "posted"
    paid = posting.received(db, bill_id=b.id) if live else Decimal(0)
    credit = posting.credited(db, bill_id=b.id) if live else Decimal(0)
    out = BillOut(
        **{f: getattr(b, f) for f in BillOut.model_fields if hasattr(b, f)},
        paid=paid,
        credited=credit,
        balance=b.total - paid - credit if live else Decimal(0),
    )
    if with_lines:
        out.lines = [
            BillLineOut.model_validate(ln, from_attributes=True)
            for ln in db.scalars(
                select(SupplierBillLine)
                .where(SupplierBillLine.bill_id == b.id)
                .order_by(SupplierBillLine.line_no)
            )
        ]
    return out


def visible_supplier(db: Session, org: uuid.UUID, supplier_id: uuid.UUID) -> Supplier:
    sup = db.scalars(
        select(Supplier).where(
            Supplier.id == supplier_id,
            or_(Supplier.organization_id == org, Supplier.organization_id.is_(None)),
        )
    ).first()
    if sup is None:
        raise AppError(422, "supplier_not_found", "Supplier not found")
    return sup


@router.post("/bills", status_code=status.HTTP_201_CREATED)
def record_bill(body: BillIn, tenant: BillDep, db: DbDep) -> BillOut:
    org = tenant.organization_id
    tiers.require(db, org, "bills")
    s = ledger.settings_of(db, org)
    sup = visible_supplier(db, org, body.supplier_id)
    _project(db, org, body.project_id)
    if body.purchase_order_id is not None:
        po = db.scalars(
            select(PurchaseOrder).where(
                PurchaseOrder.id == body.purchase_order_id, PurchaseOrder.organization_id == org
            )
        ).first()
        if po is None:
            raise AppError(422, "order_not_found", "Purchase order not found")
        if po.supplier_id != sup.id:
            raise AppError(422, "order_supplier", "The purchase order is with another supplier")
    if body.due_date is not None and body.due_date < body.bill_date:
        raise AppError(422, "due_before_bill", "The due date is before the bill date")
    vendor_gstin = gst.valid_gstin(body.supplier_gstin or sup.gstin)
    itc = _itc(s, vendor_gstin, body.itc_claimed)
    kind = _supply(s, vendor_gstin)
    purchases = ledger.system_account(db, org, "purchases").id
    rows, taxes = [], []
    for i, ln in enumerate(body.lines, start=1):
        rate = gst.check_rate(ln.gst_rate)
        acct = ln.account_id or purchases
        if ln.account_id:
            posting.check_account(
                db, org, acct, types=COST_TYPES, kinds=COST_KINDS, label="expense account"
            )
        t = gst.line_tax(ln.quantity * ln.unit_price, rate, kind)
        taxes.append(t)
        rows.append(
            SupplierBillLine(
                organization_id=org,
                line_no=i,
                description=ln.description,
                hsn_sac=ln.hsn_sac,
                quantity=ln.quantity,
                unit_price=ln.unit_price,
                taxable_value=t.taxable,
                gst_rate=rate,
                cgst=t.cgst,
                sgst=t.sgst,
                igst=t.igst,
                account_id=acct,
            )
        )
    tot = gst.totals(taxes)
    if tot.total <= 0:
        raise AppError(422, "bill_zero", "A bill must be for more than zero")
    dup = db.scalar(
        select(SupplierBill.number).where(
            SupplierBill.organization_id == org,
            SupplierBill.supplier_id == sup.id,
            SupplierBill.supplier_invoice_number == body.supplier_invoice_number,
        )
    )
    if dup is not None:
        raise AppError(409, "bill_exists", f"This supplier invoice is already recorded as {dup}")
    b = SupplierBill(
        organization_id=org,
        number=ledger.next_number(db, org, "BILL", body.bill_date),
        supplier_id=sup.id,
        supplier_name=sup.name[:200],
        supplier_gstin=vendor_gstin,
        supplier_invoice_number=body.supplier_invoice_number,
        bill_date=body.bill_date,
        due_date=body.due_date,
        purchase_order_id=body.purchase_order_id,
        project_id=body.project_id,
        supply_type=kind,
        itc_claimed=itc,
        subtotal=tot.subtotal,
        cgst=tot.cgst,
        sgst=tot.sgst,
        igst=tot.igst,
        round_off=tot.round_off,
        total=tot.total,
        notes=body.notes,
        created_by=tenant.user_id,
    )
    b.id = uuid.uuid4()
    entry = posting.post_bill(db, b, rows, tenant.user_id)
    b.journal_entry_id = entry.id
    db.add(b)
    try:
        db.flush()
    except IntegrityError as e:  # pragma: no cover - raced with the duplicate check
        db.rollback()
        raise AppError(409, "bill_exists", "This supplier invoice is already recorded") from e
    for r in rows:
        r.bill_id = b.id
    db.add_all(rows)
    db.flush()
    _audit(db, tenant, "accounting.bill_recorded", "supplier_bill", b.id, number=b.number)
    db.commit()
    db.refresh(b)
    return bill_out(db, b, with_lines=True)


class PoSuggestionLine(BaseModel):
    description: str
    quantity: Decimal
    unit_price: Decimal
    gst_rate: Decimal | None  # unknown: the person enters it from the supplier's invoice


class PoSuggestion(BaseModel):
    supplier_id: uuid.UUID
    supplier_name: str
    supplier_gstin: str | None
    purchase_order_id: uuid.UUID
    lines: list[PoSuggestionLine]


@router.get("/bills/from-order/{order_id}")
def bill_from_order(order_id: uuid.UUID, tenant: BillDep, db: DbDep) -> PoSuggestion:
    """Lines for a bill from a purchase order: what was received (or ordered, if nothing has
    been received yet) at the order's prices. Nothing is saved."""
    org = tenant.organization_id
    tiers.require(db, org, "bills")
    po = db.scalars(
        select(PurchaseOrder).where(
            PurchaseOrder.id == order_id, PurchaseOrder.organization_id == org
        )
    ).first()
    if po is None:
        raise AppError(404, "order_not_found", "Purchase order not found")
    sup = visible_supplier(db, org, po.supplier_id)
    lines = []
    for ln, item in db.execute(
        select(PurchaseOrderLine, InventoryItem)
        .join(InventoryItem, InventoryItem.id == PurchaseOrderLine.item_id)
        .where(PurchaseOrderLine.order_id == po.id, PurchaseOrderLine.organization_id == org)
    ):
        qty = ln.received_quantity if ln.received_quantity > 0 else ln.quantity
        lines.append(
            PoSuggestionLine(
                description=f"{item.sku} {item.name}"[:500],
                quantity=qty,
                unit_price=gst.money(ln.unit_price),
                gst_rate=None,
            )
        )
    return PoSuggestion(
        supplier_id=sup.id,
        supplier_name=sup.name,
        supplier_gstin=gst.valid_gstin(sup.gstin),
        purchase_order_id=po.id,
        lines=lines,
    )


def _bill(db: Session, org: uuid.UUID, bill_id: uuid.UUID, *, lock: bool = False) -> SupplierBill:
    q = select(SupplierBill).where(SupplierBill.id == bill_id, SupplierBill.organization_id == org)
    if lock:
        q = q.with_for_update()
    b = db.scalars(q).first()
    if b is None:
        raise AppError(404, "bill_not_found", "Bill not found")
    return b


@router.get("/bills")
def list_bills(
    tenant: BillDep,
    db: DbDep,
    supplier_id: uuid.UUID | None = None,
    status_: Annotated[Literal["posted", "cancelled"] | None, Query(alias="status")] = None,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> list[BillOut]:
    org = tenant.organization_id
    tiers.require(db, org, "bills")
    q = select(SupplierBill).where(SupplierBill.organization_id == org)
    if supplier_id:
        q = q.where(SupplierBill.supplier_id == supplier_id)
    if status_:
        q = q.where(SupplierBill.status == status_)
    if date_from:
        q = q.where(SupplierBill.bill_date >= date_from)
    if date_to:
        q = q.where(SupplierBill.bill_date <= date_to)
    q = q.order_by(SupplierBill.bill_date.desc(), SupplierBill.created_at.desc())
    return [bill_out(db, b, with_lines=False) for b in db.scalars(q.limit(limit).offset(offset))]


@router.get("/bills/{bill_id}")
def get_bill(bill_id: uuid.UUID, tenant: BillDep, db: DbDep) -> BillOut:
    tiers.require(db, tenant.organization_id, "bills")
    return bill_out(db, _bill(db, tenant.organization_id, bill_id), with_lines=True)


@router.post("/bills/{bill_id}/cancel")
def cancel_bill(bill_id: uuid.UUID, body: CancelIn, tenant: BookDep, db: DbDep) -> BillOut:
    org = tenant.organization_id
    tiers.require(db, org, "bills")
    b = _bill(db, org, bill_id, lock=True)
    if b.status != "posted":
        raise AppError(409, "bill_cancelled", "This bill is already cancelled")
    if posting.received(db, bill_id=b.id) > 0:
        raise AppError(409, "bill_has_payments", "Cancel the payments against this bill first")
    if posting.has_notes(db, bill_id=b.id):
        raise AppError(409, "bill_has_notes", "Cancel the debit notes against this bill first")
    rev = posting.reverse_document(
        db, org, b.journal_entry_id, body.cancel_date or date.today(), tenant.user_id,
        f"bill {b.number}",
    )  # fmt: skip
    b.status = "cancelled"
    b.cancel_journal_entry_id = rev.id
    b.cancel_reason = body.reason
    b.cancelled_at = posting.now()
    db.flush()
    _audit(db, tenant, "accounting.bill_cancelled", "supplier_bill", b.id, number=b.number)
    db.commit()
    db.refresh(b)
    return bill_out(db, b, with_lines=True)


# ---------------------------------------------------------------- expenses
class ExpenseIn(StrictIn):
    expense_date: date
    account_id: uuid.UUID
    paid_from_account_id: uuid.UUID
    amount: Decimal = Field(gt=0, max_digits=16, decimal_places=2)
    gst_rate: Decimal = Field(default=Decimal(0), ge=0, le=40, decimal_places=2)
    vendor_name: str | None = Field(default=None, max_length=200)
    vendor_gstin: Gstin | None = None
    vendor_invoice_number: str | None = Field(default=None, max_length=40)
    hsn_sac: Hsn | None = None
    itc_claimed: bool | None = None
    project_id: uuid.UUID | None = None
    attachment_file_id: uuid.UUID | None = None
    notes: str | None = Field(default=None, max_length=2000)


class ExpenseOut(BaseModel):
    id: uuid.UUID
    number: str
    status: str
    expense_date: date
    account_id: uuid.UUID
    paid_from_account_id: uuid.UUID
    vendor_name: str | None
    vendor_gstin: str | None
    vendor_invoice_number: str | None
    hsn_sac: str | None
    supply_type: str
    itc_claimed: bool
    amount: Decimal
    gst_rate: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    total: Decimal
    project_id: uuid.UUID | None
    attachment_file_id: uuid.UUID | None
    notes: str | None
    journal_entry_id: uuid.UUID
    cancelled_at: datetime | None
    created_at: datetime


@router.post("/expenses", status_code=status.HTTP_201_CREATED)
def record_expense(body: ExpenseIn, tenant: BookDep, db: DbDep) -> ExpenseOut:
    org = tenant.organization_id
    tiers.require(db, org, "expenses")
    s = ledger.settings_of(db, org)
    posting.check_account(
        db, org, body.account_id, types=COST_TYPES, kinds=COST_KINDS, label="expense account"
    )
    posting.check_account(
        db, org, body.paid_from_account_id, types=("asset",), kinds=("bank", "cash"),
        label="bank or cash account",
    )  # fmt: skip
    _project(db, org, body.project_id)
    if (
        body.attachment_file_id is not None
        and db.scalar(
            select(StoredFile.id).where(
                StoredFile.id == body.attachment_file_id, StoredFile.organization_id == org
            )
        )
        is None
    ):
        raise AppError(422, "file_not_found", "Attachment not found")
    rate = gst.check_rate(body.gst_rate)
    if rate and s.gst_registration == "regular" and body.vendor_gstin is None and body.itc_claimed:
        raise AppError(422, "itc_not_allowed", "Input tax credit needs the vendor's GSTIN")
    itc = _itc(s, body.vendor_gstin, body.itc_claimed) if rate else False
    kind = _supply(s, body.vendor_gstin)
    t = gst.line_tax(body.amount, rate, kind)
    e = Expense(
        id=uuid.uuid4(),
        organization_id=org,
        number=ledger.next_number(db, org, "EXP", body.expense_date),
        expense_date=body.expense_date,
        account_id=body.account_id,
        paid_from_account_id=body.paid_from_account_id,
        vendor_name=body.vendor_name,
        vendor_gstin=body.vendor_gstin,
        vendor_invoice_number=body.vendor_invoice_number,
        hsn_sac=body.hsn_sac,
        supply_type=kind,
        itc_claimed=itc,
        amount=t.taxable,
        gst_rate=rate,
        cgst=t.cgst,
        sgst=t.sgst,
        igst=t.igst,
        total=t.taxable + t.tax,
        project_id=body.project_id,
        attachment_file_id=body.attachment_file_id,
        notes=body.notes,
        created_by=tenant.user_id,
    )
    entry = posting.post_expense(db, e, tenant.user_id)
    e.journal_entry_id = entry.id
    db.add(e)
    db.flush()
    _audit(db, tenant, "accounting.expense_recorded", "expense", e.id, number=e.number)
    db.commit()
    db.refresh(e)
    return ExpenseOut.model_validate(e, from_attributes=True)


@router.get("/expenses")
def list_expenses(
    tenant: BookDep,
    db: DbDep,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> list[ExpenseOut]:
    org = tenant.organization_id
    tiers.require(db, org, "expenses")
    q = select(Expense).where(Expense.organization_id == org)
    if date_from:
        q = q.where(Expense.expense_date >= date_from)
    if date_to:
        q = q.where(Expense.expense_date <= date_to)
    q = q.order_by(Expense.expense_date.desc(), Expense.created_at.desc())
    return [
        ExpenseOut.model_validate(e, from_attributes=True)
        for e in db.scalars(q.limit(limit).offset(offset))
    ]


@router.post("/expenses/{expense_id}/cancel")
def cancel_expense(expense_id: uuid.UUID, body: CancelIn, tenant: BookDep, db: DbDep) -> ExpenseOut:
    org = tenant.organization_id
    tiers.require(db, org, "expenses")
    e = db.scalars(
        select(Expense)
        .where(Expense.id == expense_id, Expense.organization_id == org)
        .with_for_update()
    ).first()
    if e is None:
        raise AppError(404, "expense_not_found", "Expense not found")
    if e.status != "posted":
        raise AppError(409, "expense_cancelled", "This expense is already cancelled")
    rev = posting.reverse_document(
        db, org, e.journal_entry_id, body.cancel_date or date.today(), tenant.user_id,
        f"expense {e.number}",
    )  # fmt: skip
    e.status = "cancelled"
    e.cancel_journal_entry_id = rev.id
    e.cancelled_at = posting.now()
    db.flush()
    _audit(db, tenant, "accounting.expense_cancelled", "expense", e.id, number=e.number)
    db.commit()
    db.refresh(e)
    return ExpenseOut.model_validate(e, from_attributes=True)
