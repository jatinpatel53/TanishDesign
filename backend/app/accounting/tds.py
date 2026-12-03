"""TDS (Phase 9.6c, Advanced): tax deducted at source, under the Income-tax Act 2025.

Deducted (from a supplier's bill)
    Dr Trade payables   Cr TDS payable        settles that part of the bill
Deposited (one challan per month)
    Dr TDS payable, Dr Interest on late payment of taxes   Cr bank
Suffered (a customer deducted from our invoice)
    Dr TDS receivable   Cr Trade receivables  settles that part of the invoice

TDS is on the bill's value before GST, rounded to the rupee. The rate comes from the section and
the supplier's PAN (individuals and HUFs pay the lower contractor rate); without a PAN it is 20%
(5% for purchase of goods). Thresholds are shown, not enforced: whether a payment crosses a
yearly limit depends on payments outside these books too. Each deduction keeps the section,
rate and PAN it used. Deposit is due by the 7th of the next month (30 April for March); late
deposit carries interest of 1.5% a month or part from the date of deduction.

Rates are for financial year 2026-27 (section 393 tables of the Income-tax Act 2025); review
SECTIONS when the Finance Act changes them.
"""

from __future__ import annotations

import csv
import io
import uuid
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.accounting import ledger, posting, tiers
from app.accounting.chart import Seed
from app.accounting.ledger import Line
from app.api.errors import AppError
from app.api.schemas import StrictIn
from app.audit import record
from app.auth.deps import DbDep
from app.db.models import (
    Customer,
    SalesInvoice,
    Settlement,
    SettlementAllocation,
    SupplierBill,
    TdsChallan,
    TdsEntry,
)
from app.tenancy.context import TenantContext, require_role

router = APIRouter(prefix="/api/v1/accounting/tds", tags=["accounting"])
BookDep = Annotated[TenantContext, Depends(require_role("owner", "admin"))]

RUPEE = Decimal("1")
ZERO = Decimal("0.00")
NO_PAN_RATE = Decimal("20")
PAN_RE = r"^[A-Z]{5}[0-9]{4}[A-Z]$"
LATE_INTEREST = Decimal("1.5")  # per month or part

INTEREST_ACCOUNT = (
    Seed("6210", "Interest on late payment of taxes", "expense", "Finance costs", "general",
         "tax_interest"),
)  # fmt: skip


@dataclass(frozen=True)
class Section:
    key: str
    label: str
    act_reference: str
    old_section: str
    rate_individual: Decimal
    rate_other: Decimal
    code_individual: str
    code_other: str
    threshold: str
    no_pan_rate: Decimal = NO_PAN_RATE


SECTIONS: dict[str, Section] = {
    s.key: s
    for s in (
        Section("contractor", "Contractors and sub-contractors (works contract, labour)",
                "393(1) Table Sl. 6(i)", "194C", Decimal(1), Decimal(2), "1023", "1024",
                "₹30,000 a payment or ₹1,00,000 in the year"),
        Section("professional", "Fees for professional services", "393(1) Table Sl. 6(iii)",
                "194J(b)", Decimal(10), Decimal(10), "1027", "1027", "₹50,000 in the year"),
        Section("technical", "Fees for technical services", "393(1) Table Sl. 6(iii)",
                "194J(a)", Decimal(2), Decimal(2), "1026", "1026", "₹50,000 in the year"),
        Section("rent_plant", "Rent of plant, machinery or equipment", "393(1) Table Sl. 2(ii)",
                "194I(a)", Decimal(2), Decimal(2), "1008", "1008", "₹50,000 a month"),
        Section("rent_building", "Rent of land, building or furniture",
                "393(1) Table Sl. 2(ii)", "194I(b)", Decimal(10), Decimal(10), "1009", "1009",
                "₹50,000 a month"),
        Section("commission", "Commission or brokerage", "393(1) Table Sl. 1(ii)", "194H",
                Decimal(2), Decimal(2), "1006", "1006", "₹20,000 in the year"),
        Section("goods", "Purchase of goods (buyer's turnover over ₹10 crore)",
                "393(1) Table Sl. 8(ii)", "194Q", Decimal("0.1"), Decimal("0.1"), "1031", "1031",
                "On purchases from a seller above ₹50 lakh in the year", Decimal(5)),
    )
}  # fmt: skip
SectionKey = Literal[
    "contractor", "professional", "technical", "rent_plant", "rent_building", "commission", "goods"
]


