"""Platform owner books (Phase 9.5): the platform's own accounts, kept in this app.

The platform owner names one company in the app whose books are the platform's. Every captured
subscription payment is then posted there automatically:

  GST invoice   Dr Trade receivables (amount paid)
                Cr Subscription revenue received in advance (taxable value)
                Cr Output CGST/SGST or IGST, round-off
  Receipt       Dr Payment gateway clearing   Cr Trade receivables (allocated to the invoice)

The amount a company pays is the invoice total: GST is carved out of it (taxable = amount x 100 /
(100 + rate)), with the paisa difference on round-off. A platform company that is not registered
for regular GST issues bills of supply with no GST. The paying company is the customer, with its
GSTIN, state and legal name from its own books when it keeps them here.

Revenue is earned day by day over the period the payment covers: recognise() moves the earned
part from deferred revenue to Subscription income. When the gateway pays out, the payout moves
money from the clearing account to the bank, with the gateway's fees as bank charges.

A payment that cannot be posted (period locked, GST return filed, before the books start) is kept
as failed with the reason and retried on the next sync. Refunds are listed for the owner to issue
a credit note by hand; foreign-currency payments wait for Phase 9.6.

Nothing here knows about HTTP: app/accounting/platform_api.py is the router.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.accounting import gst, ledger, posting
from app.accounting.gst_returns import sales_locked
from app.accounting.ledger import Line
from app.api.errors import AppError
from app.audit import record
from app.db.models import (
    Account,
    AccountingSettings,
    Customer,
    JournalEntry,
    JournalLine,
    Organization,
    Payment,
    PlatformBooks,
    PlatformCustomer,
    PlatformPaymentPosting,
    PlatformRevenueSchedule,
    SalesInvoice,
    SalesInvoiceLine,
    Settlement,
    SettlementAllocation,
)

log = logging.getLogger(__name__)

IST = timezone(timedelta(hours=5, minutes=30))
ZERO = Decimal("0.00")
CENT = Decimal("0.01")
SYNC_BATCH = 200


@dataclass(frozen=True)
class SystemAccount:
    key: str
    code: str
    name: str
    type: str
    group: str
    kind: str = "general"


PLATFORM_ACCOUNTS = (
    SystemAccount(
        "deferred_revenue",
        "2450",
        "Subscription revenue received in advance",
        "liability",
        "Current liabilities",
    ),
    SystemAccount(
        "subscription_income", "4400", "Subscription income", "income", "Revenue from operations"
    ),
    SystemAccount(
        "gateway_clearing",
        "1250",
        "Payment gateway clearing",
        "asset",
        "Cash and cash equivalents",
        "bank",
    ),
)


def ist_date(t: datetime) -> date:
    return t.astimezone(IST).date()


def today() -> date:
    return ist_date(datetime.now(UTC))


def config(db: Session) -> PlatformBooks | None:
    return db.get(PlatformBooks, True)


def require_config(db: Session) -> PlatformBooks:
    c = config(db)
    if c is None:
        raise AppError(409, "platform_books_not_set", "Choose the company that keeps your books")
    return c


def ensure_accounts(db: Session, org: uuid.UUID) -> dict[str, Account]:
    """Create the platform's system accounts in `org` if missing. A code already used by the
    company's own account moves to the next free code."""
    out: dict[str, Account] = {}
    for sa in PLATFORM_ACCOUNTS:
        a = db.scalars(
            select(Account).where(Account.organization_id == org, Account.system_key == sa.key)
        ).first()
        if a is None:
            used = set(db.scalars(select(Account.code).where(Account.organization_id == org)))
            code = int(sa.code)
            while str(code) in used:
                code += 1
            a = Account(
                organization_id=org,
                code=str(code),
                name=sa.name,
                type=sa.type,
                group_name=sa.group,
                kind=sa.kind,
                system_key=sa.key,
            )
            db.add(a)
            db.flush()
        out[sa.key] = a
    return out


def account_balance(db: Session, org: uuid.UUID, account_id: uuid.UUID) -> Decimal:
    """Debit minus credit, all dates."""
    r = db.execute(
        select(
            func.coalesce(func.sum(JournalLine.debit), 0),
            func.coalesce(func.sum(JournalLine.credit), 0),
        ).where(JournalLine.organization_id == org, JournalLine.account_id == account_id)
    ).one()
    return (Decimal(r[0]) - Decimal(r[1])).quantize(CENT)


# ---------------------------------------------------------------------------------------------
# Posting payments


