"""Fixed assets and depreciation (Phase 9.6a, Advanced).

The register sits beside the ledger. Buying an asset is posted as usual (supplier bill, expense or
journal to a fixed-asset account); the register then records the cost, the date it was put to use
and how it is depreciated.

Depreciation is by days (365 a year), up to a date, for every active asset, in one entry:
    Dr Depreciation   Cr Accumulated depreciation
Straight line (SLM): (cost - salvage) x rate a year. Written-down value (WDV): the value at the
start of each financial year x rate, so it falls year by year. Nothing goes below salvage value.
The latest run can be undone: its entry is reversed and every asset goes back to where it was.

Disposal charges depreciation up to the sale date, removes the cost and accumulated depreciation,
books what was received into a bank or cash account, and the difference as profit or loss on
sale. The asset is then closed.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.accounting import ledger, posting, tiers
from app.accounting.chart import Seed
from app.accounting.ledger import Line
from app.api.errors import AppError
from app.api.schemas import StrictIn
from app.audit import record
from app.auth.deps import DbDep
from app.db.models import (
    Account,
    DepreciationLine,
    DepreciationRun,
    FixedAsset,
    JournalEntry,
)
from app.tenancy.context import TenantContext, require_role

router = APIRouter(prefix="/api/v1/accounting/assets", tags=["accounting"])
BookDep = Annotated[TenantContext, Depends(require_role("owner", "admin"))]

ZERO = Decimal("0.00")
CENT = Decimal("0.01")
FA_GROUP = "Fixed assets"

SALE_ACCOUNTS = (
    Seed("4310", "Profit on sale of fixed assets", "income", "Other income", "general",
         "asset_sale_gain"),
    Seed("6110", "Loss on sale of fixed assets", "expense", "Other expenses", "general",
         "asset_sale_loss"),
)  # fmt: skip


def money(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def fy_bounds(d: date) -> tuple[date, date]:
    y = d.year if d.month >= 4 else d.year - 1
    return date(y, 4, 1), date(y + 1, 3, 31)


def accumulated(a: FixedAsset) -> Decimal:
    return a.opening_depreciation + a.depreciated


def book_value(a: FixedAsset) -> Decimal:
    return a.cost - accumulated(a)


def _history(db: Session, asset_id: uuid.UUID) -> list[tuple[date, Decimal]]:
    """(date_to, amount) of the asset's depreciation in runs that were not undone."""
    rows = db.execute(
        select(DepreciationLine.date_to, DepreciationLine.amount)
        .join(DepreciationRun, DepreciationRun.id == DepreciationLine.run_id)
        .where(
            DepreciationLine.asset_id == asset_id,
            DepreciationRun.reversal_journal_id.is_(None),
        )
    )
    return [(r[0], r[1]) for r in rows]


def charge(
    a: FixedAsset, through: date, history: list[tuple[date, Decimal]]
) -> tuple[date, Decimal] | None:
    """Depreciation from the day after the last charge (or the put-to-use date) to `through`.
    Returns (from, amount), or None when there is nothing to charge."""
    start = a.depreciated_through + timedelta(days=1) if a.depreciated_through else a.put_to_use
    if a.status != "active" or through < start:
        return None
    room = a.cost - a.salvage - accumulated(a)
    if room <= 0:
        return None
    rate = a.rate / 100
    total = ZERO
    seg = start
    while seg <= through and total < room:
        fy_start, fy_end = fy_bounds(seg)
        end = min(through, fy_end)
        days = Decimal((end - seg).days + 1)
        if a.method == "slm":
            amt = (a.cost - a.salvage) * rate * days / 365
        else:
            before = a.opening_depreciation + sum(
                (amt for to, amt in history if to < fy_start), ZERO
            )
            if seg > start:
                before += total  # this run's charge in the years before this one
            amt = (a.cost - before) * rate * days / 365
        total += money(amt)
        seg = end + timedelta(days=1)
    total = min(total, room)
    return (start, total) if total > 0 else None


