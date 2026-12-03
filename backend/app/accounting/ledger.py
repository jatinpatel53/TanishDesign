"""The double-entry ledger every accounting feature posts through.

post() is the only way money moves in the books: it numbers the entry in the company's series for
its financial year (April to March), writes the entry and its lines, and the database refuses the
commit unless debits equal credits. Nothing is edited afterwards; reverse() posts the mirror image.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.accounting.chart import DEFAULT_CHART, Seed
from app.api.errors import AppError
from app.db.models import (
    Account,
    AccountingSequence,
    AccountingSettings,
    JournalEntry,
    JournalLine,
    Project,
)

CENT = Decimal("0.01")
MAX_LINES = 500


def fiscal_year(d: date) -> str:
    """Indian financial year label: 1 Apr 2026 - 31 Mar 2027 is '2026-27'."""
    start = d.year if d.month >= 4 else d.year - 1
    return f"{start}-{(start + 1) % 100:02d}"


def next_number(db: Session, org_id: uuid.UUID, series: str, on: date) -> str:
    fy = fiscal_year(on)
    stmt = (
        insert(AccountingSequence)
        .values(organization_id=org_id, series=series, fiscal_year=fy, next_value=2)
        .on_conflict_do_update(
            index_elements=["organization_id", "series", "fiscal_year"],
            set_={"next_value": AccountingSequence.next_value + 1},
        )
        .returning(AccountingSequence.next_value)
    )
    n = int(db.execute(stmt).scalar_one()) - 1
    return f"{series}/{fy}/{n:05d}"


def settings_of(db: Session, org_id: uuid.UUID) -> AccountingSettings:
    s = db.get(AccountingSettings, org_id)
    if s is None:
        raise AppError(409, "books_not_set_up", "Set up your books first")
    return s


def seed_chart(db: Session, org_id: uuid.UUID) -> int:
    """Create the default chart of accounts. Accounts that already exist are left as they are."""
    rows = [
        {
            "organization_id": org_id,
            "code": s.code,
            "name": s.name,
            "type": s.type,
            "group_name": s.group,
            "kind": s.kind,
            "system_key": s.key,
        }
        for s in DEFAULT_CHART
    ]
    res = db.execute(insert(Account).values(rows).on_conflict_do_nothing())
    return int(res.rowcount or 0)  # type: ignore[attr-defined]


def ensure_system_accounts(
    db: Session, org_id: uuid.UUID, seeds: Sequence[Seed]
) -> dict[str, Account]:
    """Create system accounts added after a company's chart was seeded. A code already used by
    one of the company's own accounts moves to the next free code."""
    out: dict[str, Account] = {}
    for sa in seeds:
        if sa.key is None:  # pragma: no cover - seeds are constants
            raise ValueError(f"seed {sa.code} has no system key")
        a = db.scalars(
            select(Account).where(Account.organization_id == org_id, Account.system_key == sa.key)
        ).first()
        if a is None:
            used = set(db.scalars(select(Account.code).where(Account.organization_id == org_id)))
            code = int(sa.code)
            while str(code) in used:
                code += 1
            a = Account(
                organization_id=org_id,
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


def system_account(db: Session, org_id: uuid.UUID, key: str) -> Account:
    a = db.scalars(
        select(Account).where(Account.organization_id == org_id, Account.system_key == key)
    ).first()
    if a is None:  # pragma: no cover - seeded at setup and never deleted
        raise RuntimeError(f"system account {key} missing")
    return a


@dataclass(frozen=True)
class Line:
    account_id: uuid.UUID
    debit: Decimal = Decimal(0)
    credit: Decimal = Decimal(0)
    description: str | None = None
    project_id: uuid.UUID | None = None


def post(
    db: Session,
    org_id: uuid.UUID,
    *,
    entry_date: date,
    lines: Sequence[Line],
    source_type: str,
    series: str = "JV",
    narration: str | None = None,
    source_id: uuid.UUID | None = None,
    reverses_id: uuid.UUID | None = None,
    created_by: uuid.UUID | None = None,
    number: str | None = None,
) -> JournalEntry:
    """Post a balanced entry. `number` is the source document's number when it has one (an
    invoice's journal entry carries the invoice number); otherwise the next in `series`.
    Raises 422 with a reason a person can act on; the database checks balance, lock date and
    immutability again at commit."""
    s = settings_of(db, org_id)
    if entry_date < s.books_start:
        raise AppError(422, "before_books_start", f"The books start on {s.books_start.isoformat()}")
    if s.lock_date is not None and entry_date <= s.lock_date:
        raise AppError(
            409, "period_locked", f"The books are locked up to {s.lock_date.isoformat()}"
        )
    if not 2 <= len(lines) <= MAX_LINES:
        raise AppError(422, "too_few_lines", "An entry needs at least two lines")
    clean: list[Line] = []
    for ln in lines:
        dr = ln.debit.quantize(CENT)
        cr = ln.credit.quantize(CENT)
        if dr < 0 or cr < 0 or (dr == 0) == (cr == 0):
            raise AppError(
                422, "invalid_line", "Each line needs either a debit or a credit, not both"
            )
        clean.append(Line(ln.account_id, dr, cr, ln.description, ln.project_id))
    dr_total = sum((ln.debit for ln in clean), Decimal(0))
    cr_total = sum((ln.credit for ln in clean), Decimal(0))
    if dr_total != cr_total:
        raise AppError(
            422,
            "not_balanced",
            f"Debits ({dr_total}) and credits ({cr_total}) must be equal",
            {"debit": str(dr_total), "credit": str(cr_total)},
        )
    ids = {ln.account_id for ln in clean}
    found = {
        a.id: a
        for a in db.scalars(
            select(Account).where(Account.organization_id == org_id, Account.id.in_(ids))
        )
    }
    if len(found) != len(ids):
        raise AppError(422, "account_not_found", "An account on this entry was not found")
    inactive = [a.code for a in found.values() if not a.is_active]
    if inactive and source_type != "reversal":
        raise AppError(
            422, "account_inactive", f"Account {', '.join(sorted(inactive))} is inactive"
        )
    projects = {ln.project_id for ln in clean if ln.project_id is not None}
    if projects:
        n = db.scalar(
            select(func.count()).where(Project.organization_id == org_id, Project.id.in_(projects))
        )
        if n != len(projects):
            raise AppError(422, "project_not_found", "A project on this entry was not found")
    entry = JournalEntry(
        organization_id=org_id,
        number=number or next_number(db, org_id, series, entry_date),
        entry_date=entry_date,
        narration=narration,
        source_type=source_type,
        source_id=source_id,
        reverses_id=reverses_id,
        total=dr_total,
        created_by=created_by,
    )
    db.add(entry)
    db.flush()
    db.add_all(
        JournalLine(
            entry_id=entry.id,
            organization_id=org_id,
            line_no=i,
            account_id=ln.account_id,
            debit=ln.debit,
            credit=ln.credit,
            description=ln.description,
            project_id=ln.project_id,
        )
        for i, ln in enumerate(clean, start=1)
    )
    db.flush()
    return entry


def lines_of(db: Session, entry_id: uuid.UUID) -> list[JournalLine]:
    return list(
        db.scalars(
            select(JournalLine)
            .where(JournalLine.entry_id == entry_id)
            .order_by(JournalLine.line_no)
        )
    )


def reverse(
    db: Session,
    org_id: uuid.UUID,
    entry: JournalEntry,
    *,
    on: date,
    created_by: uuid.UUID | None,
    narration: str | None = None,
) -> JournalEntry:
    if entry.reverses_id is not None:
        raise AppError(409, "is_reversal", "A reversal cannot itself be reversed")
    done = db.scalar(select(JournalEntry.id).where(JournalEntry.reverses_id == entry.id))
    if done is not None:
        raise AppError(409, "already_reversed", "This entry has already been reversed")
    if on < entry.entry_date:
        raise AppError(422, "reversal_before_entry", "A reversal cannot be dated before its entry")
    mirror = [
        Line(ln.account_id, ln.credit, ln.debit, ln.description, ln.project_id)
        for ln in lines_of(db, entry.id)
    ]
    return post(
        db,
        org_id,
        entry_date=on,
        lines=mirror,
        source_type="reversal",
        series="JV",
        narration=narration or f"Reversal of {entry.number}",
        source_id=entry.source_id,
        reverses_id=entry.id,
        created_by=created_by,
    )


@dataclass(frozen=True)
class BalanceRow:
    account: Account
    debit: Decimal
    credit: Decimal

    @property
    def balance(self) -> Decimal:
        """Positive on the account's normal side (debit for assets and expenses)."""
        if self.account.type in ("asset", "expense"):
            return self.debit - self.credit
        return self.credit - self.debit


def balances(
    db: Session,
    org_id: uuid.UUID,
    *,
    as_of: date,
    since: date | None = None,
    exclude_closing: bool = False,
) -> list[BalanceRow]:
    """Debit and credit totals per account for entries dated in [since, as_of].
    `exclude_closing` leaves out year-end closing entries and their reversals, so a profit and
    loss statement shows the year's trading rather than zero."""
    conds = [
        JournalEntry.organization_id == org_id,
        JournalEntry.entry_date <= as_of,
    ]
    if since is not None:
        conds.append(JournalEntry.entry_date >= since)
    if exclude_closing:
        closing = select(JournalEntry.id).where(
            JournalEntry.organization_id == org_id, JournalEntry.source_type == "year_close"
        )
        conds.append(JournalEntry.source_type != "year_close")
        conds.append(
            or_(JournalEntry.reverses_id.is_(None), JournalEntry.reverses_id.not_in(closing))
        )
    totals = {
        r.account_id: (Decimal(r.dr), Decimal(r.cr))
        for r in db.execute(
            select(
                JournalLine.account_id,
                func.coalesce(func.sum(JournalLine.debit), 0).label("dr"),
                func.coalesce(func.sum(JournalLine.credit), 0).label("cr"),
            )
            .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
            .where(*conds)
            .group_by(JournalLine.account_id)
        )
    }
    accounts = db.scalars(
        select(Account).where(Account.organization_id == org_id).order_by(Account.code)
    )
    return [
        BalanceRow(a, *totals.get(a.id, (Decimal(0), Decimal(0))))
        for a in accounts
        if a.id in totals
    ]


@dataclass(frozen=True)
class StatementRow:
    entry: JournalEntry
    line: JournalLine
    balance: Decimal


def statement(
    db: Session, org_id: uuid.UUID, account: Account, start: date, end: date, *, limit: int = 5000
) -> tuple[Decimal, list[StatementRow], Decimal]:
    """Opening balance, each posting in [start, end] with a running balance, closing balance.
    Balances are on the account's normal side (debit for assets and expenses)."""
    sign = Decimal(1) if account.type in ("asset", "expense") else Decimal(-1)
    before = db.execute(
        select(
            func.coalesce(func.sum(JournalLine.debit), 0),
            func.coalesce(func.sum(JournalLine.credit), 0),
        )
        .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
        .where(
            JournalLine.account_id == account.id,
            JournalEntry.organization_id == org_id,
            JournalEntry.entry_date < start,
        )
    ).one()
    opening = (sign * (Decimal(before[0]) - Decimal(before[1]))).quantize(CENT)
    running = opening
    rows = []
    for ln, e in db.execute(
        select(JournalLine, JournalEntry)
        .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
        .where(
            JournalLine.account_id == account.id,
            JournalEntry.organization_id == org_id,
            JournalEntry.entry_date >= start,
            JournalEntry.entry_date <= end,
        )
        .order_by(JournalEntry.entry_date, JournalEntry.created_at, JournalLine.line_no)
        .limit(limit)
    ):
        running += sign * (ln.debit - ln.credit)
        rows.append(StatementRow(e, ln, running))
    return opening, rows, running
