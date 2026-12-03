"""Credit and debit notes (Phase 9.3, Advanced accounting).

A credit note goes to a customer against an issued invoice: goods returned, a discount after the
sale, a price correction. It reverses that much income and output GST. A debit note goes to a
supplier against a posted bill (purchase return, short supply) and reverses that much cost and,
when the bill's input credit was claimed, input GST. Both are posted when recorded and cancelled
by reversal.

The part of a note that fits in the document's open balance is set against it (`applied`); the
rest stays on the party's account, as with an advance. A document is never credited more than
its total (database trigger).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.accounting import gst, ledger, posting, tiers
from app.accounting.gst_returns import sales_locked
from app.accounting.purchases import COST_KINDS, COST_TYPES, CancelIn
from app.api.errors import AppError
from app.api.schemas import StrictIn
from app.audit import record
from app.auth.deps import DbDep
from app.db.models import AdjustmentNote, AdjustmentNoteLine, SalesInvoice, SupplierBill
from app.tenancy.context import TenantContext, require_role

router = APIRouter(prefix="/api/v1/accounting/notes", tags=["accounting"])

BookDep = Annotated[TenantContext, Depends(require_role("owner", "admin"))]
Hsn = Annotated[str, Field(pattern=r"^[0-9]{4,8}$")]
Reason = Literal["return", "discount", "price_change", "deficiency", "other"]


class NoteLineIn(StrictIn):
    description: str = Field(min_length=1, max_length=500)
    hsn_sac: Hsn | None = None
    taxable_value: Decimal = Field(gt=0, max_digits=16, decimal_places=2)
    gst_rate: Decimal = Field(ge=0, le=40, decimal_places=2)
    account_id: uuid.UUID | None = None


class NoteIn(StrictIn):
    kind: Literal["credit", "debit"]
    document_id: uuid.UUID  # the invoice (credit) or bill (debit)
    note_date: date
    reason: Reason
    notes: str | None = Field(default=None, max_length=2000)
    lines: list[NoteLineIn] = Field(min_length=1, max_length=200)


class NoteLineOut(BaseModel):
    line_no: int
    description: str
    hsn_sac: str | None
    taxable_value: Decimal
    gst_rate: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    account_id: uuid.UUID


class NoteOut(BaseModel):
    id: uuid.UUID
    number: str
    kind: str
    status: str
    invoice_id: uuid.UUID | None
    bill_id: uuid.UUID | None
    document_number: str
    party_name: str
    note_date: date
    reason: str
    supply_type: str
    gst_adjusted: bool
    subtotal: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    total: Decimal
    applied: Decimal
    project_id: uuid.UUID | None
    notes: str | None
    journal_entry_id: uuid.UUID
    cancel_reason: str | None
    cancelled_at: datetime | None
    created_at: datetime
    lines: list[NoteLineOut] | None = None


def _doc_number(db: Session, n: AdjustmentNote) -> str:
    if n.invoice_id is not None:
        return db.scalar(select(SalesInvoice.number).where(SalesInvoice.id == n.invoice_id)) or ""
    b = db.get(SupplierBill, n.bill_id)
    return f"{b.number} ({b.supplier_invoice_number})" if b else ""


def note_out(db: Session, n: AdjustmentNote, *, with_lines: bool) -> NoteOut:
    out = NoteOut(
        **{f: getattr(n, f) for f in NoteOut.model_fields if hasattr(n, f)},
        document_number=_doc_number(db, n),
    )
    if with_lines:
        out.lines = [
            NoteLineOut.model_validate(ln, from_attributes=True)
            for ln in db.scalars(
                select(AdjustmentNoteLine)
                .where(AdjustmentNoteLine.note_id == n.id)
                .order_by(AdjustmentNoteLine.line_no)
            )
        ]
    return out


def _note(db: Session, org: uuid.UUID, note_id: uuid.UUID, *, lock: bool = False) -> AdjustmentNote:
    q = select(AdjustmentNote).where(
        AdjustmentNote.id == note_id, AdjustmentNote.organization_id == org
    )
    if lock:
        q = q.with_for_update()
    n = db.scalars(q).first()
    if n is None:
        raise AppError(404, "note_not_found", "Note not found")
    return n


def _audit(db: Session, t: TenantContext, action: str, n: AdjustmentNote) -> None:
    record(
        db,
        action=action,
        resource_type="adjustment_note",
        resource_id=n.id,
        organization_id=t.organization_id,
        actor_user_id=t.user_id,
        metadata={"number": n.number, "kind": n.kind, "total": str(n.total)},
    )


@router.post("", status_code=status.HTTP_201_CREATED)
def record_note(body: NoteIn, tenant: BookDep, db: DbDep) -> NoteOut:
    org = tenant.organization_id
    tiers.require(db, org, "notes")
    ledger.settings_of(db, org)
    n = AdjustmentNote(
        organization_id=org,
        kind=body.kind,
        note_date=body.note_date,
        reason=body.reason,
        notes=body.notes,
        created_by=tenant.user_id,
    )
    if body.kind == "credit":
        inv = db.scalars(
            select(SalesInvoice)
            .where(SalesInvoice.id == body.document_id, SalesInvoice.organization_id == org)
            .with_for_update()
        ).first()
        if inv is None:
            raise AppError(422, "invoice_not_found", "Invoice not found")
        if inv.status != "issued":
            raise AppError(409, "invoice_not_issued", "A credit note needs an issued invoice")
        if inv.currency_code != "INR":
            raise AppError(
                409,
                "foreign_invoice_note",
                "Credit notes on foreign-currency invoices are not supported yet; use a journal",
            )
        sales_locked(db, org, body.note_date)
        if body.note_date < inv.invoice_date:
            raise AppError(422, "note_before_document", "The note is dated before the invoice")
        n.invoice_id, n.party_name, n.project_id = inv.id, inv.customer_name, inv.project_id
        n.supply_type, n.gst_adjusted = inv.supply_type, inv.kind == "tax_invoice"
        doc_total = inv.total
        open_amount = inv.total - posting.allocated(db, invoice_id=inv.id)
        default_acct = ledger.system_account(db, org, "sales").id
        prefix = "CN"
    else:
        bill = db.scalars(
            select(SupplierBill)
            .where(SupplierBill.id == body.document_id, SupplierBill.organization_id == org)
            .with_for_update()
        ).first()
        if bill is None:
            raise AppError(422, "bill_not_found", "Bill not found")
        if bill.status != "posted":
            raise AppError(409, "bill_cancelled", "A debit note needs a posted bill")
        if body.note_date < bill.bill_date:
            raise AppError(422, "note_before_document", "The note is dated before the bill")
        n.bill_id, n.party_name, n.project_id = bill.id, bill.supplier_name, bill.project_id
        n.supply_type, n.gst_adjusted = bill.supply_type, bill.itc_claimed
        doc_total = bill.total
        open_amount = bill.total - posting.allocated(db, bill_id=bill.id)
        default_acct = ledger.system_account(db, org, "purchases").id
        prefix = "DN"

    rows: list[AdjustmentNoteLine] = []
    taxes = []
    for i, ln in enumerate(body.lines, start=1):
        rate = gst.check_rate(ln.gst_rate)
        if body.kind == "credit" and not n.gst_adjusted and rate:
            raise AppError(
                422, "no_gst_on_bill_of_supply", "The invoice is a bill of supply and has no GST"
            )
        acct = ln.account_id or default_acct
        if ln.account_id:
            if body.kind == "credit":
                posting.check_account(db, org, acct, types=("income",), label="income account")
            else:
                posting.check_account(
                    db, org, acct, types=COST_TYPES, kinds=COST_KINDS, label="expense account"
                )
        t = gst.line_tax(ln.taxable_value, rate, n.supply_type)
        taxes.append(t)
        rows.append(
            AdjustmentNoteLine(
                organization_id=org,
                line_no=i,
                description=ln.description,
                hsn_sac=ln.hsn_sac,
                taxable_value=t.taxable,
                gst_rate=rate,
                cgst=t.cgst,
                sgst=t.sgst,
                igst=t.igst,
                account_id=acct,
            )
        )
    tot = gst.totals(taxes, round_to_rupee=False)
    n.subtotal, n.cgst, n.sgst, n.igst, n.total = (
        tot.subtotal, tot.cgst, tot.sgst, tot.igst, tot.total
    )  # fmt: skip
    noted = Decimal(
        db.scalar(
            select(func.coalesce(func.sum(AdjustmentNote.total), 0)).where(
                AdjustmentNote.status == "posted",
                (AdjustmentNote.invoice_id == n.invoice_id)
                if n.invoice_id
                else (AdjustmentNote.bill_id == n.bill_id),
            )
        )
        or 0
    )
    if noted + n.total > doc_total:
        raise AppError(
            422,
            "note_exceeds_document",
            f"Notes would total {noted + n.total} against a document of {doc_total}",
        )
    n.applied = max(min(n.total, open_amount), Decimal(0))
    n.number = ledger.next_number(db, org, prefix, n.note_date)
    n.id = uuid.uuid4()
    entry = posting.post_note(db, n, rows, tenant.user_id)
    n.journal_entry_id = entry.id
    db.add(n)
    db.flush()
    for r in rows:
        r.note_id = n.id
    db.add_all(rows)
    db.flush()
    _audit(db, tenant, "accounting.note_recorded", n)
    db.commit()
    db.refresh(n)
    return note_out(db, n, with_lines=True)


@router.get("")
def list_notes(
    tenant: BookDep,
    db: DbDep,
    kind: Literal["credit", "debit"] | None = None,
    document_id: uuid.UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> list[NoteOut]:
    org = tenant.organization_id
    tiers.require(db, org, "notes")
    q = select(AdjustmentNote).where(AdjustmentNote.organization_id == org)
    if kind:
        q = q.where(AdjustmentNote.kind == kind)
    if document_id:
        q = q.where(
            (AdjustmentNote.invoice_id == document_id) | (AdjustmentNote.bill_id == document_id)
        )
    if date_from:
        q = q.where(AdjustmentNote.note_date >= date_from)
    if date_to:
        q = q.where(AdjustmentNote.note_date <= date_to)
    q = q.order_by(AdjustmentNote.note_date.desc(), AdjustmentNote.created_at.desc())
    return [note_out(db, n, with_lines=False) for n in db.scalars(q.limit(limit).offset(offset))]


@router.get("/{note_id}")
def get_note(note_id: uuid.UUID, tenant: BookDep, db: DbDep) -> NoteOut:
    tiers.require(db, tenant.organization_id, "notes")
    return note_out(db, _note(db, tenant.organization_id, note_id), with_lines=True)


@router.post("/{note_id}/cancel")
def cancel_note(note_id: uuid.UUID, body: CancelIn, tenant: BookDep, db: DbDep) -> NoteOut:
    org = tenant.organization_id
    tiers.require(db, org, "notes")
    n = _note(db, org, note_id, lock=True)
    if n.status != "posted":
        raise AppError(409, "note_cancelled", "This note is already cancelled")
    if n.kind == "credit":
        sales_locked(db, org, n.note_date)
        sales_locked(db, org, body.cancel_date or date.today())
    rev = posting.reverse_document(
        db, org, n.journal_entry_id, body.cancel_date or date.today(), tenant.user_id,
        f"note {n.number}",
    )  # fmt: skip
    n.status = "cancelled"
    n.cancel_journal_entry_id = rev.id
    n.cancel_reason = body.reason
    n.cancelled_at = posting.now()
    db.flush()
    _audit(db, tenant, "accounting.note_cancelled", n)
    db.commit()
    db.refresh(n)
    return note_out(db, n, with_lines=True)