# ---------------------------------------------------------------------------------------------


class AssetIn(StrictIn):
    code: str = Field(pattern=r"^[A-Za-z0-9/_-]{1,30}$")
    name: str = Field(min_length=1, max_length=200)
    account_id: uuid.UUID
    put_to_use: date
    cost: Decimal = Field(gt=0, max_digits=16, decimal_places=2)
    salvage: Decimal = Field(default=ZERO, ge=0, max_digits=16, decimal_places=2)
    method: Literal["slm", "wdv"]
    rate: Decimal = Field(gt=0, le=100, max_digits=6, decimal_places=2)
    opening_depreciation: Decimal = Field(default=ZERO, ge=0, max_digits=16, decimal_places=2)
    notes: str | None = Field(default=None, max_length=1000)


class AssetOut(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    account_id: uuid.UUID
    account_name: str
    put_to_use: date
    cost: Decimal
    salvage: Decimal
    method: str
    rate: Decimal
    opening_depreciation: Decimal
    depreciated: Decimal
    accumulated: Decimal
    book_value: Decimal
    depreciated_through: date | None
    status: str
    disposed_on: date | None
    disposal_amount: Decimal | None
    disposal_journal_id: uuid.UUID | None
    notes: str | None


def _out(a: FixedAsset, acct: Account) -> AssetOut:
    return AssetOut(
        id=a.id,
        code=a.code,
        name=a.name,
        account_id=a.account_id,
        account_name=f"{acct.code} {acct.name}",
        put_to_use=a.put_to_use,
        cost=a.cost,
        salvage=a.salvage,
        method=a.method,
        rate=a.rate,
        opening_depreciation=a.opening_depreciation,
        depreciated=a.depreciated,
        accumulated=accumulated(a),
        book_value=book_value(a),
        depreciated_through=a.depreciated_through,
        status=a.status,
        disposed_on=a.disposed_on,
        disposal_amount=a.disposal_amount,
        disposal_journal_id=a.disposal_journal_id,
        notes=a.notes,
    )


def _asset(db: Session, org: uuid.UUID, asset_id: uuid.UUID, *, lock: bool = False) -> FixedAsset:
    q = select(FixedAsset).where(FixedAsset.id == asset_id, FixedAsset.organization_id == org)
    if lock:
        q = q.with_for_update()
    a = db.scalars(q).first()
    if a is None:
        raise AppError(404, "asset_not_found", "Asset not found")
    return a


def _fa_account(db: Session, org: uuid.UUID, account_id: uuid.UUID) -> Account:
    a = posting.check_account(db, org, account_id, types=("asset",), label="fixed-asset account")
    if a.group_name != FA_GROUP or a.system_key == "accumulated_depreciation":
        raise AppError(
            422, "wrong_account", f"Account {a.code} {a.name} is not a fixed-asset account"
        )
    return a


def _audit(db: Session, t: TenantContext, action: str, rid: uuid.UUID, **m: object) -> None:
    record(
        db,
        action=action,
        resource_type="fixed_asset",
        resource_id=rid,
        organization_id=t.organization_id,
        actor_user_id=t.user_id,
        metadata=m,
    )


@router.get("")
def list_assets(tenant: BookDep, db: DbDep) -> list[AssetOut]:
    org = tenant.organization_id
    tiers.require(db, org, "assets")
    rows = db.execute(
        select(FixedAsset, Account)
        .join(Account, Account.id == FixedAsset.account_id)
        .where(FixedAsset.organization_id == org)
        .order_by(FixedAsset.status, FixedAsset.code)
    )
    return [_out(a, acct) for a, acct in rows]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_asset(body: AssetIn, tenant: BookDep, db: DbDep) -> AssetOut:
    org = tenant.organization_id
    tiers.require(db, org, "assets")
    s = ledger.settings_of(db, org)
    acct = _fa_account(db, org, body.account_id)
    if body.salvage >= body.cost:
        raise AppError(422, "salvage_too_high", "Salvage value must be less than the cost")
    if body.opening_depreciation > body.cost - body.salvage:
        raise AppError(
            422, "opening_too_high", "Depreciation so far is more than can be depreciated"
        )
    if body.opening_depreciation and body.put_to_use >= s.books_start:
        raise AppError(
            422,
            "opening_after_start",
            "Depreciation before these books is only for assets in use before the books start",
        )
    if db.scalar(
        select(FixedAsset.id).where(FixedAsset.organization_id == org, FixedAsset.code == body.code)
    ):
        raise AppError(409, "asset_code_taken", "Another asset has this code")
    a = FixedAsset(
        organization_id=org,
        code=body.code,
        name=body.name,
        account_id=acct.id,
        put_to_use=body.put_to_use,
        cost=body.cost,
        salvage=body.salvage,
        method=body.method,
        rate=body.rate,
        opening_depreciation=body.opening_depreciation,
        depreciated=ZERO,
        # Assets in use before the books start are depreciated from the books' first day.
        depreciated_through=s.books_start - timedelta(days=1)
        if body.put_to_use < s.books_start
        else None,
        notes=body.notes,
        created_by=tenant.user_id,
    )
    db.add(a)
    db.flush()
    _audit(db, tenant, "accounting.asset_added", a.id, code=a.code, cost=str(a.cost))
    db.commit()
    return _out(a, acct)


@router.delete("/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_asset(asset_id: uuid.UUID, tenant: BookDep, db: DbDep) -> Response:
    """Only an asset added by mistake: never depreciated and not disposed."""
    org = tenant.organization_id
    tiers.require(db, org, "assets")
    a = _asset(db, org, asset_id, lock=True)
    has_lines = db.scalar(select(DepreciationLine.run_id).where(DepreciationLine.asset_id == a.id))
    if a.status != "active" or has_lines:
        raise AppError(
            409, "asset_in_use", "This asset has depreciation or a disposal; dispose of it instead"
        )
    _audit(db, tenant, "accounting.asset_deleted", a.id, code=a.code)
    db.delete(a)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------------------------
# Depreciation runs


class RunIn(StrictIn):
    through: date


class RunLineOut(BaseModel):
    asset_id: uuid.UUID
    code: str
    name: str
    date_from: date
    date_to: date
    amount: Decimal


class RunOut(BaseModel):
    id: uuid.UUID
    through: date
    amount: Decimal
    journal_entry_id: uuid.UUID
    reversal_journal_id: uuid.UUID | None
    lines: list[RunLineOut]


def _run_out(db: Session, r: DepreciationRun) -> RunOut:
    rows = db.execute(
        select(DepreciationLine, FixedAsset.code, FixedAsset.name)
        .join(FixedAsset, FixedAsset.id == DepreciationLine.asset_id)
        .where(DepreciationLine.run_id == r.id)
        .order_by(FixedAsset.code)
    )
    return RunOut(
        id=r.id,
        through=r.through,
        amount=r.amount,
        journal_entry_id=r.journal_entry_id,
        reversal_journal_id=r.reversal_journal_id,
        lines=[
            RunLineOut(
                asset_id=ln.asset_id,
                code=code,
                name=name,
                date_from=ln.date_from,
                date_to=ln.date_to,
                amount=ln.amount,
            )
            for ln, code, name in rows
        ],
    )


@router.post("/depreciation", status_code=status.HTTP_201_CREATED)
def run_depreciation(body: RunIn, tenant: BookDep, db: DbDep) -> RunOut:
    org = tenant.organization_id
    tiers.require(db, org, "assets")
    ledger.settings_of(db, org)
    assets = list(
        db.scalars(
            select(FixedAsset)
            .where(FixedAsset.organization_id == org, FixedAsset.status == "active")
            .order_by(FixedAsset.code)
            .with_for_update()
        )
    )
    plan: list[tuple[FixedAsset, date, Decimal]] = []
    for a in assets:
        c = charge(a, body.through, _history(db, a.id))
        if c is not None:
            plan.append((a, c[0], c[1]))
    if not plan:
        raise AppError(409, "nothing_to_depreciate", "Every asset is depreciated up to that date")
    total = sum((amt for _, _, amt in plan), ZERO)
    entry = ledger.post(
        db,
        org,
        entry_date=body.through,
        lines=[
            Line(ledger.system_account(db, org, "depreciation").id, debit=total),
            Line(ledger.system_account(db, org, "accumulated_depreciation").id, credit=total),
        ],
        source_type="depreciation",
        narration=f"Depreciation up to {body.through.isoformat()} on {len(plan)} assets",
        created_by=tenant.user_id,
    )
    run = DepreciationRun(
        id=uuid.uuid4(),
        organization_id=org,
        through=body.through,
        amount=total,
        journal_entry_id=entry.id,
        created_by=tenant.user_id,
    )
    db.add(run)
    db.flush()
    for a, start, amt in plan:
        db.add(
            DepreciationLine(
                run_id=run.id,
                organization_id=org,
                asset_id=a.id,
                date_from=start,
                date_to=body.through,
                prev_through=a.depreciated_through,
                amount=amt,
            )
        )
        a.depreciated += amt
        a.depreciated_through = body.through
    db.flush()
    record(
        db,
        action="accounting.depreciation_posted",
        resource_type="depreciation_run",
        resource_id=run.id,
        organization_id=org,
        actor_user_id=tenant.user_id,
        metadata={"through": body.through.isoformat(), "amount": str(total)},
    )
    db.commit()
    return _run_out(db, run)


@router.get("/depreciation")
def list_runs(tenant: BookDep, db: DbDep) -> list[RunOut]:
    org = tenant.organization_id
    tiers.require(db, org, "assets")
    runs = db.scalars(
        select(DepreciationRun)
        .where(DepreciationRun.organization_id == org)
        .order_by(DepreciationRun.created_at.desc())
        .limit(100)
    )
    return [_run_out(db, r) for r in runs]


@router.post("/depreciation/{run_id}/undo")
def undo_run(run_id: uuid.UUID, tenant: BookDep, db: DbDep) -> RunOut:
    """Undo the latest run: reverse its entry (dated the run's date) and put the assets back."""
    org = tenant.organization_id
    tiers.require(db, org, "assets")
    run = db.scalars(
        select(DepreciationRun)
        .where(DepreciationRun.id == run_id, DepreciationRun.organization_id == org)
        .with_for_update()
    ).first()
    if run is None:
        raise AppError(404, "run_not_found", "Depreciation run not found")
    latest = db.scalars(
        select(DepreciationRun)
        .where(
            DepreciationRun.organization_id == org,
            DepreciationRun.reversal_journal_id.is_(None),
        )
        .order_by(DepreciationRun.created_at.desc())
        .limit(1)
    ).first()
    if run.reversal_journal_id is not None or latest is None or latest.id != run.id:
        raise AppError(409, "not_latest_run", "Only the latest depreciation run can be undone")
    lines = list(db.scalars(select(DepreciationLine).where(DepreciationLine.run_id == run.id)))
    assets = {
        a.id: a
        for a in db.scalars(
            select(FixedAsset)
            .where(FixedAsset.id.in_([ln.asset_id for ln in lines]))
            .with_for_update()
        )
    }
    if any(assets[ln.asset_id].status != "active" for ln in lines):
        raise AppError(409, "asset_disposed", "An asset in this run has been disposed of since")
    entry = db.get(JournalEntry, run.journal_entry_id)
    if entry is None:  # pragma: no cover - foreign key
        raise AppError(404, "entry_not_found", "Journal entry not found")
    rev = ledger.reverse(
        db, org, entry, on=run.through, created_by=tenant.user_id,
        narration=f"Undo depreciation up to {run.through.isoformat()}",
    )  # fmt: skip
    for ln in lines:
        a = assets[ln.asset_id]
        a.depreciated -= ln.amount
        a.depreciated_through = ln.prev_through
    run.reversal_journal_id = rev.id
    db.flush()
    record(
        db,
        action="accounting.depreciation_undone",
        resource_type="depreciation_run",
        resource_id=run.id,
        organization_id=org,
        actor_user_id=tenant.user_id,
        metadata={"through": run.through.isoformat(), "amount": str(run.amount)},
    )
    db.commit()
    return _run_out(db, run)


# ---------------------------------------------------------------------------------------------
# Disposal


class DisposeIn(StrictIn):
    disposed_on: date
    amount: Decimal = Field(ge=0, max_digits=16, decimal_places=2)
    account_id: uuid.UUID | None = None
    reason: str | None = Field(default=None, max_length=300)


@router.post("/{asset_id}/dispose")
def dispose(asset_id: uuid.UUID, body: DisposeIn, tenant: BookDep, db: DbDep) -> AssetOut:
    org = tenant.organization_id
    tiers.require(db, org, "assets")
    a = _asset(db, org, asset_id, lock=True)
    if a.status != "active":
        raise AppError(409, "asset_disposed", "This asset is already disposed of")
    if body.disposed_on < a.put_to_use:
        raise AppError(422, "disposed_before_use", "The asset was not in use on that date")
    if a.depreciated_through and body.disposed_on < a.depreciated_through:
        raise AppError(
            409,
            "depreciated_past_date",
            "The asset is depreciated past that date; undo the later depreciation first",
        )
    if body.amount > 0 and body.account_id is None:
        raise AppError(422, "account_required", "Choose the bank or cash account it was paid into")
    sale = ledger.ensure_system_accounts(db, org, SALE_ACCOUNTS)
    c = charge(a, body.disposed_on, _history(db, a.id))
    pending = c[1] if c else ZERO
    existing = accumulated(a)
    lines: list[Line] = []
    if body.amount > 0 and body.account_id is not None:
        bank = posting.check_account(
            db, org, body.account_id, types=("asset",), kinds=("bank", "cash"),
            label="bank or cash account",
        )  # fmt: skip
        lines.append(Line(bank.id, debit=body.amount, description="Sale proceeds"))
    if pending:
        lines.append(
            Line(ledger.system_account(db, org, "depreciation").id, debit=pending,
                 description="Depreciation to the sale date")
        )  # fmt: skip
    if existing:
        lines.append(
            Line(ledger.system_account(db, org, "accumulated_depreciation").id, debit=existing)
        )
    result = body.amount - (a.cost - existing - pending)  # positive: profit
    if result < 0:
        lines.append(Line(sale["asset_sale_loss"].id, debit=-result))
    elif result > 0:
        lines.append(Line(sale["asset_sale_gain"].id, credit=result))
    lines.append(Line(a.account_id, credit=a.cost, description=a.name[:200]))
    entry = ledger.post(
        db,
        org,
        entry_date=body.disposed_on,
        lines=lines,
        source_type="asset_disposal",
        source_id=a.id,
        narration=(f"Disposal of {a.code} {a.name}" + (f": {body.reason}" if body.reason else ""))[
            :500
        ],
        created_by=tenant.user_id,
    )
    a.depreciated += pending
    a.depreciated_through = body.disposed_on
    a.status = "disposed"
    a.disposed_on = body.disposed_on
    a.disposal_amount = body.amount
    a.disposal_journal_id = entry.id
    db.flush()
    _audit(
        db, tenant, "accounting.asset_disposed", a.id,
        code=a.code, amount=str(body.amount), result=str(result),
    )  # fmt: skip
    db.commit()
    return _out(a, _fa_account_row(db, a))


def _fa_account_row(db: Session, a: FixedAsset) -> Account:
    acct = db.get(Account, a.account_id)
    if acct is None:  # pragma: no cover - foreign key
        raise AppError(404, "account_not_found", "Account not found")
    return acct