def pending_payments(db: Session, books_org: uuid.UUID, limit: int = SYNC_BATCH) -> list[Payment]:
    """Captured INR subscription charges not yet posted (failed ones are retried)."""
    posted = select(PlatformPaymentPosting.payment_id).where(
        PlatformPaymentPosting.status == "posted"
    )
    return list(
        db.scalars(
            select(Payment)
            .where(
                Payment.kind == "charge",
                Payment.status == "captured",
                Payment.currency_code == "INR",
                Payment.amount > 0,
                Payment.organization_id != books_org,
                Payment.id.not_in(posted),
            )
            .order_by(Payment.paid_at, Payment.id)
            .limit(limit)
        )
    )


def _customer_for(db: Session, books: PlatformBooks, tenant_org: uuid.UUID) -> Customer:
    """The paying company as a customer in the platform's books, kept up to date with its own
    books' legal name, GSTIN and state."""
    org = db.get(Organization, tenant_org)
    ts = db.get(AccountingSettings, tenant_org)
    name = ((ts.legal_name if ts else None) or (org.name if org else "Company"))[:200]
    gstin = gst.valid_gstin(ts.gstin) if ts else None
    region = gst.STATE_NAMES.get(ts.gst_state_code) if ts else None
    link = db.get(PlatformCustomer, tenant_org)
    c = None
    if link is not None and link.books_organization_id == books.organization_id:
        c = db.get(Customer, link.customer_id)
    if c is None:
        c = Customer(
            id=uuid.uuid4(),
            organization_id=books.organization_id,
            name=name,
            customer_type="commercial",
            notes="Subscribes to the platform",
        )
        db.add(c)
        db.flush()
        if link is None:
            db.add(
                PlatformCustomer(
                    tenant_organization_id=tenant_org,
                    books_organization_id=books.organization_id,
                    customer_id=c.id,
                )
            )
        else:
            link.books_organization_id = books.organization_id
            link.customer_id = c.id
    c.name = name
    c.gstin = gstin
    if region:
        c.region = region
    db.flush()
    return c


def carve(amount: Decimal, rate: Decimal, supply: str) -> tuple[gst.Tax, Decimal]:
    """Split an amount that includes GST into taxable value and tax; the remainder (a paisa or
    two) is round-off, so the invoice total is exactly the amount paid."""
    taxable = (amount * 100 / (100 + rate)).quantize(CENT, rounding=ROUND_HALF_UP)
    t = gst.line_tax(taxable, rate, supply)
    return t, amount - t.taxable - t.tax


def _service_period(p: Payment, on: date) -> tuple[date, date]:
    if p.period_start is None or p.period_end is None:
        return on, on
    start = ist_date(p.period_start)
    end = ist_date(p.period_end) - timedelta(days=1)
    return start, max(start, end)


def post_payment(
    db: Session, books: PlatformBooks, p: Payment, by: uuid.UUID | None
) -> tuple[SalesInvoice, Settlement]:
    """Post one payment: GST invoice, receipt into gateway clearing, revenue schedule."""
    org = books.organization_id
    s = ledger.settings_of(db, org)
    accts = ensure_accounts(db, org)
    if p.paid_at is None:  # pragma: no cover - the database requires it for captured payments
        raise AppError(422, "payment_not_captured", "The payment has no capture time")
    on = ist_date(p.paid_at)
    sales_locked(db, org, on)
    c = _customer_for(db, books, p.organization_id)
    pos = gst.state_from(c.gstin, None) or gst.state_from(None, c.region) or s.gst_state_code
    supply = gst.supply_type(s.gst_state_code, pos)
    tax_invoice = s.gst_registration == "regular"
    rate = gst.check_rate(books.gst_rate) if tax_invoice else ZERO
    t, round_off = carve(p.amount, rate, supply)
    start, end = _service_period(p, on)
    inv = SalesInvoice(
        id=uuid.uuid4(),
        organization_id=org,
        status="draft",
        kind="tax_invoice" if tax_invoice else "bill_of_supply",
        customer_id=c.id,
        customer_name=c.name,
        customer_gstin=c.gstin,
        invoice_date=on,
        place_of_supply=pos,
        supply_type=supply,
        subtotal=t.taxable,
        cgst=t.cgst,
        sgst=t.sgst,
        igst=t.igst,
        round_off=round_off,
        total=p.amount,
        notes=f"Subscription {start.isoformat()} to {end.isoformat()}. "
        f"Paid online, reference {p.provider_payment_id}"[:2000],
        created_by=by,
    )
    db.add(inv)
    db.flush()
    line = SalesInvoiceLine(
        organization_id=org,
        invoice_id=inv.id,
        line_no=1,
        description=f"Solar design software subscription, {start.isoformat()} to {end.isoformat()}",
        hsn_sac=books.sac_code,
        quantity=Decimal(1),
        unit_code="nos",
        unit_price=t.taxable,
        discount_percent=ZERO,
        taxable_value=t.taxable,
        gst_rate=rate,
        cgst=t.cgst,
        sgst=t.sgst,
        igst=t.igst,
        account_id=accts["deferred_revenue"].id,
    )
    db.add(line)
    db.flush()
    number = ledger.next_number(db, org, "INV", on)
    entry = posting.post_invoice(db, inv, [line], by, number)
    inv.number = number
    inv.journal_entry_id = entry.id
    inv.status = "issued"
    inv.issued_at = posting.now()
    db.flush()

    st = Settlement(
        id=uuid.uuid4(),
        organization_id=org,
        number=ledger.next_number(db, org, "RCT", on),
        direction="in",
        customer_id=c.id,
        settle_date=on,
        amount=p.amount,
        mode="other",
        account_id=accts["gateway_clearing"].id,
        reference=p.provider_payment_id[:80],
        notes=f"Collected by {p.provider}",
        created_by=by,
    )
    st.journal_entry_id = posting.post_settlement(db, st, c.name, by).id
    db.add(st)
    db.flush()
    db.add(
        SettlementAllocation(
            organization_id=org, settlement_id=st.id, invoice_id=inv.id, amount=p.amount
        )
    )
    db.add(
        PlatformRevenueSchedule(
            invoice_id=inv.id,
            organization_id=org,
            amount=t.taxable,
            service_start=start,
            service_end=end,
            recognised=ZERO,
        )
    )
    db.flush()
    return inv, st