def rate_for(sec: Section, pan: str | None) -> tuple[Decimal, str]:
    """(rate, payment code). The fourth letter of a PAN is P for individuals, H for HUFs."""
    if pan is None:
        return sec.no_pan_rate, sec.code_other
    if pan[3] in ("P", "H"):
        return sec.rate_individual, sec.code_individual
    return sec.rate_other, sec.code_other


def tds_amount(base: Decimal, rate: Decimal) -> Decimal:
    return (base * rate / 100).quantize(RUPEE, rounding=ROUND_HALF_UP).quantize(Decimal("0.01"))


def due_date(deducted_on: date) -> date:
    """7th of the next month; deductions in March are due by 30 April."""
    if deducted_on.month == 3:
        return date(deducted_on.year, 4, 30)
    y, m = (
        (deducted_on.year + 1, 1)
        if deducted_on.month == 12
        else (deducted_on.year, deducted_on.month + 1)
    )
    return date(y, m, 7)


def late_interest(amount: Decimal, deducted_on: date, paid_on: date) -> Decimal:
    """1.5% a month or part of a month, from the deduction date, when deposited after the due
    date. Months are counted as calendar months, the deduction's month included."""
    if paid_on <= due_date(deducted_on):
        return ZERO
    months = (paid_on.year - deducted_on.year) * 12 + paid_on.month - deducted_on.month + 1
    return tds_amount(amount * months, LATE_INTEREST)


def quarter_of(d: date) -> str:
    return {4: "Q1", 5: "Q1", 6: "Q1", 7: "Q2", 8: "Q2", 9: "Q2", 10: "Q3", 11: "Q3", 12: "Q3"}.get(
        d.month, "Q4"
    )


# ---------------------------------------------------------------------------------------------


class SectionOut(BaseModel):
    key: str
    label: str
    act_reference: str
    old_section: str
    rate_individual: Decimal
    rate_other: Decimal
    no_pan_rate: Decimal
    threshold: str


@router.get("/sections")
def sections(tenant: BookDep, db: DbDep) -> list[SectionOut]:
    tiers.require(db, tenant.organization_id, "tds")
    return [
        SectionOut(
            key=s.key, label=s.label, act_reference=s.act_reference, old_section=s.old_section,
            rate_individual=s.rate_individual, rate_other=s.rate_other,
            no_pan_rate=s.no_pan_rate, threshold=s.threshold,
        )
        for s in SECTIONS.values()
    ]  # fmt: skip


class EntryOut(BaseModel):
    id: uuid.UUID
    direction: str
    status: str
    number: str
    document_id: uuid.UUID | None
    document_number: str | None
    section: str
    act_reference: str
    payment_code: str | None
    party_name: str
    pan: str | None
    entry_date: date
    quarter: str
    base_amount: Decimal
    rate: Decimal
    amount: Decimal
    certificate: str | None
    challan_id: uuid.UUID | None
    due_date: date | None


def _entry_out(db: Session, e: TdsEntry) -> EntryOut:
    s = db.get(Settlement, e.settlement_id)
    alloc = db.scalars(
        select(SettlementAllocation).where(SettlementAllocation.settlement_id == e.settlement_id)
    ).first()
    doc_id = (alloc.invoice_id or alloc.bill_id) if alloc else None
    doc_no = None
    if alloc and alloc.invoice_id:
        doc_no = db.scalar(select(SalesInvoice.number).where(SalesInvoice.id == alloc.invoice_id))
    elif alloc and alloc.bill_id:
        doc_no = db.scalar(
            select(SupplierBill.supplier_invoice_number).where(SupplierBill.id == alloc.bill_id)
        )
    return EntryOut(
        id=e.id,
        direction=e.direction,
        status=e.status,
        number=s.number if s else "",
        document_id=doc_id,
        document_number=doc_no,
        section=e.section,
        act_reference=e.act_reference,
        payment_code=e.payment_code,
        party_name=e.party_name,
        pan=e.pan,
        entry_date=e.entry_date,
        quarter=quarter_of(e.entry_date),
        base_amount=e.base_amount,
        rate=e.rate,
        amount=e.amount,
        certificate=e.certificate,
        challan_id=e.challan_id,
        due_date=due_date(e.entry_date) if e.direction == "deducted" else None,
    )


