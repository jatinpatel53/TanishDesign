"""Bank statement import and reconciliation (Phase 9.6b, Advanced).

Import the bank's CSV statement for a bank account; each transaction is then matched to the
journal line on that account for the same amount (automatically when there is exactly one close
candidate, or by hand), ignored, or posted straight from the statement (bank charges, interest)
as a journal entry. The reconciliation statement explains the difference between the books and
the bank: deposits and payments in the books not yet on the statement, and statement lines not
yet in the books.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.accounting import bankcsv, ledger, posting, tiers
from app.accounting.ledger import Line
from app.api.errors import AppError
from app.api.schemas import StrictIn
from app.audit import record
from app.auth.deps import DbDep
from app.db.models import (
    Account,
    BankStatementImport,
    BankStatementLine,
    JournalEntry,
    JournalLine,
)
from app.tenancy.context import TenantContext, require_role

router = APIRouter(prefix="/api/v1/accounting/bank", tags=["accounting"])
BookDep = Annotated[TenantContext, Depends(require_role("owner", "admin"))]

ZERO = Decimal("0.00")
MATCH_DAYS = 7
MAX_CSV = 2_000_000
IST = timezone(timedelta(hours=5, minutes=30))


def _bank(db: Session, org: uuid.UUID, account_id: uuid.UUID) -> Account:
    return posting.check_account(
        db, org, account_id, types=("asset",), kinds=("bank",), label="bank account"
    )


def _line(db: Session, org: uuid.UUID, line_id: uuid.UUID) -> BankStatementLine:
    s = db.scalars(
        select(BankStatementLine)
        .where(BankStatementLine.id == line_id, BankStatementLine.organization_id == org)
        .with_for_update()
    ).first()
    if s is None:
        raise AppError(404, "statement_line_not_found", "Statement line not found")
    return s


def _matched_ids(db: Session, org: uuid.UUID, account_id: uuid.UUID) -> set[uuid.UUID]:
    return set(
        db.scalars(
            select(BankStatementLine.journal_line_id).where(
                BankStatementLine.organization_id == org,
                BankStatementLine.account_id == account_id,
                BankStatementLine.journal_line_id.is_not(None),
            )
        )
    )


def open_book_lines(
    db: Session, org: uuid.UUID, account_id: uuid.UUID, as_of: date | None = None
) -> list[tuple[JournalLine, JournalEntry]]:
    """Journal lines on the bank account not matched to the statement. An entry and its
    reversal that are both unmatched cancel out and are left out."""
    matched = _matched_ids(db, org, account_id)
    q = (
        select(JournalLine, JournalEntry)
        .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
        .where(JournalLine.organization_id == org, JournalLine.account_id == account_id)
        .order_by(JournalEntry.entry_date, JournalEntry.created_at, JournalLine.line_no)
    )
    if as_of is not None:
        q = q.where(JournalEntry.entry_date <= as_of)
    rows = [(r[0], r[1]) for r in db.execute(q) if r[0].id not in matched]
    by_entry: dict[uuid.UUID, Decimal] = {}
    for ln, _ in rows:
        by_entry[ln.entry_id] = by_entry.get(ln.entry_id, ZERO) + ln.debit - ln.credit
    drop: set[uuid.UUID] = set()
    for _, e in rows:
        if (
            e.reverses_id is not None
            and e.reverses_id in by_entry
            and by_entry[e.reverses_id] + by_entry[e.id] == 0
        ):
            drop |= {e.id, e.reverses_id}
    return [(ln, e) for ln, e in rows if ln.entry_id not in drop]


def auto_match(db: Session, org: uuid.UUID, account_id: uuid.UUID, by: uuid.UUID) -> int:
    stmt = list(
        db.scalars(
            select(BankStatementLine)
            .where(
                BankStatementLine.organization_id == org,
                BankStatementLine.account_id == account_id,
                BankStatementLine.status == "unmatched",
            )
            .order_by(BankStatementLine.txn_date, BankStatementLine.created_at)
            .with_for_update()
        )
    )
    if not stmt:
        return 0
    book = open_book_lines(db, org, account_id)
    used: set[uuid.UUID] = set()
    n = 0
    now = datetime.now(UTC)
    for s in stmt:
        window = timedelta(days=MATCH_DAYS)
        cands = [
            (ln, e)
            for ln, e in book
            if ln.id not in used
            and ln.debit - ln.credit == s.amount
            and abs(e.entry_date - s.txn_date) <= window
        ]
        pick = None
        if s.reference and len(s.reference) >= 4:
            ref = s.reference.lower()
            hits = [
                c
                for c in cands
                if ref in (c[1].narration or "").lower() or ref in (c[0].description or "").lower()
            ]
            if len(hits) == 1:
                pick = hits[0]
        if pick is None and len(cands) == 1:
            pick = cands[0]
        if pick is not None:
            used.add(pick[0].id)
            s.status, s.journal_line_id = "matched", pick[0].id
            s.matched_by, s.matched_at = by, now
            n += 1
    db.flush()
    return n


# ---------------------------------------------------------------------------------------------


class BankAccountOut(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    book_balance: Decimal
    statement_lines: int
    unmatched: int
    last_statement_date: date | None


@router.get("/accounts")
def bank_accounts(tenant: BookDep, db: DbDep) -> list[BankAccountOut]:
    org = tenant.organization_id
    tiers.require(db, org, "bank.reconcile")
    ledger.settings_of(db, org)
    accts = db.scalars(
        select(Account)
        .where(Account.organization_id == org, Account.kind == "bank", Account.is_active)
        .order_by(Account.code)
    )
    out = []
    for a in accts:
        bal = db.execute(
            select(func.coalesce(func.sum(JournalLine.debit - JournalLine.credit), 0)).where(
                JournalLine.organization_id == org, JournalLine.account_id == a.id
            )
        ).scalar_one()
        st = db.execute(
            select(
                func.count(),
                func.count().filter(BankStatementLine.status == "unmatched"),
                func.max(BankStatementLine.txn_date),
            ).where(BankStatementLine.organization_id == org, BankStatementLine.account_id == a.id)
        ).one()
        out.append(
            BankAccountOut(
                id=a.id,
                code=a.code,
                name=a.name,
                book_balance=Decimal(bal).quantize(Decimal("0.01")),
                statement_lines=st[0],
                unmatched=st[1],
                last_statement_date=st[2],
            )
        )
    return out


class ImportIn(StrictIn):
    csv: str = Field(min_length=1, max_length=MAX_CSV)
    filename: str | None = Field(default=None, max_length=200)


class ImportOut(BaseModel):
    added: int
    skipped: int
    matched: int
    errors: list[dict[str, object]]


@router.post("/{account_id}/import", status_code=status.HTTP_201_CREATED)
def import_statement(
    account_id: uuid.UUID, body: ImportIn, tenant: BookDep, db: DbDep
) -> ImportOut:
    org = tenant.organization_id
    tiers.require(db, org, "bank.reconcile")
    ledger.settings_of(db, org)
    acct = _bank(db, org, account_id)
    parsed = bankcsv.parse(body.csv)
    if not parsed.rows:
        msg = parsed.errors[0][1] if parsed.errors else "No transactions found"
        raise AppError(422, "statement_unreadable", msg)
    imp = BankStatementImport(
        id=uuid.uuid4(),
        organization_id=org,
        account_id=acct.id,
        filename=body.filename,
        added=0,
        skipped=0,
        created_by=tenant.user_id,
    )
    db.add(imp)
    db.flush()
    res = db.execute(
        insert(BankStatementLine)
        .values(
            [
                {
                    "organization_id": org,
                    "account_id": acct.id,
                    "import_id": imp.id,
                    "txn_date": r.txn_date,
                    "description": r.description,
                    "reference": r.reference,
                    "amount": r.amount,
                    "balance": r.balance,
                    "fingerprint": r.fingerprint,
                }
                for r in parsed.rows
            ]
        )
        .on_conflict_do_nothing(index_elements=["organization_id", "account_id", "fingerprint"])
        .returning(BankStatementLine.id)
    )
    added = len(res.all())
    imp.added, imp.skipped = added, len(parsed.rows) - added
    matched = auto_match(db, org, acct.id, tenant.user_id)
    record(
        db,
        action="accounting.bank_statement_imported",
        resource_type="account",
        resource_id=acct.id,
        organization_id=org,
        actor_user_id=tenant.user_id,
        metadata={"added": added, "skipped": imp.skipped, "matched": matched},
    )
    db.commit()
    return ImportOut(
        added=added,
        skipped=imp.skipped,
        matched=matched,
        errors=[{"line": n, "message": m} for n, m in parsed.errors[:50]],
    )


@router.post("/{account_id}/auto-match")
def run_auto_match(account_id: uuid.UUID, tenant: BookDep, db: DbDep) -> dict[str, int]:
    org = tenant.organization_id
    tiers.require(db, org, "bank.reconcile")
    acct = _bank(db, org, account_id)
    n = auto_match(db, org, acct.id, tenant.user_id)
    db.commit()
    return {"matched": n}


class StatementLineOut(BaseModel):
    id: uuid.UUID
    txn_date: date
    description: str
    reference: str | None
    amount: Decimal
    balance: Decimal | None
    status: str
    journal_line_id: uuid.UUID | None
    journal_number: str | None


class BookLineOut(BaseModel):
    journal_line_id: uuid.UUID
    entry_id: uuid.UUID
    number: str
    entry_date: date
    narration: str | None
    description: str | None
    amount: Decimal  # money into the bank positive


class ReconciliationOut(BaseModel):
    account_id: uuid.UUID
    as_of: date
    book_balance: Decimal
    deposits_not_on_statement: Decimal
    payments_not_on_statement: Decimal
    statement_not_in_books: Decimal
    expected_statement_balance: Decimal
    statement_balance: Decimal | None
    difference: Decimal | None
    statement_lines: list[StatementLineOut]
    book_lines: list[BookLineOut]


@router.get("/{account_id}")
def reconciliation(
    account_id: uuid.UUID,
    tenant: BookDep,
    db: DbDep,
    as_of: date | None = None,
    show: Annotated[str, Query(pattern="^(open|all)$")] = "open",
) -> ReconciliationOut:
    org = tenant.organization_id
    tiers.require(db, org, "bank.reconcile")
    acct = _bank(db, org, account_id)
    on = as_of or datetime.now(IST).date()
    book_balance = Decimal(
        db.execute(
            select(func.coalesce(func.sum(JournalLine.debit - JournalLine.credit), 0))
            .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
            .where(
                JournalLine.organization_id == org,
                JournalLine.account_id == acct.id,
                JournalEntry.entry_date <= on,
            )
        ).scalar_one()
    ).quantize(Decimal("0.01"))
    book = open_book_lines(db, org, acct.id, on)
    deposits = sum((ln.debit for ln, _ in book), ZERO)
    payments = sum((ln.credit for ln, _ in book), ZERO)
    q = select(BankStatementLine).where(
        BankStatementLine.organization_id == org,
        BankStatementLine.account_id == acct.id,
        BankStatementLine.txn_date <= on,
    )
    unmatched_sum = db.execute(
        select(func.coalesce(func.sum(BankStatementLine.amount), 0)).where(
            BankStatementLine.organization_id == org,
            BankStatementLine.account_id == acct.id,
            BankStatementLine.txn_date <= on,
            BankStatementLine.status == "unmatched",
        )
    ).scalar_one()
    unmatched_sum = Decimal(unmatched_sum).quantize(Decimal("0.01"))
    last = db.scalars(
        q.where(BankStatementLine.balance.is_not(None))
        .order_by(BankStatementLine.txn_date.desc(), BankStatementLine.created_at.desc())
        .limit(1)
    ).first()
    expected = book_balance - deposits + payments + unmatched_sum
    if show == "open":
        q = q.where(BankStatementLine.status == "unmatched")
    lines = list(
        db.scalars(q.order_by(BankStatementLine.txn_date, BankStatementLine.created_at).limit(1000))
    )
    numbers = {
        r[0]: r[1]
        for r in db.execute(
            select(JournalLine.id, JournalEntry.number)
            .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
            .where(JournalLine.id.in_([s.journal_line_id for s in lines if s.journal_line_id]))
        )
    }
    return ReconciliationOut(
        account_id=acct.id,
        as_of=on,
        book_balance=book_balance,
        deposits_not_on_statement=deposits,
        payments_not_on_statement=payments,
        statement_not_in_books=unmatched_sum,
        expected_statement_balance=expected,
        statement_balance=last.balance if last else None,
        difference=(last.balance - expected) if last and last.balance is not None else None,
        statement_lines=[
            StatementLineOut(
                id=s.id,
                txn_date=s.txn_date,
                description=s.description,
                reference=s.reference,
                amount=s.amount,
                balance=s.balance,
                status=s.status,
                journal_line_id=s.journal_line_id,
                journal_number=numbers.get(s.journal_line_id) if s.journal_line_id else None,
            )
            for s in lines
        ],
        book_lines=[
            BookLineOut(
                journal_line_id=ln.id,
                entry_id=e.id,
                number=e.number,
                entry_date=e.entry_date,
                narration=e.narration,
                description=ln.description,
                amount=ln.debit - ln.credit,
            )
            for ln, e in book
        ],
    )


def _audit(db: Session, t: TenantContext, action: str, s: BankStatementLine) -> None:
    record(
        db,
        action=action,
        resource_type="bank_statement_line",
        resource_id=s.id,
        organization_id=t.organization_id,
        actor_user_id=t.user_id,
        metadata={"amount": str(s.amount), "date": s.txn_date.isoformat()},
    )


class MatchIn(StrictIn):
    journal_line_id: uuid.UUID


@router.post("/lines/{line_id}/match")
def match(line_id: uuid.UUID, body: MatchIn, tenant: BookDep, db: DbDep) -> StatementLineOut:
    org = tenant.organization_id
    tiers.require(db, org, "bank.reconcile")
    s = _line(db, org, line_id)
    if s.status != "unmatched":
        raise AppError(409, "line_not_open", "This statement line is already matched or ignored")
    jl = db.scalars(
        select(JournalLine).where(
            JournalLine.id == body.journal_line_id,
            JournalLine.organization_id == org,
            JournalLine.account_id == s.account_id,
        )
    ).first()
    if jl is None:
        raise AppError(422, "journal_line_not_found", "That entry is not on this bank account")
    if jl.debit - jl.credit != s.amount:
        raise AppError(422, "amount_mismatch", "The amounts are different")
    if jl.id in _matched_ids(db, org, s.account_id):
        raise AppError(409, "already_matched", "That entry is already matched")
    s.status, s.journal_line_id = "matched", jl.id
    s.matched_by, s.matched_at = tenant.user_id, datetime.now(UTC)
    _audit(db, tenant, "accounting.bank_line_matched", s)
    db.commit()
    return _line_out(db, s)


@router.post("/lines/{line_id}/unmatch")
def unmatch(line_id: uuid.UUID, tenant: BookDep, db: DbDep) -> StatementLineOut:
    org = tenant.organization_id
    tiers.require(db, org, "bank.reconcile")
    s = _line(db, org, line_id)
    if s.status == "unmatched":
        raise AppError(409, "line_open", "This statement line is not matched or ignored")
    s.status, s.journal_line_id, s.matched_by, s.matched_at = "unmatched", None, None, None
    _audit(db, tenant, "accounting.bank_line_unmatched", s)
    db.commit()
    return _line_out(db, s)


@router.post("/lines/{line_id}/ignore")
def ignore(line_id: uuid.UUID, tenant: BookDep, db: DbDep) -> StatementLineOut:
    """For a line that will never be in the books (a bank error reversed the same day)."""
    org = tenant.organization_id
    tiers.require(db, org, "bank.reconcile")
    s = _line(db, org, line_id)
    if s.status != "unmatched":
        raise AppError(409, "line_not_open", "This statement line is already matched or ignored")
    s.status, s.matched_by, s.matched_at = "ignored", tenant.user_id, datetime.now(UTC)
    _audit(db, tenant, "accounting.bank_line_ignored", s)
    db.commit()
    return _line_out(db, s)


class PostIn(StrictIn):
    account_id: uuid.UUID
    narration: str | None = Field(default=None, max_length=300)


@router.post("/lines/{line_id}/post", status_code=status.HTTP_201_CREATED)
def post_line(line_id: uuid.UUID, body: PostIn, tenant: BookDep, db: DbDep) -> StatementLineOut:
    """Book a statement line that is not in the books yet (bank charges, interest) and match
    it. Customer receipts and supplier payments go through their own screens instead."""
    org = tenant.organization_id
    tiers.require(db, org, "bank.reconcile")
    s = _line(db, org, line_id)
    if s.status != "unmatched":
        raise AppError(409, "line_not_open", "This statement line is already matched or ignored")
    other = posting.check_account(
        db, org, body.account_id,
        types=("asset", "liability", "equity", "income", "expense"),
        kinds=("general", "tax", "cash", "bank"),
        label="account",
    )  # fmt: skip
    if other.id == s.account_id:
        raise AppError(422, "same_account", "Choose the other side of the entry")
    amt = abs(s.amount)
    bank_line = (
        Line(s.account_id, debit=amt, description=s.reference)
        if s.amount > 0
        else Line(s.account_id, credit=amt, description=s.reference)
    )
    other_line = (
        Line(other.id, credit=amt, description=s.description[:200])
        if s.amount > 0
        else Line(other.id, debit=amt, description=s.description[:200])
    )
    entry = ledger.post(
        db,
        org,
        entry_date=s.txn_date,
        lines=[bank_line, other_line],
        source_type="bank_statement",
        source_id=s.id,
        narration=(body.narration or s.description)[:500],
        created_by=tenant.user_id,
    )
    jl = db.scalars(
        select(JournalLine).where(
            JournalLine.entry_id == entry.id, JournalLine.account_id == s.account_id
        )
    ).one()
    s.status, s.journal_line_id = "matched", jl.id
    s.matched_by, s.matched_at = tenant.user_id, datetime.now(UTC)
    _audit(db, tenant, "accounting.bank_line_posted", s)
    db.commit()
    return _line_out(db, s)


def _line_out(db: Session, s: BankStatementLine) -> StatementLineOut:
    number = None
    if s.journal_line_id:
        number = db.scalar(
            select(JournalEntry.number)
            .join(JournalLine, JournalLine.entry_id == JournalEntry.id)
            .where(JournalLine.id == s.journal_line_id)
        )
    return StatementLineOut(
        id=s.id,
        txn_date=s.txn_date,
        description=s.description,
        reference=s.reference,
        amount=s.amount,
        balance=s.balance,
        status=s.status,
        journal_line_id=s.journal_line_id,
        journal_number=number,
    )
