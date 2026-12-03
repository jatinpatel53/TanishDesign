"""Basic accounting reports (Phase 9.2): who owes what with ageing, statements of account, the
cash book, sales/purchase/expense registers (JSON or CSV), a monthly GST summary and profit per
project. Owners and admins only.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.accounting import ledger, tiers
from app.accounting.router import AccountLedgerOut, LedgerRow, _account, _account_out
from app.api.errors import AppError
from app.auth.deps import DbDep
from app.db.models import (
    Account,
    AdjustmentNote,
    AdjustmentNoteLine,
    Customer,
    Expense,
    JournalEntry,
    JournalLine,
    Project,
    SalesInvoice,
    SalesInvoiceLine,
    Settlement,
    SettlementAllocation,
    Supplier,
    SupplierBill,
    SupplierBillLine,
)
from app.exports.csvfile import Cell, csv_response
from app.tenancy.context import TenantContext, require_role

router = APIRouter(prefix="/api/v1/accounting", tags=["accounting"])
BookDep = Annotated[TenantContext, Depends(require_role("owner", "admin"))]
ZERO = Decimal("0.00")
BUCKETS = ("current", "1_30", "31_60", "61_90", "over_90")


def _bucket(days_overdue: int) -> str:
    if days_overdue <= 0:
        return "current"
    if days_overdue <= 30:
        return "1_30"
    if days_overdue <= 60:
        return "31_60"
    if days_overdue <= 90:
        return "61_90"
    return "over_90"


def _range(
    db: Session, org: uuid.UUID, d_from: date | None, d_to: date | None
) -> tuple[date, date]:
    s = ledger.settings_of(db, org)
    start, end = d_from or s.books_start, d_to or date.today()
    if end < start:
        raise AppError(422, "invalid_range", "date_to is before date_from")
    return start, end


# ---------------------------------------------------------------- balances and ageing
class PartyBalance(BaseModel):
    party_id: uuid.UUID
    name: str
    billed: Decimal
    settled: Decimal
    balance: Decimal  # positive: they owe us (customers) / we owe them (suppliers)
    advance: Decimal  # received or paid but not set against any document
    ageing: dict[str, Decimal]
    oldest_due: date | None


def _balances(db: Session, org: uuid.UUID, as_of: date, direction: str) -> list[PartyBalance]:
    if direction == "in":
        doc_cls: type[SalesInvoice] | type[SupplierBill] = SalesInvoice
        party_col, date_col = SalesInvoice.customer_id, SalesInvoice.invoice_date
        live = SalesInvoice.status == "issued"
        alloc_col = "invoice_id"
    else:
        doc_cls = SupplierBill
        party_col, date_col = SupplierBill.supplier_id, SupplierBill.bill_date
        live = SupplierBill.status == "posted"
        alloc_col = "bill_id"

    docs: list[Any] = list(
        db.execute(select(doc_cls).where(doc_cls.organization_id == org, live, date_col <= as_of))
        .scalars()
        .all()
    )
    paid_on: dict[uuid.UUID, Decimal] = {
        r[0]: Decimal(r[1])
        for r in db.execute(
            select(getattr(SettlementAllocation, alloc_col), func.sum(SettlementAllocation.amount))
            .join(Settlement, Settlement.id == SettlementAllocation.settlement_id)
            .where(
                Settlement.organization_id == org,
                Settlement.status == "posted",
                Settlement.settle_date <= as_of,
                getattr(SettlementAllocation, alloc_col).is_not(None),
            )
            .group_by(getattr(SettlementAllocation, alloc_col))
        )
    }
    settled_by_party: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    s_party = Settlement.customer_id if direction == "in" else Settlement.supplier_id
    for pid, amt in db.execute(
        select(s_party, func.sum(Settlement.amount))
        .where(
            Settlement.organization_id == org,
            Settlement.direction == direction,
            Settlement.status == "posted",
            Settlement.settle_date <= as_of,
        )
        .group_by(s_party)
    ):
        if pid is not None:
            settled_by_party[pid] = Decimal(amt)
    # Credit notes (customers) and debit notes (suppliers) settle like a payment: the applied
    # part against their document, the rest on account.
    party_of = {d.id: getattr(d, party_col.key) for d in docs}
    note_doc = AdjustmentNote.invoice_id if direction == "in" else AdjustmentNote.bill_id
    for doc_id, n_total, n_applied in db.execute(
        select(note_doc, func.sum(AdjustmentNote.total), func.sum(AdjustmentNote.applied))
        .where(
            AdjustmentNote.organization_id == org,
            AdjustmentNote.status == "posted",
            AdjustmentNote.note_date <= as_of,
            note_doc.is_not(None),
        )
        .group_by(note_doc)
    ):
        if doc_id is not None and doc_id in party_of:
            paid_on[doc_id] = paid_on.get(doc_id, ZERO) + Decimal(n_applied)
            settled_by_party[party_of[doc_id]] += Decimal(n_total)
    per: dict[uuid.UUID, dict[str, Any]] = {}
    for d in docs:
        pid = getattr(d, party_col.key)
        p = per.setdefault(
            pid,
            {
                "billed": ZERO,
                "allocated": ZERO,
                "ageing": dict.fromkeys(BUCKETS, ZERO),
                "oldest": None,
            },
        )
        due = d.total - paid_on.get(d.id, ZERO)
        p["billed"] += d.total
        p["allocated"] += paid_on.get(d.id, ZERO)
        if due > 0:
            due_date = d.due_date or getattr(d, date_col.key)
            p["ageing"][_bucket((as_of - due_date).days)] += due
            if p["oldest"] is None or due_date < p["oldest"]:
                p["oldest"] = due_date
    for pid in settled_by_party:
        per.setdefault(
            pid,
            {
                "billed": ZERO,
                "allocated": ZERO,
                "ageing": dict.fromkeys(BUCKETS, ZERO),
                "oldest": None,
            },
        )
    if direction == "in":
        names = {
            r[0]: r[1]
            for r in db.execute(select(Customer.id, Customer.name).where(Customer.id.in_(per)))
        }
    else:
        names = {
            r[0]: r[1]
            for r in db.execute(select(Supplier.id, Supplier.name).where(Supplier.id.in_(per)))
        }
    out = []
    for pid, p in per.items():
        settled = settled_by_party.get(pid, ZERO)
        out.append(
            PartyBalance(
                party_id=pid,
                name=names.get(pid, ""),
                billed=p["billed"],
                settled=settled,
                balance=p["billed"] - settled,
                advance=settled - p["allocated"],
                ageing=p["ageing"],
                oldest_due=p["oldest"],
            )
        )
    out.sort(key=lambda r: (-r.balance, r.name))
    return out


@router.get("/customers/balances")
def customer_balances(tenant: BookDep, db: DbDep, as_of: date | None = None) -> list[PartyBalance]:
    org = tenant.organization_id
    tiers.require(db, org, "reports.basic")
    ledger.settings_of(db, org)
    return _balances(db, org, as_of or date.today(), "in")


@router.get("/suppliers/balances")
def supplier_balances(tenant: BookDep, db: DbDep, as_of: date | None = None) -> list[PartyBalance]:
    org = tenant.organization_id
    tiers.require(db, org, "reports.basic")
    ledger.settings_of(db, org)
    return _balances(db, org, as_of or date.today(), "out")


class StatementLine(BaseModel):
    on: date
    kind: str  # invoice, receipt, bill, payment
    number: str
    reference: str | None
    debit: Decimal
    credit: Decimal
    balance: Decimal


class PartyStatement(BaseModel):
    party_id: uuid.UUID
    name: str
    date_from: date
    date_to: date
    opening: Decimal
    lines: list[StatementLine]
    closing: Decimal


@router.get("/customers/{customer_id}/statement")
def customer_statement(
    customer_id: uuid.UUID,
    tenant: BookDep,
    db: DbDep,
    date_from: date | None = None,
    date_to: date | None = None,
) -> PartyStatement:
    """Statement of account: invoices (debit), receipts and credit notes (credit) with a running
    balance."""
    org = tenant.organization_id
    tiers.require(db, org, "reports.basic")
    c = db.scalars(
        select(Customer).where(Customer.id == customer_id, Customer.organization_id == org)
    ).first()
    if c is None:
        raise AppError(404, "customer_not_found", "Customer not found")
    start, end = _range(db, org, date_from, date_to)
    events: list[tuple[date, str, str, str | None, Decimal, Decimal]] = []
    for i in db.scalars(
        select(SalesInvoice).where(
            SalesInvoice.organization_id == org,
            SalesInvoice.customer_id == c.id,
            SalesInvoice.status == "issued",
            SalesInvoice.invoice_date <= end,
        )
    ):
        events.append((i.invoice_date, "invoice", i.number or "", None, i.total, ZERO))
    for s in db.scalars(
        select(Settlement).where(
            Settlement.organization_id == org,
            Settlement.customer_id == c.id,
            Settlement.status == "posted",
            Settlement.settle_date <= end,
        )
    ):
        events.append((s.settle_date, "receipt", s.number, s.reference, ZERO, s.amount))
    for n in db.scalars(
        select(AdjustmentNote)
        .join(SalesInvoice, SalesInvoice.id == AdjustmentNote.invoice_id)
        .where(
            AdjustmentNote.organization_id == org,
            SalesInvoice.customer_id == c.id,
            AdjustmentNote.status == "posted",
            AdjustmentNote.note_date <= end,
        )
    ):
        events.append((n.note_date, "credit_note", n.number, None, ZERO, n.total))
    events.sort(key=lambda e: (e[0], e[1] != "invoice", e[2]))
    opening = sum((dr - cr for d, _, _, _, dr, cr in events if d < start), ZERO)
    bal = opening
    lines = []
    for d, kind, num, ref, dr, cr in events:
        if d < start:
            continue
        bal += dr - cr
        lines.append(
            StatementLine(
                on=d, kind=kind, number=num, reference=ref, debit=dr, credit=cr, balance=bal
            )
        )
    return PartyStatement(
        party_id=c.id, name=c.name, date_from=start, date_to=end, opening=opening, lines=lines,
        closing=bal,
    )  # fmt: skip


# ---------------------------------------------------------------- cash book
@router.get("/cash-book/{account_id}")
def cash_book(
    account_id: uuid.UUID,
    tenant: BookDep,
    db: DbDep,
    date_from: date | None = None,
    date_to: date | None = None,
) -> AccountLedgerOut:
    """Money in and out of one bank or cash account with a running balance."""
    org = tenant.organization_id
    tiers.require(db, org, "reports.basic")
    a = _account(db, org, account_id)
    if a.kind not in ("bank", "cash"):
        raise AppError(422, "not_bank_or_cash", "The cash book is for bank and cash accounts")
    start, end = _range(db, org, date_from, date_to)
    opening, srows, closing = ledger.statement(db, org, a, start, end)
    return AccountLedgerOut(
        account=_account_out(a),
        date_from=start,
        date_to=end,
        opening=opening,
        rows=[
            LedgerRow(
                entry_id=r.entry.id,
                number=r.entry.number,
                entry_date=r.entry.entry_date,
                narration=r.entry.narration,
                description=r.line.description,
                debit=r.line.debit,
                credit=r.line.credit,
                balance=r.balance,
            )
            for r in srows
        ],
        closing=closing,
    )


# ---------------------------------------------------------------- registers
Fmt = Literal["json", "csv"]


class Register(BaseModel):
    columns: list[str]
    rows: list[list[str | None]]
    totals: dict[str, Decimal]


def _register(
    name: str, fmt: str, header: list[str], rows: list[list[Cell]], money_cols: list[str]
) -> Register | Response:
    if fmt == "csv":
        return csv_response(f"{name}.csv", header, rows)
    idx = {h: i for i, h in enumerate(header)}
    totals = {
        c: sum(
            (Decimal(str(r[idx[c]] or 0)) for r in rows if r[idx["Status"]] != "cancelled"), ZERO
        )
        for c in money_cols
    }
    return Register(
        columns=header,
        rows=[[None if v is None else str(v) for v in r] for r in rows],
        totals=totals,
    )


@router.get("/reports/sales-register", response_model=None)
def sales_register(
    tenant: BookDep,
    db: DbDep,
    date_from: date | None = None,
    date_to: date | None = None,
    format: Fmt = "json",  # noqa: A002 - query parameter name
) -> Register | Response:
    org = tenant.organization_id
    tiers.require(db, org, "reports.basic")
    start, end = _range(db, org, date_from, date_to)
    header = ["Date", "Number", "Customer", "GSTIN", "Place of supply", "Status", "Taxable",
              "CGST", "SGST", "IGST", "Round off", "Total"]  # fmt: skip
    rows: list[list[Cell]] = [
        [
            i.invoice_date,
            i.number,
            i.customer_name,
            i.customer_gstin,
            i.place_of_supply,
            i.status,
            i.subtotal,
            i.cgst,
            i.sgst,
            i.igst,
            i.round_off,
            i.total,
        ]  # fmt: skip
        for i in db.scalars(
            select(SalesInvoice)
            .where(
                SalesInvoice.organization_id == org,
                SalesInvoice.status != "draft",
                SalesInvoice.invoice_date.between(start, end),
            )
            .order_by(SalesInvoice.invoice_date, SalesInvoice.number)
        )
    ]
    return _register("sales-register", format, header, rows,
                     ["Taxable", "CGST", "SGST", "IGST", "Total"])  # fmt: skip


@router.get("/reports/purchase-register", response_model=None)
def purchase_register(
    tenant: BookDep,
    db: DbDep,
    date_from: date | None = None,
    date_to: date | None = None,
    format: Fmt = "json",  # noqa: A002 - query parameter name
) -> Register | Response:
    org = tenant.organization_id
    tiers.require(db, org, "reports.basic")
    start, end = _range(db, org, date_from, date_to)
    header = ["Date", "Number", "Supplier", "GSTIN", "Supplier invoice", "Status", "Input credit",
              "Taxable", "CGST", "SGST", "IGST", "Round off", "Total"]  # fmt: skip
    rows: list[list[Cell]] = [
        [
            b.bill_date,
            b.number,
            b.supplier_name,
            b.supplier_gstin,
            b.supplier_invoice_number,
            b.status,
            b.itc_claimed,
            b.subtotal,
            b.cgst,
            b.sgst,
            b.igst,
            b.round_off,
            b.total,
        ]  # fmt: skip
        for b in db.scalars(
            select(SupplierBill)
            .where(SupplierBill.organization_id == org, SupplierBill.bill_date.between(start, end))
            .order_by(SupplierBill.bill_date, SupplierBill.number)
        )
    ]
    return _register("purchase-register", format, header, rows,
                     ["Taxable", "CGST", "SGST", "IGST", "Total"])  # fmt: skip


@router.get("/reports/expense-register", response_model=None)
def expense_register(
    tenant: BookDep,
    db: DbDep,
    date_from: date | None = None,
    date_to: date | None = None,
    format: Fmt = "json",  # noqa: A002 - query parameter name
) -> Register | Response:
    org = tenant.organization_id
    tiers.require(db, org, "reports.basic")
    start, end = _range(db, org, date_from, date_to)
    acc = {
        r[0]: r[1]
        for r in db.execute(select(Account.id, Account.name).where(Account.organization_id == org))
    }
    header = ["Date", "Number", "Account", "Vendor", "GSTIN", "Paid from", "Status",
              "Input credit", "Amount", "CGST", "SGST", "IGST", "Total"]  # fmt: skip
    rows: list[list[Cell]] = [
        [
            e.expense_date,
            e.number,
            acc.get(e.account_id),
            e.vendor_name,
            e.vendor_gstin,
            acc.get(e.paid_from_account_id),
            e.status,
            e.itc_claimed,
            e.amount,
            e.cgst,
            e.sgst,
            e.igst,
            e.total,
        ]  # fmt: skip
        for e in db.scalars(
            select(Expense)
            .where(Expense.organization_id == org, Expense.expense_date.between(start, end))
            .order_by(Expense.expense_date, Expense.number)
        )
    ]
    return _register("expense-register", format, header, rows,
                     ["Amount", "CGST", "SGST", "IGST", "Total"])  # fmt: skip


# ---------------------------------------------------------------- GST summary
class GstHead(BaseModel):
    cgst: Decimal = ZERO
    sgst: Decimal = ZERO
    igst: Decimal = ZERO

    @property
    def total(self) -> Decimal:
        return self.cgst + self.sgst + self.igst


class GstRateRow(BaseModel):
    rate: Decimal
    taxable: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal


class GstSummary(BaseModel):
    date_from: date
    date_to: date
    output: GstHead
    input: GstHead
    output_by_rate: list[GstRateRow]
    net_payable: Decimal  # output - input credit; negative means credit carried forward


@router.get("/reports/gst-summary")
def gst_summary(
    tenant: BookDep, db: DbDep, date_from: date | None = None, date_to: date | None = None
) -> GstSummary:
    """Output tax on issued invoices less credit notes, and input credit claimed on bills and
    expenses less debit notes, in the period. A check before filing; the returns themselves come
    with the GST engine."""
    org = tenant.organization_id
    tiers.require(db, org, "reports.basic")
    start, end = _range(db, org, date_from, date_to)
    out = GstHead()
    notes_input = GstHead()
    by_rate = []
    for rate, taxable, c, s, i in db.execute(
        select(
            SalesInvoiceLine.gst_rate,
            func.sum(SalesInvoiceLine.taxable_value),
            func.sum(SalesInvoiceLine.cgst),
            func.sum(SalesInvoiceLine.sgst),
            func.sum(SalesInvoiceLine.igst),
        )  # fmt: skip
        .join(SalesInvoice, SalesInvoice.id == SalesInvoiceLine.invoice_id)
        .where(
            SalesInvoice.organization_id == org,
            SalesInvoice.status == "issued",
            SalesInvoice.invoice_date.between(start, end),
        )
        .group_by(SalesInvoiceLine.gst_rate)
        .order_by(SalesInvoiceLine.gst_rate)
    ):
        by_rate.append(GstRateRow(rate=rate, taxable=taxable, cgst=c, sgst=s, igst=i))
        out.cgst += c
        out.sgst += s
        out.igst += i
    for kind, rate, taxable, c, s, i in db.execute(
        select(
            AdjustmentNote.kind,
            AdjustmentNoteLine.gst_rate,
            func.sum(AdjustmentNoteLine.taxable_value),
            func.sum(AdjustmentNoteLine.cgst),
            func.sum(AdjustmentNoteLine.sgst),
            func.sum(AdjustmentNoteLine.igst),
        )  # fmt: skip
        .join(AdjustmentNote, AdjustmentNote.id == AdjustmentNoteLine.note_id)
        .where(
            AdjustmentNote.organization_id == org,
            AdjustmentNote.status == "posted",
            AdjustmentNote.gst_adjusted,
            AdjustmentNote.note_date.between(start, end),
        )
        .group_by(AdjustmentNote.kind, AdjustmentNoteLine.gst_rate)
    ):
        if kind == "credit":  # less output tax on sales
            row = next((r for r in by_rate if r.rate == rate), None)
            if row is None:
                row = GstRateRow(rate=rate, taxable=ZERO, cgst=ZERO, sgst=ZERO, igst=ZERO)
                by_rate.append(row)
            row.taxable -= taxable
            row.cgst -= c
            row.sgst -= s
            row.igst -= i
            out.cgst -= c
            out.sgst -= s
            out.igst -= i
        else:  # debit notes reverse input credit
            notes_input.cgst -= c
            notes_input.sgst -= s
            notes_input.igst -= i
    by_rate.sort(key=lambda r: r.rate)
    inp = GstHead()
    inp.cgst += notes_input.cgst
    inp.sgst += notes_input.sgst
    inp.igst += notes_input.igst
    for c, s, i in db.execute(
        select(
            func.coalesce(func.sum(SupplierBillLine.cgst), 0),
            func.coalesce(func.sum(SupplierBillLine.sgst), 0),
            func.coalesce(func.sum(SupplierBillLine.igst), 0),
        )  # fmt: skip
        .join(SupplierBill, SupplierBill.id == SupplierBillLine.bill_id)
        .where(
            SupplierBill.organization_id == org,
            SupplierBill.status == "posted",
            SupplierBill.itc_claimed,
            SupplierBill.bill_date.between(start, end),
        )
    ):
        inp.cgst += Decimal(c)
        inp.sgst += Decimal(s)
        inp.igst += Decimal(i)
    for c, s, i in db.execute(
        select(
            func.coalesce(func.sum(Expense.cgst), 0),
            func.coalesce(func.sum(Expense.sgst), 0),
            func.coalesce(func.sum(Expense.igst), 0),
        ).where(  # fmt: skip
            Expense.organization_id == org,
            Expense.status == "posted",
            Expense.itc_claimed,
            Expense.expense_date.between(start, end),
        )
    ):
        inp.cgst += Decimal(c)
        inp.sgst += Decimal(s)
        inp.igst += Decimal(i)
    return GstSummary(
        date_from=start,
        date_to=end,
        output=out,
        input=inp,
        output_by_rate=by_rate,
        net_payable=out.total - inp.total,
    )


# ---------------------------------------------------------------- project profit
class ProjectProfit(BaseModel):
    project_id: uuid.UUID
    name: str
    income: Decimal
    costs: Decimal
    profit: Decimal
    margin_percent: Decimal | None


@router.get("/reports/project-profit")
def project_profit(
    tenant: BookDep, db: DbDep, date_from: date | None = None, date_to: date | None = None
) -> list[ProjectProfit]:
    """Income and costs posted against each project (invoices, bills, expenses and journals
    that name it), read from the ledger."""
    org = tenant.organization_id
    tiers.require(db, org, "reports.basic")
    start, end = _range(db, org, date_from, date_to)
    sums: dict[uuid.UUID, dict[str, Decimal]] = defaultdict(lambda: {"income": ZERO, "costs": ZERO})
    for pid, typ, dr, cr in db.execute(
        select(
            JournalLine.project_id,
            Account.type,
            func.sum(JournalLine.debit),
            func.sum(JournalLine.credit),
        )  # fmt: skip
        .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
        .join(Account, Account.id == JournalLine.account_id)
        .where(
            JournalEntry.organization_id == org,
            JournalLine.project_id.is_not(None),
            JournalEntry.entry_date.between(start, end),
            Account.type.in_(("income", "expense")),
        )
        .group_by(JournalLine.project_id, Account.type)
    ):
        if pid is None:
            continue
        if typ == "income":
            sums[pid]["income"] += Decimal(cr) - Decimal(dr)
        else:
            sums[pid]["costs"] += Decimal(dr) - Decimal(cr)
    names = {
        r[0]: r[1] for r in db.execute(select(Project.id, Project.name).where(Project.id.in_(sums)))
    }
    out = []
    for pid, v in sums.items():
        profit = v["income"] - v["costs"]
        margin = (profit * 100 / v["income"]).quantize(Decimal("0.1")) if v["income"] else None
        out.append(
            ProjectProfit(
                project_id=pid,
                name=names.get(pid, ""),
                income=v["income"],
                costs=v["costs"],
                profit=profit,
                margin_percent=margin,
            )  # fmt: skip
        )
    out.sort(key=lambda r: r.name)
    return out