def _settle(
    db: Session,
    t: TenantContext,
    *,
    direction: str,
    party_id: uuid.UUID,
    on: date,
    amount: Decimal,
    account_key: str,
    doc_id: uuid.UUID,
    party_name: str,
    reference: str,
) -> Settlement:
    org = t.organization_id
    s = Settlement(
        id=uuid.uuid4(),
        organization_id=org,
        number=ledger.next_number(db, org, "TDS" if direction == "out" else "TDR", on),
        direction=direction,
        customer_id=party_id if direction == "in" else None,
        supplier_id=party_id if direction == "out" else None,
        settle_date=on,
        amount=amount,
        mode="other",
        account_id=ledger.system_account(db, org, account_key).id,
        reference=reference[:80],
        notes="TDS",
        created_by=t.user_id,
    )
    s.journal_entry_id = posting.post_settlement(db, s, party_name, t.user_id).id
    db.add(s)
    db.flush()
    db.add(
        SettlementAllocation(
            organization_id=org,
            settlement_id=s.id,
            invoice_id=doc_id if direction == "in" else None,
            bill_id=doc_id if direction == "out" else None,
            amount=amount,
        )
    )
    db.flush()
    return s


class DeductIn(StrictIn):
    bill_id: uuid.UUID
    section: SectionKey
    deducted_on: date
    pan: str | None = Field(default=None, pattern=PAN_RE)
    base_amount: Decimal | None = Field(default=None, gt=0, max_digits=16, decimal_places=2)


@router.post("/deductions", status_code=status.HTTP_201_CREATED)
def deduct(body: DeductIn, tenant: BookDep, db: DbDep) -> EntryOut:
    """Deduct TDS from a supplier bill. The PAN defaults to the one inside the supplier's GSTIN."""
    org = tenant.organization_id
    tiers.require(db, org, "tds")
    ledger.settings_of(db, org)
    bill = db.scalars(
        select(SupplierBill)
        .where(SupplierBill.id == body.bill_id, SupplierBill.organization_id == org)
        .with_for_update()
    ).first()
    if bill is None:
        raise AppError(404, "bill_not_found", "Bill not found")
    if bill.status != "posted":
        raise AppError(409, "bill_cancelled", "This bill is cancelled")
    if body.deducted_on < bill.bill_date:
        raise AppError(422, "before_bill", "TDS cannot be deducted before the bill date")
    if db.scalar(
        select(TdsEntry.id)
        .join(SettlementAllocation, SettlementAllocation.settlement_id == TdsEntry.settlement_id)
        .where(SettlementAllocation.bill_id == bill.id, TdsEntry.status == "posted")
    ):
        raise AppError(409, "tds_already_deducted", "TDS is already deducted on this bill")
    base = body.base_amount or bill.subtotal
    if base > bill.subtotal:
        raise AppError(422, "base_too_high", "TDS is on the value before GST, at most the bill's")
    pan = body.pan or (bill.supplier_gstin[2:12] if bill.supplier_gstin else None)
    sec = SECTIONS[body.section]
    rate, code = rate_for(sec, pan)
    amount = tds_amount(base, rate)
    open_amt = bill.total - posting.allocated(db, bill_id=bill.id)
    if amount <= 0:
        raise AppError(422, "tds_zero", "The TDS rounds to nothing")
    if amount > open_amt:
        raise AppError(409, "tds_exceeds_balance", f"Only {open_amt} is still due on this bill")
    s = _settle(
        db, tenant, direction="out", party_id=bill.supplier_id, on=body.deducted_on,
        amount=amount, account_key="tds_payable", doc_id=bill.id,
        party_name=bill.supplier_name,
        reference=f"TDS {sec.old_section} {bill.supplier_invoice_number}",
    )  # fmt: skip
    e = TdsEntry(
        organization_id=org,
        direction="deducted",
        settlement_id=s.id,
        section=sec.key,
        act_reference=sec.act_reference,
        payment_code=code,
        party_name=bill.supplier_name[:200],
        pan=pan,
        entry_date=body.deducted_on,
        base_amount=base,
        rate=rate.quantize(Decimal("0.001")),
        amount=amount,
        created_by=tenant.user_id,
    )
    db.add(e)
    db.flush()
    _audit(db, tenant, "accounting.tds_recorded", e)
    db.commit()
    return _entry_out(db, e)


class SufferedIn(StrictIn):
    invoice_id: uuid.UUID
    section: SectionKey
    deducted_on: date
    amount: Decimal = Field(gt=0, max_digits=16, decimal_places=2)
    certificate: str | None = Field(default=None, max_length=40)


