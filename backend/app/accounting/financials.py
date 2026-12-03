"""Financial statements, day book and year-end close (Phase 9.3, Advanced accounting).

Everything is read from the ledger, so the statements always agree with the trial balance.

Profit and loss  income and expense movements in a period, by Schedule III group. Year-end
                 closing entries (and their reversals) are left out, so a closed year still
                 shows its trading.
Balance sheet    asset, liability and equity balances at a date. Income and expense not yet
                 closed to retained earnings show as "Profit not yet closed", so it balances on
                 any day of the year.
Cash flow        direct method: every movement on bank and cash accounts, classed by the other
                 side of the entry (operating, investing, financing). Transfers between bank and
                 cash accounts cancel out.
Year close       one closing entry on 31 March that moves every income and expense balance to
                 retained earnings, then locks the books up to that date. Reopening reverses it.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.accounting import ledger, tiers
from app.accounting.ledger import Line
from app.accounting.router import JournalOut, _journal_out
from app.api.errors import AppError
from app.api.schemas import StrictIn
from app.audit import record
from app.auth.deps import DbDep
from app.db.models import Account, FiscalYearClose, JournalEntry, JournalLine
from app.tenancy.context import TenantContext, require_role

router = APIRouter(prefix="/api/v1/accounting", tags=["accounting"])

BookDep = Annotated[TenantContext, Depends(require_role("owner", "admin"))]
ZERO = Decimal("0.00")
Fy = Annotated[str, Field(pattern=r"^[0-9]{4}-[0-9]{2}$")]


def _range(
    db: Session, org: uuid.UUID, d_from: date | None, d_to: date | None
) -> tuple[date, date]:
    s = ledger.settings_of(db, org)
    end = d_to or date.today()
    start = d_from or max(s.books_start, fy_bounds(ledger.fiscal_year(end))[0])
    if end < start:
        raise AppError(422, "invalid_range", "date_to is before date_from")
    return start, end


def fy_bounds(fy: str) -> tuple[date, date]:
    start = int(fy[:4])
    if f"{start}-{(start + 1) % 100:02d}" != fy:
        raise AppError(422, "invalid_fiscal_year", "Write the financial year like 2025-26")
    return date(start, 4, 1), date(start + 1, 3, 31)


# ---------------------------------------------------------------- statements
class AccountAmount(BaseModel):
    account_id: uuid.UUID | None
    code: str
    name: str
    amount: Decimal


class Group(BaseModel):
    name: str
    amount: Decimal
    accounts: list[AccountAmount]


def _groups(rows: list[tuple[Account, Decimal]]) -> tuple[list[Group], Decimal]:
    by: dict[str, list[AccountAmount]] = defaultdict(list)
    for a, amt in rows:
        if amt:
            by[a.group_name].append(AccountAmount(account_id=a.id, code=a.code, name=a.name,
                                                  amount=amt))  # fmt: skip
    groups = [
        Group(name=g, amount=sum((x.amount for x in xs), ZERO), accounts=xs) for g, xs in by.items()
    ]
    groups.sort(key=lambda g: min(x.code for x in g.accounts))
    return groups, sum((g.amount for g in groups), ZERO)


class ProfitAndLoss(BaseModel):
    date_from: date
    date_to: date
    income: list[Group]
    expenses: list[Group]
    total_income: Decimal
    total_expenses: Decimal
    profit: Decimal


@router.get("/reports/profit-and-loss")
def profit_and_loss(
    tenant: BookDep, db: DbDep, date_from: date | None = None, date_to: date | None = None
) -> ProfitAndLoss:
    org = tenant.organization_id
    tiers.require(db, org, "reports.financial")
    start, end = _range(db, org, date_from, date_to)
    rows = ledger.balances(db, org, as_of=end, since=start, exclude_closing=True)
    inc, ti = _groups([(r.account, r.balance) for r in rows if r.account.type == "income"])
    exp, te = _groups([(r.account, r.balance) for r in rows if r.account.type == "expense"])
    return ProfitAndLoss(
        date_from=start, date_to=end, income=inc, expenses=exp, total_income=ti,
        total_expenses=te, profit=ti - te,
    )  # fmt: skip


class BalanceSheet(BaseModel):
    as_of: date
    assets: list[Group]
    liabilities: list[Group]
    equity: list[Group]
    total_assets: Decimal
    total_liabilities: Decimal
    total_equity: Decimal
    unclosed_profit: Decimal
    balanced: bool


@router.get("/reports/balance-sheet")
def balance_sheet(tenant: BookDep, db: DbDep, as_of: date | None = None) -> BalanceSheet:
    org = tenant.organization_id
    tiers.require(db, org, "reports.financial")
    on = as_of or date.today()
    rows = ledger.balances(db, org, as_of=on)
    a, ta = _groups([(r.account, r.balance) for r in rows if r.account.type == "asset"])
    li, tl = _groups([(r.account, r.balance) for r in rows if r.account.type == "liability"])
    eq_rows = [(r.account, r.balance) for r in rows if r.account.type == "equity"]
    profit = sum((r.balance for r in rows if r.account.type == "income"), ZERO) - sum(
        (r.balance for r in rows if r.account.type == "expense"), ZERO
    )
    eq, te = _groups(eq_rows)
    if profit:
        eq.append(
            Group(
                name="Profit not yet closed",
                amount=profit,
                accounts=[AccountAmount(account_id=None, code="", name="Profit and loss",
                                        amount=profit)],
            )
        )  # fmt: skip
        te += profit
    return BalanceSheet(
        as_of=on, assets=a, liabilities=li, equity=eq, total_assets=ta, total_liabilities=tl,
        total_equity=te, unclosed_profit=profit, balanced=ta == tl + te,
    )  # fmt: skip


class FlowLine(BaseModel):
    group: str
    inflow: Decimal
    outflow: Decimal


class CashFlow(BaseModel):
    date_from: date
    date_to: date
    opening: Decimal
    operating: list[FlowLine]
    investing: list[FlowLine]
    financing: list[FlowLine]
    net_operating: Decimal
    net_investing: Decimal
    net_financing: Decimal
    closing: Decimal


def _activity(a: Account) -> str:
    if a.type == "equity" or (a.type == "liability" and a.group_name == "Borrowings"):
        return "financing"
    if a.type == "asset" and a.group_name in ("Fixed assets", "Investments"):
        return "investing"
    return "operating"


@router.get("/reports/cash-flow")
def cash_flow(
    tenant: BookDep, db: DbDep, date_from: date | None = None, date_to: date | None = None
) -> CashFlow:
    """Each entry's cash movement is split over its other lines: a line's (credit - debit) is
    exactly the cash it brought in, since the entry balances."""
    org = tenant.organization_id
    tiers.require(db, org, "reports.financial")
    start, end = _range(db, org, date_from, date_to)
    accounts = {a.id: a for a in db.scalars(select(Account).where(Account.organization_id == org))}
    cash = {i for i, a in accounts.items() if a.kind in ("bank", "cash")}
    opening = sum(
        (r.balance for r in ledger.balances(db, org, as_of=start - timedelta(days=1))
         if r.account.id in cash),
        ZERO,
    )  # fmt: skip
    touched = (
        select(JournalLine.entry_id)
        .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
        .where(
            JournalEntry.organization_id == org,
            JournalEntry.entry_date.between(start, end),
            JournalLine.account_id.in_(cash),
        )
    )
    flows: dict[str, dict[str, list[Decimal]]] = {
        k: defaultdict(lambda: [ZERO, ZERO]) for k in ("operating", "investing", "financing")
    }
    for ln in db.scalars(
        select(JournalLine).where(
            JournalLine.entry_id.in_(touched), JournalLine.account_id.not_in(cash)
        )
    ):
        a = accounts[ln.account_id]
        effect = ln.credit - ln.debit
        slot = flows[_activity(a)][a.group_name]
        if effect > 0:
            slot[0] += effect
        else:
            slot[1] -= effect

    def lines(k: str) -> tuple[list[FlowLine], Decimal]:
        out = [FlowLine(group=g, inflow=v[0], outflow=v[1]) for g, v in sorted(flows[k].items())]
        return out, sum((x.inflow - x.outflow for x in out), ZERO)

    op, nop = lines("operating")
    inv, ninv = lines("investing")
    fin, nfin = lines("financing")
    return CashFlow(
        date_from=start, date_to=end, opening=opening, operating=op, investing=inv,
        financing=fin, net_operating=nop, net_investing=ninv, net_financing=nfin,
        closing=opening + nop + ninv + nfin,
    )  # fmt: skip


@router.get("/reports/day-book")
def day_book(
    tenant: BookDep,
    db: DbDep,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> list[JournalOut]:
    """Every entry in date order, with its lines."""
    org = tenant.organization_id
    tiers.require(db, org, "reports.financial")
    start = date_from or date.today()
    end = date_to or start
    if end < start:
        raise AppError(422, "invalid_range", "date_to is before date_from")
    q = (
        select(JournalEntry)
        .where(JournalEntry.organization_id == org, JournalEntry.entry_date.between(start, end))
        .order_by(JournalEntry.entry_date, JournalEntry.created_at, JournalEntry.number)
    )
    return [_journal_out(db, e, with_lines=True) for e in db.scalars(q.limit(limit).offset(offset))]


# ---------------------------------------------------------------- year-end close
class YearCloseIn(StrictIn):
    fiscal_year: Fy


class YearCloseOut(BaseModel):
    fiscal_year: str
    period_end: date
    journal_entry_id: uuid.UUID | None
    journal_number: str | None
    profit: Decimal
    created_at: object


class YearCloseStatus(BaseModel):
    closed: list[YearCloseOut]
    next_to_close: str | None  # the earliest ended year not yet closed
    lock_date: date | None


def _close_out(db: Session, c: FiscalYearClose) -> YearCloseOut:
    num = (
        db.scalar(select(JournalEntry.number).where(JournalEntry.id == c.journal_entry_id))
        if c.journal_entry_id
        else None
    )
    return YearCloseOut(
        fiscal_year=c.fiscal_year, period_end=c.period_end, journal_entry_id=c.journal_entry_id,
        journal_number=num, profit=c.profit, created_at=c.created_at,
    )  # fmt: skip


def _audit(db: Session, t: TenantContext, action: str, fy: str, **m: object) -> None:
    record(
        db,
        action=action,
        resource_type="fiscal_year",
        resource_id=None,
        organization_id=t.organization_id,
        actor_user_id=t.user_id,
        metadata={"fiscal_year": fy, **m},
    )


@router.get("/year-close")
def year_close_status(tenant: BookDep, db: DbDep) -> YearCloseStatus:
    org = tenant.organization_id
    tiers.require(db, org, "year.close")
    s = ledger.settings_of(db, org)
    closes = list(
        db.scalars(
            select(FiscalYearClose)
            .where(FiscalYearClose.organization_id == org)
            .order_by(FiscalYearClose.period_end)
        )
    )
    done = {c.fiscal_year for c in closes}
    nxt = None
    fy = ledger.fiscal_year(s.books_start)
    while fy_bounds(fy)[1] < date.today():
        if fy not in done:
            nxt = fy
            break
        y = int(fy[:4]) + 1
        fy = f"{y}-{(y + 1) % 100:02d}"
    return YearCloseStatus(
        closed=[_close_out(db, c) for c in closes], next_to_close=nxt, lock_date=s.lock_date
    )


@router.post("/year-close", status_code=status.HTTP_201_CREATED)
def close_year(body: YearCloseIn, tenant: BookDep, db: DbDep) -> YearCloseOut:
    org = tenant.organization_id
    tiers.require(db, org, "year.close")
    s = ledger.settings_of(db, org)
    start, end = fy_bounds(body.fiscal_year)
    if end >= date.today():
        raise AppError(409, "year_not_over", "A year can be closed once it has ended")
    if end < s.books_start:
        raise AppError(422, "before_books_start", "The books start after this year")
    if db.get(FiscalYearClose, (org, body.fiscal_year)) is not None:
        raise AppError(409, "year_closed", f"{body.fiscal_year} is already closed")
    later = db.scalar(
        select(FiscalYearClose.fiscal_year).where(
            FiscalYearClose.organization_id == org, FiscalYearClose.period_end > end
        )
    )
    if later:
        raise AppError(409, "later_year_closed", f"{later} is closed; close years in order")
    if s.lock_date is not None and s.lock_date >= end:
        raise AppError(
            409,
            "period_locked",
            f"The books are locked to {s.lock_date.isoformat()}. Move the lock date before "
            f"{end.isoformat()} to close the year.",
        )
    # Everything not yet closed up to the year end, including earlier unclosed years.
    rows = [
        r
        for r in ledger.balances(db, org, as_of=end)
        if r.account.type in ("income", "expense") and r.balance
    ]
    lines: list[Line] = []
    profit = ZERO
    for r in rows:
        bal = r.balance
        if r.account.type == "income":
            profit += bal
            lines.append(
                Line(r.account.id, debit=bal) if bal > 0 else Line(r.account.id, credit=-bal)
            )
        else:
            profit -= bal
            lines.append(
                Line(r.account.id, credit=bal) if bal > 0 else Line(r.account.id, debit=-bal)
            )
    entry = None
    if lines:
        re_ = ledger.system_account(db, org, "retained_earnings").id
        if profit > 0:
            lines.append(Line(re_, credit=profit, description="Profit for the year"))
        elif profit < 0:
            lines.append(Line(re_, debit=-profit, description="Loss for the year"))
        entry = ledger.post(
            db,
            org,
            entry_date=end,
            lines=lines,
            source_type="year_close",
            series="YC",
            narration=f"Closing {body.fiscal_year}: income and expense to retained earnings",
            created_by=tenant.user_id,
        )
    c = FiscalYearClose(
        organization_id=org,
        fiscal_year=body.fiscal_year,
        period_end=end,
        journal_entry_id=entry.id if entry else None,
        profit=profit,
        closed_by=tenant.user_id,
    )
    db.add(c)
    s.lock_date = end
    db.flush()
    _audit(db, tenant, "accounting.year_closed", body.fiscal_year, profit=str(profit))
    db.commit()
    db.refresh(c)
    return _close_out(db, c)


@router.post("/year-close/{fiscal_year}/reopen")
def reopen_year(
    fiscal_year: Annotated[str, Field(pattern=r"^[0-9]{4}-[0-9]{2}$")],
    tenant: BookDep,
    db: DbDep,
) -> YearCloseStatus:
    """Reverse the closing entry and move the lock date back to the day before the year end,
    so entries can be posted in the year again. Later closed years must be reopened first."""
    org = tenant.organization_id
    tiers.require(db, org, "year.close")
    if tenant.role != "owner":
        raise AppError(403, "owner_only", "Only the owner can reopen a closed year")
    fy_bounds(fiscal_year)
    c = db.get(FiscalYearClose, (org, fiscal_year))
    if c is None:
        raise AppError(404, "year_not_closed", f"{fiscal_year} is not closed")
    later = db.scalar(
        select(FiscalYearClose.fiscal_year).where(
            FiscalYearClose.organization_id == org, FiscalYearClose.period_end > c.period_end
        )
    )
    if later:
        raise AppError(409, "later_year_closed", f"Reopen {later} first")
    s = ledger.settings_of(db, org)
    if s.lock_date is not None and s.lock_date >= c.period_end:
        s.lock_date = max(c.period_end - timedelta(days=1), s.books_start - timedelta(days=1))
        db.flush()
    if c.journal_entry_id is not None:
        e = db.get(JournalEntry, c.journal_entry_id)
        assert e is not None  # noqa: S101 - composite FK
        ledger.reverse(
            db, org, e, on=c.period_end, created_by=tenant.user_id,
            narration=f"Reopening {fiscal_year}",
        )  # fmt: skip
    db.delete(c)
    db.flush()
    _audit(db, tenant, "accounting.year_reopened", fiscal_year)
    db.commit()
    return year_close_status(tenant, db)