@dataclass
class SyncResult:
    posted: int = 0
    failed: int = 0


def sync(db: Session, by: uuid.UUID | None) -> SyncResult:
    """Post every captured payment not yet posted. Each payment is its own transaction, so one
    failure does not hold up the rest; it is recorded and retried next time."""
    books = require_config(db)
    org = books.organization_id
    ledger.settings_of(db, org)
    ensure_accounts(db, org)
    db.commit()
    res = SyncResult()
    for pid in [p.id for p in pending_payments(db, org)]:
        p = db.scalars(select(Payment).where(Payment.id == pid).with_for_update()).one()
        prior = db.get(PlatformPaymentPosting, pid, with_for_update=True)
        if prior is not None and prior.status == "posted":
            db.rollback()
            continue
        try:
            inv, st = post_payment(db, books, p, by)
            if prior is None:
                db.add(
                    PlatformPaymentPosting(
                        payment_id=pid,
                        books_organization_id=org,
                        status="posted",
                        invoice_id=inv.id,
                        settlement_id=st.id,
                        attempts=1,
                    )
                )
            else:
                prior.status, prior.invoice_id, prior.settlement_id = "posted", inv.id, st.id
                prior.error, prior.attempts = None, prior.attempts + 1
                prior.books_organization_id = org
                prior.updated_at = datetime.now(UTC)
            db.commit()
            res.posted += 1
        except (AppError, SQLAlchemyError) as e:
            db.rollback()
            msg = (e.message if isinstance(e, AppError) else "Could not post: database error")[:500]
            if not isinstance(e, AppError):
                log.exception("platform payment %s could not be posted", pid)
            prior = db.get(PlatformPaymentPosting, pid, with_for_update=True)
            if prior is None:
                db.add(
                    PlatformPaymentPosting(
                        payment_id=pid,
                        books_organization_id=org,
                        status="failed",
                        error=msg,
                        attempts=1,
                    )
                )
            else:
                prior.error, prior.attempts = msg, prior.attempts + 1
                prior.updated_at = datetime.now(UTC)
            db.commit()
            res.failed += 1
    if res.posted or res.failed:
        record(
            db,
            action="platform.payments_posted",
            resource_type="platform_books",
            resource_id=None,
            organization_id=org,
            actor_user_id=by,
            metadata={"posted": res.posted, "failed": res.failed},
        )
        db.commit()
    return res


def sync_quietly(db: Session) -> None:
    """After a payment webhook: post what can be posted, never fail the webhook."""
    try:
        if config(db) is not None:
            sync(db, None)
    except Exception:  # noqa: BLE001 - the webhook must succeed; the owner can sync by hand
        db.rollback()
        log.exception("platform books sync after webhook failed")


# ---------------------------------------------------------------------------------------------
# Revenue recognition


