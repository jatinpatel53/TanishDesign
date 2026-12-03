"""Platform owner books API (Phase 9.5). Platform admins only; everyone else gets 404.

The books themselves are an ordinary company's books in this app, read and changed with the
normal accounting screens by that company's owner. These endpoints only choose that company,
post subscription payments into it, recognise revenue and record gateway payouts.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.accounting import gst, ledger
from app.accounting import platform_books as pb
from app.api.errors import AppError
from app.api.schemas import StrictIn
from app.audit import record
from app.auth.deps import DbDep
from app.billing.platform import AdminDep
from app.db.models import (
    Account,
    AccountingSettings,
    Organization,
    Payment,
    PlatformBooks,
    PlatformPaymentPosting,
    PlatformRevenueSchedule,
    SalesInvoice,
)

router = APIRouter(prefix="/api/v1/platform/books", tags=["platform"])

Money = Field(max_digits=14, decimal_places=2)


class BooksIn(StrictIn):
    organization_id: uuid.UUID
    gst_rate: Decimal = Field(ge=0, le=40, max_digits=5, decimal_places=2)
    sac_code: str = Field(pattern=r"^99[0-9]{4}$")


class AccountRef(BaseModel):
    id: uuid.UUID
    code: str
    name: str


class CompanyRef(BaseModel):
    id: uuid.UUID
    name: str
    legal_name: str
    gst_registration: str


class BooksOut(BaseModel):
    configured: bool
    organization_id: uuid.UUID | None = None
    organization_name: str | None = None
    gst_registration: str | None = None
    gst_rate: Decimal | None = None
    sac_code: str | None = None
    accounts: dict[str, AccountRef] = {}
    bank_accounts: list[AccountRef] = []
    deferred_balance: Decimal = Decimal(0)
    clearing_balance: Decimal = Decimal(0)
    posted: int = 0
    failed: int = 0
    pending: int = 0
    companies: list[CompanyRef] = []


def _companies(db: DbDep) -> list[CompanyRef]:
    rows = db.execute(
        select(Organization, AccountingSettings)
        .join(AccountingSettings, AccountingSettings.organization_id == Organization.id)
        .where(Organization.kind == "company", Organization.status == "active")
        .order_by(Organization.name)
        .limit(200)
    )
    return [
        CompanyRef(
            id=o.id, name=o.name, legal_name=s.legal_name, gst_registration=s.gst_registration
        )
        for o, s in rows
    ]


def _out(db: DbDep) -> BooksOut:
    c = pb.config(db)
    if c is None:
        return BooksOut(configured=False, companies=_companies(db))
    org = c.organization_id
    s = ledger.settings_of(db, org)
    o = db.get(Organization, org)
    accts = {
        a.system_key: a
        for a in db.scalars(
            select(Account).where(
                Account.organization_id == org,
                Account.system_key.in_([sa.key for sa in pb.PLATFORM_ACCOUNTS]),
            )
        )
        if a.system_key
    }
    banks = db.scalars(
        select(Account)
        .where(
            Account.organization_id == org,
            Account.kind == "bank",
            Account.is_active,
            Account.system_key.is_distinct_from("gateway_clearing"),
        )
        .order_by(Account.code)
    )
    counts = dict(
        db.execute(
            select(PlatformPaymentPosting.status, func.count())
            .where(PlatformPaymentPosting.books_organization_id == org)
            .group_by(PlatformPaymentPosting.status)
        ).all()
    )
    deferred = accts.get("deferred_revenue")
    clearing = accts.get("gateway_clearing")
    return BooksOut(
        configured=True,
        organization_id=org,
        organization_name=o.name if o else None,
        gst_registration=s.gst_registration,
        gst_rate=c.gst_rate,
        sac_code=c.sac_code,
        accounts={k: AccountRef(id=a.id, code=a.code, name=a.name) for k, a in accts.items()},
        bank_accounts=[AccountRef(id=a.id, code=a.code, name=a.name) for a in banks],
        deferred_balance=-pb.account_balance(db, org, deferred.id) if deferred else Decimal(0),
        clearing_balance=pb.account_balance(db, org, clearing.id) if clearing else Decimal(0),
        posted=int(counts.get("posted", 0)),
        failed=int(counts.get("failed", 0)),
        pending=len(pb.pending_payments(db, org, limit=1000)) - int(counts.get("failed", 0)),
        companies=_companies(db),
    )


@router.get("")
def get_books(admin: AdminDep, db: DbDep) -> BooksOut:
    return _out(db)


@router.put("")
def configure(body: BooksIn, admin: AdminDep, db: DbDep) -> BooksOut:
    org = db.get(Organization, body.organization_id)
    if org is None or org.kind != "company":
        raise AppError(422, "organization_not_found", "Company not found")
    ledger.settings_of(db, org.id)  # 409 books_not_set_up
    gst.check_rate(body.gst_rate)
    c = pb.config(db)
    if c is not None and c.organization_id != org.id:
        used = db.scalar(
            select(func.count())
            .select_from(PlatformPaymentPosting)
            .where(PlatformPaymentPosting.status == "posted")
        )
        if used:
            raise AppError(
                409,
                "platform_books_in_use",
                "Payments are already posted to the current company's books",
            )
    if c is None:
        c = PlatformBooks(id=True, organization_id=org.id)
        db.add(c)
    c.organization_id = org.id
    c.gst_rate = body.gst_rate
    c.sac_code = body.sac_code
    c.updated_by = admin.user.id
    db.flush()
    pb.ensure_accounts(db, org.id)
    record(
        db,
        action="platform.books_configured",
        resource_type="platform_books",
        resource_id=None,
        organization_id=org.id,
        actor_user_id=admin.user.id,
        metadata={"gst_rate": str(body.gst_rate), "sac_code": body.sac_code},
        acting_as_platform=True,
    )
    db.commit()
    return _out(db)


class SyncOut(BaseModel):
    posted: int
    failed: int


@router.post("/sync")
def sync(admin: AdminDep, db: DbDep) -> SyncOut:
    r = pb.sync(db, admin.user.id)
    return SyncOut(posted=r.posted, failed=r.failed)


class RecogniseIn(StrictIn):
    through: date


class RecogniseOut(BaseModel):
    amount: Decimal
    invoices: int
    journal_entry_id: uuid.UUID | None


@router.post("/recognise")
def recognise(body: RecogniseIn, admin: AdminDep, db: DbDep) -> RecogniseOut:
    r = pb.recognise(db, body.through, admin.user.id)
    return RecogniseOut(amount=r.amount, invoices=r.schedules, journal_entry_id=r.journal_entry_id)


class PayoutIn(StrictIn):
    payout_date: date
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    fees: Decimal = Field(default=Decimal(0), ge=0, max_digits=14, decimal_places=2)
    bank_account_id: uuid.UUID
    reference: str | None = Field(default=None, max_length=80)


class PayoutOut(BaseModel):
    journal_entry_id: uuid.UUID
    number: str


@router.post("/payouts", status_code=status.HTTP_201_CREATED)
def payout(body: PayoutIn, admin: AdminDep, db: DbDep) -> PayoutOut:
    pb.sync(db, admin.user.id)  # post anything waiting, so the clearing balance is current
    e = pb.record_payout(
        db,
        payout_date=body.payout_date,
        amount=body.amount,
        fees=body.fees,
        bank_account_id=body.bank_account_id,
        reference=body.reference,
        by=admin.user.id,
    )
    return PayoutOut(journal_entry_id=e.id, number=e.number)


class PaymentRow(BaseModel):
    payment_id: uuid.UUID
    company: str
    provider_payment_id: str
    amount: Decimal
    currency_code: str
    status: str
    paid_at: str | None
    posting: str  # posted / failed / pending / not_posted
    invoice_id: uuid.UUID | None = None
    invoice_number: str | None = None
    error: str | None = None
    attempts: int = 0


class ReconciliationOut(BaseModel):
    clearing_balance: Decimal
    deferred_balance: Decimal
    unrecognised: Decimal
    failed: list[PaymentRow]
    refunds: list[PaymentRow]
    foreign_currency: list[PaymentRow]
    recent: list[PaymentRow]


def _rows(db: DbDep, where: list, limit: int) -> list[PaymentRow]:  # type: ignore[type-arg]
    q = (
        select(Payment, Organization.name, PlatformPaymentPosting, SalesInvoice.number)
        .join(Organization, Organization.id == Payment.organization_id)
        .outerjoin(PlatformPaymentPosting, PlatformPaymentPosting.payment_id == Payment.id)
        .outerjoin(SalesInvoice, SalesInvoice.id == PlatformPaymentPosting.invoice_id)
        .where(*where)
        .order_by(Payment.paid_at.desc().nulls_last(), Payment.created_at.desc())
        .limit(limit)
    )
    out = []
    for p, name, post, number in db.execute(q):
        if post is not None:
            state = post.status
        elif p.status == "captured" and p.kind == "charge" and p.currency_code == "INR":
            state = "pending"
        else:
            state = "not_posted"
        out.append(
            PaymentRow(
                payment_id=p.id,
                company=name,
                provider_payment_id=p.provider_payment_id,
                amount=p.amount,
                currency_code=p.currency_code,
                status=p.status,
                paid_at=p.paid_at.isoformat() if p.paid_at else None,
                posting=state,
                invoice_id=post.invoice_id if post else None,
                invoice_number=number,
                error=post.error if post else None,
                attempts=post.attempts if post else 0,
            )
        )
    return out


@router.get("/reconciliation")
def reconciliation(admin: AdminDep, db: DbDep) -> ReconciliationOut:
    c = pb.require_config(db)
    org = c.organization_id
    accts = pb.ensure_accounts(db, org)
    db.commit()
    unrec = db.scalar(
        select(
            func.coalesce(
                func.sum(PlatformRevenueSchedule.amount - PlatformRevenueSchedule.recognised), 0
            )
        ).where(PlatformRevenueSchedule.organization_id == org)
    )
    return ReconciliationOut(
        clearing_balance=pb.account_balance(db, org, accts["gateway_clearing"].id),
        deferred_balance=-pb.account_balance(db, org, accts["deferred_revenue"].id),
        unrecognised=Decimal(unrec or 0).quantize(pb.CENT),
        failed=_rows(db, [PlatformPaymentPosting.status == "failed"], 200),
        refunds=_rows(db, [(Payment.kind == "refund") | (Payment.status == "refunded")], 200),
        foreign_currency=_rows(
            db, [Payment.status == "captured", Payment.currency_code != "INR"], 200
        ),
        recent=_rows(db, [Payment.status.in_(("captured", "refunded"))], 50),
    )