@router.post("/suffered", status_code=status.HTTP_201_CREATED)
def suffered(body: SufferedIn, tenant: BookDep, db: DbDep) -> EntryOut:
    """A customer deducted TDS from our invoice: it settles that part of the invoice and is
    claimed back from the tax department (check it against Form 26AS / AIS)."""
    org = tenant.organization_id
    tiers.require(db, org, "tds")
    s_ = ledger.settings_of(db, org)
    inv = db.scalars(
        select(SalesInvoice)
        .where(SalesInvoice.id == body.invoice_id, SalesInvoice.organization_id == org)
        .with_for_update()
    ).first()
    if inv is None:
        raise AppError(404, "invoice_not_found", "Invoice not found")
    if inv.status != "issued":
        raise AppError(409, "invoice_not_issued", "Only an issued invoice")
    if body.deducted_on < inv.invoice_date:
        raise AppError(422, "before_invoice", "TDS cannot be deducted before the invoice date")
    open_amt = inv.total - posting.allocated(db, invoice_id=inv.id)
    if body.amount > open_amt:
        raise AppError(409, "tds_exceeds_balance", f"Only {open_amt} is still due on this invoice")
    sec = SECTIONS[body.section]
    cust = db.get(Customer, inv.customer_id)
    s = _settle(
        db, tenant, direction="in", party_id=inv.customer_id, on=body.deducted_on,
        amount=body.amount, account_key="tds_receivable", doc_id=inv.id,
        party_name=cust.name if cust else inv.customer_name,
        reference=f"TDS {sec.old_section} {inv.number}",
    )  # fmt: skip
    e = TdsEntry(
        organization_id=org,
        direction="suffered",
        settlement_id=s.id,
        section=sec.key,
        act_reference=sec.act_reference,
        party_name=inv.customer_name[:200],
        pan=s_.pan,
        entry_date=body.deducted_on,
        base_amount=inv.subtotal,
        rate=(body.amount * 100 / inv.subtotal).quantize(Decimal("0.001"))
        if inv.subtotal
        else Decimal(1),
        amount=body.amount,
        certificate=body.certificate,
        created_by=tenant.user_id,
    )
    db.add(e)
    db.flush()
    _audit(db, tenant, "accounting.tds_recorded", e)
    db.commit()
    return _entry_out(db, e)


def _audit(db: Session, t: TenantContext, action: str, e: TdsEntry) -> None:
    record(
        db,
        action=action,
        resource_type="tds_entry",
        resource_id=e.id,
        organization_id=t.organization_id,
        actor_user_id=t.user_id,
        metadata={"direction": e.direction, "section": e.section, "amount": str(e.amount)},
    )


class CancelIn(StrictIn):
    cancel_date: date | None = None


@router.post("/entries/{entry_id}/cancel")
def cancel(entry_id: uuid.UUID, body: CancelIn, tenant: BookDep, db: DbDep) -> EntryOut:
    org = tenant.organization_id
    tiers.require(db, org, "tds")
    e = db.scalars(
        select(TdsEntry)
        .where(TdsEntry.id == entry_id, TdsEntry.organization_id == org)
        .with_for_update()
    ).first()
    if e is None:
        raise AppError(404, "tds_not_found", "TDS entry not found")
    if e.status != "posted":
        raise AppError(409, "tds_cancelled", "This is already cancelled")
    if e.challan_id is not None:
        raise AppError(409, "tds_deposited", "This TDS is already deposited with a challan")
    s = db.scalars(
        select(Settlement).where(Settlement.id == e.settlement_id).with_for_update()
    ).one()
    rev = posting.reverse_document(
        db, org, s.journal_entry_id, body.cancel_date or e.entry_date, tenant.user_id,
        f"TDS {s.number}",
    )  # fmt: skip
    s.status, s.cancel_journal_entry_id, s.cancelled_at = "cancelled", rev.id, posting.now()
    e.status = "cancelled"
    db.flush()
    _audit(db, tenant, "accounting.tds_cancelled", e)
    db.commit()
    return _entry_out(db, e)


# ---------------------------------------------------------------------------------------------
# Deposits


class ChallanIn(StrictIn):
    period: str = Field(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")
    paid_on: date
    bank_account_id: uuid.UUID
    challan_number: str = Field(pattern=r"^[0-9]{1,10}$")
    bsr_code: str = Field(pattern=r"^[0-9]{7}$")


class ChallanOut(BaseModel):
    id: uuid.UUID
    period: str
    paid_on: date
    amount: Decimal
    interest: Decimal
    challan_number: str
    bsr_code: str
    journal_entry_id: uuid.UUID
    entries: int


def _month(period: str) -> tuple[date, date]:
    y, m = int(period[:4]), int(period[5:])
    start = date(y, m, 1)
    end = date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)
    return start, end