def earned(sch: PlatformRevenueSchedule, through: date) -> Decimal:
    """Straight line by days, inclusive of both ends."""
    if through < sch.service_start:
        return ZERO
    days = (sch.service_end - sch.service_start).days + 1
    done = min((through - sch.service_start).days + 1, days)
    if done >= days:
        return sch.amount
    return (sch.amount * done / days).quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass
class Recognition:
    amount: Decimal
    schedules: int
    journal_entry_id: uuid.UUID | None


def recognise(db: Session, through: date, by: uuid.UUID | None) -> Recognition:
    """Move revenue earned up to `through` from deferred revenue to income, in one entry."""
    books = require_config(db)
    org = books.organization_id
    if through > today():
        raise AppError(422, "future_date", "Revenue can only be recognised up to today")
    accts = ensure_accounts(db, org)
    rows = list(
        db.scalars(
            select(PlatformRevenueSchedule)
            .join(SalesInvoice, SalesInvoice.id == PlatformRevenueSchedule.invoice_id)
            .where(
                PlatformRevenueSchedule.organization_id == org,
                PlatformRevenueSchedule.recognised < PlatformRevenueSchedule.amount,
                PlatformRevenueSchedule.service_start <= through,
                SalesInvoice.status == "issued",
                or_(
                    PlatformRevenueSchedule.recognised_through.is_(None),
                    PlatformRevenueSchedule.recognised_through < through,
                ),
            )
            .with_for_update(of=PlatformRevenueSchedule)
        )
    )
    total, touched = ZERO, 0
    for sch in rows:
        delta = earned(sch, through) - sch.recognised
        if delta > 0:
            sch.recognised += delta
            total += delta
            touched += 1
        sch.recognised_through = through
    if total == 0:
        db.commit()
        return Recognition(ZERO, 0, None)
    entry: JournalEntry = ledger.post(
        db,
        org,
        entry_date=through,
        lines=[
            Line(accts["deferred_revenue"].id, debit=total, description="Earned this period"),
            Line(accts["subscription_income"].id, credit=total, description="Subscriptions"),
        ],
        source_type="revenue_recognition",
        narration=f"Subscription revenue earned up to {through.isoformat()}",
        created_by=by,
    )
    record(
        db,
        action="platform.revenue_recognised",
        resource_type="journal_entry",
        resource_id=entry.id,
        organization_id=org,
        actor_user_id=by,
        metadata={"through": through.isoformat(), "amount": str(total), "invoices": touched},
    )
    db.commit()
    return Recognition(total, touched, entry.id)


# ---------------------------------------------------------------------------------------------
# Gateway payouts


def record_payout(
    db: Session,
    *,
    payout_date: date,
    amount: Decimal,
    fees: Decimal,
    bank_account_id: uuid.UUID,
    reference: str | None,
    by: uuid.UUID,
) -> JournalEntry:
    """The gateway paid `amount` into the bank and kept `fees`: Dr bank, Dr bank charges,
    Cr gateway clearing. Refused if it is more than the clearing account holds."""
    books = require_config(db)
    org = books.organization_id
    accts = ensure_accounts(db, org)
    bank = posting.check_account(
        db, org, bank_account_id, types=("asset",), kinds=("bank",), label="bank account"
    )
    if bank.id == accts["gateway_clearing"].id:
        raise AppError(422, "wrong_account", "Choose the bank account the payout went into")
    if payout_date > today():
        raise AppError(422, "future_date", "The payout date is in the future")
    gross = amount + fees
    held = account_balance(db, org, accts["gateway_clearing"].id)
    if gross > held:
        raise AppError(
            409,
            "payout_exceeds_clearing",
            f"The gateway holds {held} for you; this payout and fees come to {gross}",
        )
    lines = [Line(bank.id, debit=amount, description=reference)]
    if fees:
        lines.append(
            Line(ledger.system_account(db, org, "bank_charges").id, debit=fees, description="Fees")
        )
    lines.append(Line(accts["gateway_clearing"].id, credit=gross, description=reference))
    entry = ledger.post(
        db,
        org,
        entry_date=payout_date,
        lines=lines,
        source_type="gateway_payout",
        narration=f"Payment gateway payout{' ' + reference if reference else ''}",
        created_by=by,
    )
    record(
        db,
        action="platform.payout_recorded",
        resource_type="journal_entry",
        resource_id=entry.id,
        organization_id=org,
        actor_user_id=by,
        metadata={"amount": str(amount), "fees": str(fees), "number": entry.number},
    )
    db.commit()
    return entry
