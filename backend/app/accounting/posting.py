"""How each accounting document is posted to the ledger, and how it is cancelled.

Invoice   Dr Trade receivables (total)   Cr income per line, Cr output CGST/SGST/IGST, round-off
Bill      Dr expense/asset per line (+ GST when no input credit), Dr input GST   Cr Trade payables
Expense   Dr expense/asset (+ GST when no input credit), Dr input GST   Cr the bank or cash account
Receipt   Dr bank or cash   Cr Trade receivables
Payment   Dr Trade payables   Cr bank or cash
Credit note  Dr income per line, Dr output GST   Cr Trade receivables
Debit note   Dr Trade payables   Cr cost per line (+ GST when no input credit), Cr input GST

Cancelling posts the exact reversal, dated the cancellation date. Lines carry the document's
project so project profit can be read straight from the ledger.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Iterable, Sequence
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.accounting import ledger
from app.accounting.ledger import Line
from app.api.errors import AppError
from app.db.models import (
    Account,
    AdjustmentNote,
    AdjustmentNoteLine,
    Expense,
    JournalEntry,
    SalesInvoice,
    SalesInvoiceLine,
    Settlement,
    SettlementAllocation,
    SupplierBill,
    SupplierBillLine,
)

ZERO = Decimal("0.00")


def _sys(db: Session, org: uuid.UUID, key: str) -> uuid.UUID:
    return ledger.system_account(db, org, key).id


def _tax_lines(
    db: Session,
    org: uuid.UUID,
    side: str,
    cgst: Decimal,
    sgst: Decimal,
    igst: Decimal,
    prefix: str,
    project: uuid.UUID | None,
) -> list[Line]:
    out = []
    for key, amt in (("cgst", cgst), ("sgst", sgst), ("igst", igst)):
        if amt:
            acc = _sys(db, org, f"{prefix}_{key}")
            if side == "dr":
                out.append(Line(acc, debit=amt, description=key.upper(), project_id=project))
            else:
                out.append(Line(acc, credit=amt, description=key.upper(), project_id=project))
    return out


def _round_off(db: Session, org: uuid.UUID, amount: Decimal, *, income_side: bool) -> list[Line]:
    """Round-off is an expense account: rounding a sale up is income (credit), down a cost."""
    if not amount:
        return []
    acc = _sys(db, org, "round_off")
    up = amount > 0
    if income_side:
        return [Line(acc, credit=amount) if up else Line(acc, debit=-amount)]
    return [Line(acc, debit=amount) if up else Line(acc, credit=-amount)]


def _grouped(pairs: Iterable[tuple[uuid.UUID, Decimal]]) -> dict[uuid.UUID, Decimal]:
    g: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for acc, amt in pairs:
        g[acc] += amt
    return {a: v for a, v in g.items() if v}


def post_invoice(
    db: Session,
    inv: SalesInvoice,
    lines: Sequence[SalesInvoiceLine],
    by: uuid.UUID | None,
    number: str,
) -> JournalEntry:
    org, proj = inv.organization_id, inv.project_id
    jl = [Line(_sys(db, org, "receivables"), debit=inv.total, description=inv.customer_name)]
    for acc, amt in _grouped((ln.account_id, ln.taxable_value) for ln in lines).items():
        jl.append(Line(acc, credit=amt, project_id=proj))
    jl += _tax_lines(db, org, "cr", inv.cgst, inv.sgst, inv.igst, "output", proj)
    jl += _round_off(db, org, inv.round_off, income_side=True)
    return ledger.post(
        db,
        org,
        entry_date=inv.invoice_date,
        lines=jl,
        source_type="invoice",
        source_id=inv.id,
        number=number,
        narration=f"Invoice {number} to {inv.customer_name}",
        created_by=by,
    )


def _cost_lines(
    pairs: Iterable[tuple[uuid.UUID, Decimal, Decimal]], *, itc: bool, project: uuid.UUID | None
) -> list[Line]:
    """(account, taxable, tax) -> debit lines; without input credit the tax is part of cost."""
    g = _grouped((acc, taxable + (ZERO if itc else tax)) for acc, taxable, tax in pairs)
    return [Line(acc, debit=amt, project_id=project) for acc, amt in g.items()]


def post_bill(
    db: Session, bill: SupplierBill, lines: Sequence[SupplierBillLine], by: uuid.UUID
) -> JournalEntry:
    org, proj = bill.organization_id, bill.project_id
    jl = _cost_lines(
        ((ln.account_id, ln.taxable_value, ln.cgst + ln.sgst + ln.igst) for ln in lines),
        itc=bill.itc_claimed,
        project=proj,
    )
    if bill.itc_claimed:
        jl += _tax_lines(db, org, "dr", bill.cgst, bill.sgst, bill.igst, "input", None)
    jl += _round_off(db, org, bill.round_off, income_side=False)
    jl.append(Line(_sys(db, org, "payables"), credit=bill.total, description=bill.supplier_name))
    return ledger.post(
        db,
        org,
        entry_date=bill.bill_date,
        lines=jl,
        source_type="bill",
        source_id=bill.id,
        number=bill.number,
        narration=f"Bill {bill.supplier_invoice_number} from {bill.supplier_name}",
        created_by=by,
    )


def post_expense(db: Session, e: Expense, by: uuid.UUID) -> JournalEntry:
    org = e.organization_id
    jl = _cost_lines(
        [(e.account_id, e.amount, e.cgst + e.sgst + e.igst)],
        itc=e.itc_claimed,
        project=e.project_id,
    )
    if e.itc_claimed:
        jl += _tax_lines(db, org, "dr", e.cgst, e.sgst, e.igst, "input", None)
    jl.append(Line(e.paid_from_account_id, credit=e.total, description=e.vendor_name))
    return ledger.post(
        db,
        org,
        entry_date=e.expense_date,
        lines=jl,
        source_type="expense",
        source_id=e.id,
        number=e.number,
        narration=f"Expense {e.number}" + (f" ({e.vendor_name})" if e.vendor_name else ""),
        created_by=by,
    )


def post_settlement(db: Session, s: Settlement, party: str, by: uuid.UUID | None) -> JournalEntry:
    org = s.organization_id
    if s.direction == "in":
        jl = [
            Line(s.account_id, debit=s.amount, description=s.reference),
            Line(_sys(db, org, "receivables"), credit=s.amount, description=party),
        ]
        narration = f"Receipt {s.number} from {party}"
    else:
        jl = [
            Line(_sys(db, org, "payables"), debit=s.amount, description=party),
            Line(s.account_id, credit=s.amount, description=s.reference),
        ]
        narration = f"Payment {s.number} to {party}"
    return ledger.post(
        db,
        org,
        entry_date=s.settle_date,
        lines=jl,
        source_type="receipt" if s.direction == "in" else "payment",
        source_id=s.id,
        number=s.number,
        narration=narration,
        created_by=by,
    )


def post_note(
    db: Session, n: AdjustmentNote, lines: Sequence[AdjustmentNoteLine], by: uuid.UUID
) -> JournalEntry:
    org, proj = n.organization_id, n.project_id
    if n.kind == "credit":
        jl = [Line(acc, debit=amt, project_id=proj) for acc, amt in
              _grouped((ln.account_id, ln.taxable_value) for ln in lines).items()]  # fmt: skip
        jl += _tax_lines(db, org, "dr", n.cgst, n.sgst, n.igst, "output", proj)
        jl.append(Line(_sys(db, org, "receivables"), credit=n.total, description=n.party_name))
        narration = f"Credit note {n.number} to {n.party_name}"
    else:
        jl = [Line(_sys(db, org, "payables"), debit=n.total, description=n.party_name)]
        g = _grouped(
            (ln.account_id, ln.taxable_value + (ZERO if n.gst_adjusted else
                                                ln.cgst + ln.sgst + ln.igst))
            for ln in lines
        )  # fmt: skip
        jl += [Line(acc, credit=amt, project_id=proj) for acc, amt in g.items()]
        if n.gst_adjusted:
            jl += _tax_lines(db, org, "cr", n.cgst, n.sgst, n.igst, "input", None)
        narration = f"Debit note {n.number} to {n.party_name}"
    return ledger.post(
        db,
        org,
        entry_date=n.note_date,
        lines=jl,
        source_type="credit_note" if n.kind == "credit" else "debit_note",
        source_id=n.id,
        number=n.number,
        narration=narration,
        created_by=by,
    )


def reverse_document(
    db: Session, org: uuid.UUID, journal_id: uuid.UUID, on: date, by: uuid.UUID, label: str
) -> JournalEntry:
    entry = db.get(JournalEntry, journal_id)
    assert entry is not None and entry.organization_id == org  # noqa: S101 - composite FK
    if on < entry.entry_date:
        raise AppError(422, "cancel_before_document", "Cancel on or after the document's date")
    return ledger.reverse(db, org, entry, on=on, created_by=by, narration=f"Cancelled {label}")


def allocated(
    db: Session, *, invoice_id: uuid.UUID | None = None, bill_id: uuid.UUID | None = None
) -> Decimal:
    """Receipts or payments set against the document plus credit applied by notes."""
    return received(db, invoice_id=invoice_id, bill_id=bill_id) + credited(
        db, invoice_id=invoice_id, bill_id=bill_id
    )


def credited(
    db: Session, *, invoice_id: uuid.UUID | None = None, bill_id: uuid.UUID | None = None
) -> Decimal:
    """Part of live credit or debit notes set against the document."""
    q = select(func.coalesce(func.sum(AdjustmentNote.applied), 0)).where(
        AdjustmentNote.status == "posted"
    )
    if invoice_id is not None:
        q = q.where(AdjustmentNote.invoice_id == invoice_id)
    else:
        q = q.where(AdjustmentNote.bill_id == bill_id)
    return Decimal(db.scalar(q) or 0)


def has_notes(
    db: Session, *, invoice_id: uuid.UUID | None = None, bill_id: uuid.UUID | None = None
) -> bool:
    q = select(AdjustmentNote.id).where(AdjustmentNote.status == "posted")
    if invoice_id is not None:
        q = q.where(AdjustmentNote.invoice_id == invoice_id)
    else:
        q = q.where(AdjustmentNote.bill_id == bill_id)
    return db.scalar(q.limit(1)) is not None


def received(
    db: Session, *, invoice_id: uuid.UUID | None = None, bill_id: uuid.UUID | None = None
) -> Decimal:
    q = (
        select(func.coalesce(func.sum(SettlementAllocation.amount), 0))
        .join(Settlement, Settlement.id == SettlementAllocation.settlement_id)
        .where(Settlement.status == "posted")
    )
    if invoice_id is not None:
        q = q.where(SettlementAllocation.invoice_id == invoice_id)
    else:
        q = q.where(SettlementAllocation.bill_id == bill_id)
    return Decimal(db.scalar(q) or 0)


def foreign_received(db: Session, invoice_id: uuid.UUID) -> Decimal:
    """Foreign-currency amount received against an export invoice."""
    q = (
        select(func.coalesce(func.sum(Settlement.foreign_amount), 0))
        .join(SettlementAllocation, SettlementAllocation.settlement_id == Settlement.id)
        .where(SettlementAllocation.invoice_id == invoice_id, Settlement.status == "posted")
    )
    return Decimal(db.scalar(q) or 0)


def now() -> datetime:
    return datetime.now(UTC)


def check_account(
    db: Session,
    org: uuid.UUID,
    account_id: uuid.UUID,
    *,
    types: tuple[str, ...],
    kinds: tuple[str, ...] = ("general",),
    label: str = "account",
) -> Account:
    a = db.scalars(
        select(Account).where(Account.id == account_id, Account.organization_id == org)
    ).first()
    if a is None:
        raise AppError(422, "account_not_found", f"The {label} was not found")
    if not a.is_active:
        raise AppError(422, "account_inactive", f"Account {a.code} is inactive")
    if a.type not in types or a.kind not in kinds:
        raise AppError(
            422, "wrong_account", f"Account {a.code} {a.name} cannot be used as the {label}"
        )
    return a