def _unpaid(db: Session, org: uuid.UUID, period: str, *, lock: bool = False) -> list[TdsEntry]:
    start, end = _month(period)
    q = select(TdsEntry).where(
        TdsEntry.organization_id == org,
        TdsEntry.direction == "deducted",
        TdsEntry.status == "posted",
        TdsEntry.challan_id.is_(None),
        TdsEntry.entry_date >= start,
        TdsEntry.entry_date < end,
    )
    if lock:
        q = q.with_for_update()
    return list(db.scalars(q.order_by(TdsEntry.entry_date)))


@router.post("/challans", status_code=status.HTTP_201_CREATED)
def deposit(body: ChallanIn, tenant: BookDep, db: DbDep) -> ChallanOut:
    """Deposit every undeposited deduction of a month; interest for late deposit is worked
    out per deduction and posted with it."""
    org = tenant.organization_id
    tiers.require(db, org, "tds")
    ledger.settings_of(db, org)
    bank = posting.check_account(
        db, org, body.bank_account_id, types=("asset",), kinds=("bank", "cash"),
        label="bank account",
    )  # fmt: skip
    entries = _unpaid(db, org, body.period, lock=True)
    if not entries:
        raise AppError(409, "nothing_to_deposit", "No TDS of that month is waiting to be deposited")
    if body.paid_on < max(e.entry_date for e in entries):
        raise AppError(422, "paid_before_deduction", "The deposit is dated before a deduction")
    amount = sum((e.amount for e in entries), ZERO)
    interest = sum((late_interest(e.amount, e.entry_date, body.paid_on) for e in entries), ZERO)
    lines = [Line(ledger.system_account(db, org, "tds_payable").id, debit=amount)]
    if interest:
        acct = ledger.ensure_system_accounts(db, org, INTEREST_ACCOUNT)["tax_interest"]
        lines.append(Line(acct.id, debit=interest, description="Interest on late TDS deposit"))
    lines.append(
        Line(bank.id, credit=amount + interest, description=f"Challan {body.challan_number}")
    )
    entry = ledger.post(
        db,
        org,
        entry_date=body.paid_on,
        lines=lines,
        source_type="tds_deposit",
        narration=f"TDS for {body.period} deposited, challan {body.challan_number} "
        f"BSR {body.bsr_code}",
        created_by=tenant.user_id,
    )
    ch = TdsChallan(
        id=uuid.uuid4(),
        organization_id=org,
        period=body.period,
        paid_on=body.paid_on,
        amount=amount,
        interest=interest,
        challan_number=body.challan_number,
        bsr_code=body.bsr_code,
        journal_entry_id=entry.id,
        created_by=tenant.user_id,
    )
    db.add(ch)
    db.flush()
    for e in entries:
        e.challan_id = ch.id
    record(
        db,
        action="accounting.tds_deposited",
        resource_type="tds_challan",
        resource_id=ch.id,
        organization_id=org,
        actor_user_id=tenant.user_id,
        metadata={"period": body.period, "amount": str(amount), "interest": str(interest)},
    )
    db.commit()
    return _challan_out(ch, len(entries))


def _challan_out(ch: TdsChallan, n: int) -> ChallanOut:
    return ChallanOut(
        id=ch.id, period=ch.period, paid_on=ch.paid_on, amount=ch.amount, interest=ch.interest,
        challan_number=ch.challan_number, bsr_code=ch.bsr_code,
        journal_entry_id=ch.journal_entry_id, entries=n,
    )  # fmt: skip


# ---------------------------------------------------------------------------------------------
# Register and quarterly statement data


class MonthDue(BaseModel):
    period: str
    amount: Decimal
    due_date: date
    overdue: bool


class RegisterOut(BaseModel):
    fiscal_year: str
    deducted: list[EntryOut]
    suffered: list[EntryOut]
    challans: list[ChallanOut]
    to_deposit: list[MonthDue]
    deducted_total: Decimal
    deposited_total: Decimal
    suffered_total: Decimal


def _fy(fy: str) -> tuple[date, date]:
    y = int(fy[:4])
    if fy != f"{y}-{(y + 1) % 100:02d}":
        raise AppError(422, "bad_year", "Use a financial year like 2026-27")
    return date(y, 4, 1), date(y + 1, 3, 31)


@router.get("/register")
def register(
    tenant: BookDep,
    db: DbDep,
    fy: Annotated[str, Query(pattern=r"^[0-9]{4}-[0-9]{2}$")],
    today: date | None = None,
) -> RegisterOut:
    org = tenant.organization_id
    tiers.require(db, org, "tds")
    start, end = _fy(fy)
    rows = list(
        db.scalars(
            select(TdsEntry)
            .where(
                TdsEntry.organization_id == org,
                TdsEntry.entry_date >= start,
                TdsEntry.entry_date <= end,
            )
            .order_by(TdsEntry.entry_date, TdsEntry.created_at)
        )
    )
    challans = list(
        db.scalars(
            select(TdsChallan)
            .where(TdsChallan.organization_id == org, TdsChallan.period >= fy[:4] + "-04",
                   TdsChallan.period <= f"{int(fy[:4]) + 1}-03")
            .order_by(TdsChallan.period, TdsChallan.paid_on)
        )
    )  # fmt: skip
    counts = dict(
        db.execute(
            select(TdsEntry.challan_id, func.count())
            .where(TdsEntry.challan_id.in_([c.id for c in challans]))
            .group_by(TdsEntry.challan_id)
        ).all()
    )
    on = today or date.today()  # noqa: DTZ011 - a calendar date to compare due dates with
    pending: dict[str, Decimal] = {}
    for e in rows:
        if e.direction == "deducted" and e.status == "posted" and e.challan_id is None:
            k = e.entry_date.strftime("%Y-%m")
            pending[k] = pending.get(k, ZERO) + e.amount
    live = [e for e in rows if e.status == "posted"]
    return RegisterOut(
        fiscal_year=fy,
        deducted=[_entry_out(db, e) for e in rows if e.direction == "deducted"],
        suffered=[_entry_out(db, e) for e in rows if e.direction == "suffered"],
        challans=[_challan_out(c, int(counts.get(c.id, 0))) for c in challans],
        to_deposit=[
            MonthDue(
                period=k,
                amount=v,
                due_date=due_date(_month(k)[0]),
                overdue=on > due_date(_month(k)[0]),
            )
            for k, v in sorted(pending.items())
        ],  # fmt: skip
        deducted_total=sum((e.amount for e in live if e.direction == "deducted"), ZERO),
        deposited_total=sum((c.amount for c in challans), ZERO),
        suffered_total=sum((e.amount for e in live if e.direction == "suffered"), ZERO),
    )


@router.get("/returns/{fy}/{quarter}")
def quarterly_statement(
    fy: str,
    quarter: Literal["Q1", "Q2", "Q3", "Q4"],
    tenant: BookDep,
    db: DbDep,
) -> Response:
    """Deductee rows for the quarterly TDS statement (the old Form 26Q), as CSV: fill the
    return utility from it."""
    org = tenant.organization_id
    tiers.require(db, org, "tds")
    start, end = _fy(fy)
    rows = db.execute(
        select(TdsEntry, TdsChallan)
        .outerjoin(TdsChallan, TdsChallan.id == TdsEntry.challan_id)
        .where(
            TdsEntry.organization_id == org,
            TdsEntry.direction == "deducted",
            TdsEntry.status == "posted",
            TdsEntry.entry_date >= start,
            TdsEntry.entry_date <= end,
        )
        .order_by(TdsEntry.entry_date)
    ).all()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([
        "Deductee", "PAN", "Section", "Old section", "Payment code", "Date of payment or credit",
        "Amount paid or credited", "Rate %", "TDS", "Date deducted", "Challan number", "BSR code",
        "Date deposited", "Higher rate (no PAN)",
    ])  # fmt: skip
    for e, ch in rows:
        if quarter_of(e.entry_date) != quarter:
            continue
        sec = SECTIONS.get(e.section)
        w.writerow([
            e.party_name, e.pan or "PANNOTAVBL", e.act_reference, sec.old_section if sec else "",
            e.payment_code or "", e.entry_date.isoformat(), f"{e.base_amount:.2f}", f"{e.rate}",
            f"{e.amount:.2f}", e.entry_date.isoformat(), ch.challan_number if ch else "",
            ch.bsr_code if ch else "", ch.paid_on.isoformat() if ch else "",
            "Yes" if e.pan is None else "No",
        ])  # fmt: skip
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="tds-{fy}-{quarter}.csv"'},
    )
