"""Accounting API, ledger core (Phase 9.1).

Every endpoint takes the company from the signed-in membership. Owners and admins can read and
write the books. What a company can do also depends on its plan's accounting tier (tiers.py):
Basic sets up the books, keeps bank and cash accounts and reads the ledger; Advanced adds its
own accounts, manual journals, reversals, the period lock and the ledger reports.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.accounting import ledger, tiers
from app.api.errors import AppError
from app.api.schemas import StrictIn
from app.audit import record
from app.auth.deps import DbDep
from app.db.models import Account, AccountingSettings, JournalEntry, JournalLine, Organization
from app.tenancy.context import TenantContext, TenantDep, require_role

router = APIRouter(prefix="/api/v1/accounting", tags=["accounting"])

BOOKKEEPERS = ("owner", "admin")
BookDep = Annotated[TenantContext, Depends(require_role(*BOOKKEEPERS))]

Gstin = Annotated[str, Field(pattern=r"^[0-9]{2}[A-Z0-9]{10}[0-9A-Z]Z[0-9A-Z]$")]
Pan = Annotated[str, Field(pattern=r"^[A-Z]{5}[0-9]{4}[A-Z]$")]
StateCode = Annotated[str, Field(pattern=r"^[0-9]{2}$")]
Money = Annotated[Decimal, Field(ge=0, max_digits=16, decimal_places=2)]
AccountType = Literal["asset", "liability", "equity", "income", "expense"]
AccountKind = Literal["general", "bank", "cash", "receivable", "payable", "tax", "stock"]


def _audit(
    db: Session, tenant: TenantContext, action: str, rtype: str, rid: uuid.UUID | None, **m: object
) -> None:
    record(
        db,
        action=action,
        resource_type=rtype,
        resource_id=rid,
        organization_id=tenant.organization_id,
        actor_user_id=tenant.user_id,
        metadata=dict(m),
    )


# ---------------------------------------------------------------- status and setup
class StatusOut(BaseModel):
    tier: str
    set_up: bool
    features: dict[str, bool]


@router.get("/status")
def accounting_status(tenant: TenantDep, db: DbDep) -> StatusOut:
    """Which accounting the company's plan includes. Any member may ask, so screens can hide
    what the plan does not include."""
    tier = tiers.tier_of(db, tenant.organization_id)
    return StatusOut(
        tier=tier,
        set_up=db.get(AccountingSettings, tenant.organization_id) is not None,
        features={f: tiers.allowed(tier, f) for f in tiers.FEATURES},
    )


class SettingsIn(StrictIn):
    legal_name: str = Field(min_length=1, max_length=160)
    gst_registration: Literal["regular", "composition", "unregistered"] = "regular"
    gstin: Gstin | None = None
    gst_state_code: StateCode | None = None
    pan: Pan | None = None
    books_start: date


class SettingsPatch(StrictIn):
    legal_name: str | None = Field(default=None, min_length=1, max_length=160)
    gst_registration: Literal["regular", "composition", "unregistered"] | None = None
    gstin: Gstin | None = None
    gst_state_code: StateCode | None = None
    pan: Pan | None = None
    lock_date: date | None = None


class SettingsOut(BaseModel):
    legal_name: str
    gst_registration: str
    gstin: str | None
    gst_state_code: str
    pan: str | None
    base_currency: str
    books_start: date
    lock_date: date | None
    created_at: datetime
    updated_at: datetime


def _settings_out(s: AccountingSettings) -> SettingsOut:
    return SettingsOut.model_validate(s, from_attributes=True)


def _check_gst(reg: str, gstin: str | None, state: str | None) -> str:
    if reg != "unregistered" and gstin is None:
        raise AppError(422, "gstin_required", "A GST-registered business needs its GSTIN")
    if gstin is not None:
        if state is not None and state != gstin[:2]:
            raise AppError(
                422, "state_mismatch", "The state code must match the first two digits of GSTIN"
            )
        return gstin[:2]
    if state is None:
        raise AppError(422, "state_required", "Choose the state the business is registered in")
    return state


@router.post("/setup", status_code=status.HTTP_201_CREATED)
def set_up_books(body: SettingsIn, tenant: BookDep, db: DbDep) -> SettingsOut:
    tiers.require(db, tenant.organization_id, "setup")
    db.execute(
        select(Organization.id).where(Organization.id == tenant.organization_id).with_for_update()
    )
    if db.get(AccountingSettings, tenant.organization_id) is not None:
        raise AppError(409, "books_already_set_up", "Your books are already set up")
    state = _check_gst(body.gst_registration, body.gstin, body.gst_state_code)
    s = AccountingSettings(
        organization_id=tenant.organization_id,
        legal_name=body.legal_name,
        gst_registration=body.gst_registration,
        gstin=body.gstin,
        gst_state_code=state,
        pan=body.pan,
        books_start=body.books_start,
    )
    db.add(s)
    db.flush()
    seeded = ledger.seed_chart(db, tenant.organization_id)
    _audit(db, tenant, "accounting.set_up", "accounting_settings", None, accounts=seeded)
    db.commit()
    db.refresh(s)
    return _settings_out(s)


@router.get("/settings")
def get_settings(tenant: BookDep, db: DbDep) -> SettingsOut:
    tiers.require(db, tenant.organization_id, "accounts.read")
    return _settings_out(ledger.settings_of(db, tenant.organization_id))


@router.patch("/settings")
def update_settings(body: SettingsPatch, tenant: BookDep, db: DbDep) -> SettingsOut:
    tiers.require(db, tenant.organization_id, "setup")
    changed = body.model_fields_set
    if "lock_date" in changed:
        tiers.require(db, tenant.organization_id, "period.lock")
    s = db.scalars(
        select(AccountingSettings)
        .where(AccountingSettings.organization_id == tenant.organization_id)
        .with_for_update()
    ).first()
    if s is None:
        raise AppError(409, "books_not_set_up", "Set up your books first")
    if "legal_name" in changed and body.legal_name is None:
        raise AppError(422, "invalid_value", "legal_name cannot be empty")
    reg = body.gst_registration if "gst_registration" in changed else s.gst_registration
    if reg is None:
        raise AppError(422, "invalid_value", "gst_registration cannot be empty")
    gstin = body.gstin if "gstin" in changed else s.gstin
    state = body.gst_state_code if "gst_state_code" in changed else s.gst_state_code
    if "gstin" in changed and "gst_state_code" not in changed and gstin is not None:
        state = gstin[:2]
    state = _check_gst(reg, gstin, state)
    if "lock_date" in changed and body.lock_date is not None:
        if body.lock_date < s.books_start:
            raise AppError(422, "lock_before_books", "The lock date is before the books start")
    s.gst_registration = reg
    s.gstin = gstin
    s.gst_state_code = state
    for f in ("legal_name", "pan", "lock_date"):
        if f in changed:
            setattr(s, f, getattr(body, f))
    db.flush()
    if "lock_date" in changed:
        _audit(
            db,
            tenant,
            "accounting.period_locked",
            "accounting_settings",
            None,
            lock_date=s.lock_date.isoformat() if s.lock_date else None,
        )
    _audit(
        db,
        tenant,
        "accounting.settings_updated",
        "accounting_settings",
        None,
        fields=sorted(changed),
    )
    db.commit()
    db.refresh(s)
    return _settings_out(s)


# ---------------------------------------------------------------- accounts
class AccountIn(StrictIn):
    code: str = Field(pattern=r"^[0-9A-Z][0-9A-Z.-]{0,19}$")
    name: str = Field(min_length=1, max_length=120)
    type: AccountType
    group_name: str = Field(min_length=1, max_length=80)
    kind: AccountKind = "general"
    parent_id: uuid.UUID | None = None


class AccountPatch(StrictIn):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    group_name: str | None = Field(default=None, min_length=1, max_length=80)
    is_active: bool | None = None


class AccountOut(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    type: str
    group_name: str
    kind: str
    system_key: str | None
    parent_id: uuid.UUID | None
    is_active: bool


def _account_out(a: Account) -> AccountOut:
    return AccountOut.model_validate(a, from_attributes=True)


def _account(
    db: Session, org_id: uuid.UUID, account_id: uuid.UUID, *, lock: bool = False
) -> Account:
    q = select(Account).where(Account.id == account_id, Account.organization_id == org_id)
    if lock:
        q = q.with_for_update()
    a = db.scalars(q).first()
    if a is None:
        raise AppError(404, "account_not_found", "Account not found")
    return a


@router.get("/accounts")
def list_accounts(
    tenant: BookDep,
    db: DbDep,
    type: Annotated[AccountType | None, Query()] = None,
    include_inactive: bool = False,
) -> list[AccountOut]:
    tiers.require(db, tenant.organization_id, "accounts.read")
    ledger.settings_of(db, tenant.organization_id)
    q = select(Account).where(Account.organization_id == tenant.organization_id)
    if type is not None:
        q = q.where(Account.type == type)
    if not include_inactive:
        q = q.where(Account.is_active)
    return [_account_out(a) for a in db.scalars(q.order_by(Account.code))]


@router.post("/accounts", status_code=status.HTTP_201_CREATED)
def create_account(body: AccountIn, tenant: BookDep, db: DbDep) -> AccountOut:
    org = tenant.organization_id
    if body.kind in ("bank", "cash"):
        tiers.require(db, org, "accounts.bank_cash")
        if body.type != "asset":
            raise AppError(422, "invalid_type", "Bank and cash accounts are assets")
    else:
        tiers.require(db, org, "accounts.manage")
    ledger.settings_of(db, org)
    if body.parent_id is not None:
        parent = _account(db, org, body.parent_id)
        if parent.type != body.type:
            raise AppError(422, "parent_type", "A sub-account has the same type as its parent")
    a = Account(organization_id=org, **body.model_dump())
    db.add(a)
    try:
        db.flush()
    except IntegrityError as e:
        db.rollback()
        raise AppError(409, "account_code_taken", "An account with this code already exists") from e
    _audit(db, tenant, "accounting.account_created", "account", a.id, code=a.code, kind=a.kind)
    db.commit()
    db.refresh(a)
    return _account_out(a)


@router.patch("/accounts/{account_id}")
def update_account(
    account_id: uuid.UUID, body: AccountPatch, tenant: BookDep, db: DbDep
) -> AccountOut:
    org = tenant.organization_id
    a = _account(db, org, account_id, lock=True)
    tiers.require(
        db, org, "accounts.bank_cash" if a.kind in ("bank", "cash") else "accounts.manage"
    )
    changed = body.model_fields_set
    for f in changed:
        v = getattr(body, f)
        if v is None:
            raise AppError(422, "invalid_value", f"{f} cannot be empty")
        if f == "is_active" and not v and a.system_key is not None:
            raise AppError(409, "system_account", "The app uses this account; it stays active")
        setattr(a, f, v)
    db.flush()
    _audit(db, tenant, "accounting.account_updated", "account", a.id, fields=sorted(changed))
    db.commit()
    db.refresh(a)
    return _account_out(a)


# ---------------------------------------------------------------- journals
class LineIn(StrictIn):
    account_id: uuid.UUID
    debit: Money = Decimal(0)
    credit: Money = Decimal(0)
    description: str | None = Field(default=None, max_length=300)
    project_id: uuid.UUID | None = None


class JournalIn(StrictIn):
    entry_date: date
    narration: str | None = Field(default=None, max_length=500)
    lines: list[LineIn] = Field(min_length=2, max_length=ledger.MAX_LINES)


class ReverseIn(StrictIn):
    entry_date: date
    narration: str | None = Field(default=None, max_length=500)


class LineOut(BaseModel):
    line_no: int
    account_id: uuid.UUID
    account_code: str
    account_name: str
    debit: Decimal
    credit: Decimal
    description: str | None
    project_id: uuid.UUID | None


class JournalOut(BaseModel):
    id: uuid.UUID
    number: str
    entry_date: date
    narration: str | None
    source_type: str
    source_id: uuid.UUID | None
    reverses_id: uuid.UUID | None
    reversed_by_id: uuid.UUID | None
    total: Decimal
    created_at: datetime
    lines: list[LineOut] | None = None


def _journal_out(db: Session, e: JournalEntry, *, with_lines: bool) -> JournalOut:
    rev = db.scalar(select(JournalEntry.id).where(JournalEntry.reverses_id == e.id))
    out = JournalOut(
        id=e.id,
        number=e.number,
        entry_date=e.entry_date,
        narration=e.narration,
        source_type=e.source_type,
        source_id=e.source_id,
        reverses_id=e.reverses_id,
        reversed_by_id=rev,
        total=e.total,
        created_at=e.created_at,
    )
    if with_lines:
        lines = ledger.lines_of(db, e.id)
        accts = {
            a.id: a
            for a in db.scalars(
                select(Account).where(Account.id.in_({ln.account_id for ln in lines}))
            )
        }
        out.lines = [
            LineOut(
                line_no=ln.line_no,
                account_id=ln.account_id,
                account_code=accts[ln.account_id].code,
                account_name=accts[ln.account_id].name,
                debit=ln.debit,
                credit=ln.credit,
                description=ln.description,
                project_id=ln.project_id,
            )
            for ln in lines
        ]
    return out


def _entry(db: Session, org_id: uuid.UUID, entry_id: uuid.UUID) -> JournalEntry:
    e = db.scalars(
        select(JournalEntry).where(
            JournalEntry.id == entry_id, JournalEntry.organization_id == org_id
        )
    ).first()
    if e is None:
        raise AppError(404, "journal_not_found", "Journal entry not found")
    return e


@router.get("/journals")
def list_journals(
    tenant: BookDep,
    db: DbDep,
    date_from: date | None = None,
    date_to: date | None = None,
    source_type: Annotated[str | None, Query(pattern=r"^[a-z][a-z_]{1,29}$")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> list[JournalOut]:
    tiers.require(db, tenant.organization_id, "journals.read")
    q = select(JournalEntry).where(JournalEntry.organization_id == tenant.organization_id)
    if date_from is not None:
        q = q.where(JournalEntry.entry_date >= date_from)
    if date_to is not None:
        q = q.where(JournalEntry.entry_date <= date_to)
    if source_type is not None:
        q = q.where(JournalEntry.source_type == source_type)
    q = q.order_by(JournalEntry.entry_date.desc(), JournalEntry.number.desc())
    return [
        _journal_out(db, e, with_lines=False) for e in db.scalars(q.limit(limit).offset(offset))
    ]


@router.get("/journals/{entry_id}")
def get_journal(entry_id: uuid.UUID, tenant: BookDep, db: DbDep) -> JournalOut:
    tiers.require(db, tenant.organization_id, "journals.read")
    return _journal_out(db, _entry(db, tenant.organization_id, entry_id), with_lines=True)


@router.post("/journals", status_code=status.HTTP_201_CREATED)
def post_journal(body: JournalIn, tenant: BookDep, db: DbDep) -> JournalOut:
    org = tenant.organization_id
    tiers.require(db, org, "journals.manual")
    e = ledger.post(
        db,
        org,
        entry_date=body.entry_date,
        lines=[
            ledger.Line(ln.account_id, ln.debit, ln.credit, ln.description, ln.project_id)
            for ln in body.lines
        ],
        source_type="manual",
        narration=body.narration,
        created_by=tenant.user_id,
    )
    _audit(db, tenant, "accounting.journal_posted", "journal_entry", e.id, number=e.number)
    db.commit()
    db.refresh(e)
    return _journal_out(db, e, with_lines=True)


@router.post("/journals/{entry_id}/reverse", status_code=status.HTTP_201_CREATED)
def reverse_journal(entry_id: uuid.UUID, body: ReverseIn, tenant: BookDep, db: DbDep) -> JournalOut:
    org = tenant.organization_id
    tiers.require(db, org, "journals.reverse")
    original = _entry(db, org, entry_id)
    if original.source_type not in ("manual", "reversal"):
        raise AppError(
            409,
            "reverse_at_source",
            "This entry was posted by a document. Cancel the document to reverse it.",
        )
    e = ledger.reverse(
        db, org, original, on=body.entry_date, created_by=tenant.user_id, narration=body.narration
    )
    _audit(
        db,
        tenant,
        "accounting.journal_reversed",
        "journal_entry",
        e.id,
        number=e.number,
        reverses=original.number,
    )
    db.commit()
    db.refresh(e)
    return _journal_out(db, e, with_lines=True)


# ---------------------------------------------------------------- reports
class TrialRow(BaseModel):
    account_id: uuid.UUID
    code: str
    name: str
    type: str
    group_name: str
    debit: Decimal
    credit: Decimal


class TrialBalanceOut(BaseModel):
    as_of: date
    rows: list[TrialRow]
    total_debit: Decimal
    total_credit: Decimal


@router.get("/reports/trial-balance")
def trial_balance(tenant: BookDep, db: DbDep, as_of: date | None = None) -> TrialBalanceOut:
    org = tenant.organization_id
    tiers.require(db, org, "reports.trial_balance")
    ledger.settings_of(db, org)
    on = as_of or date.today()
    rows = []
    for b in ledger.balances(db, org, as_of=on):
        net = b.debit - b.credit
        if net == 0:
            continue
        rows.append(
            TrialRow(
                account_id=b.account.id,
                code=b.account.code,
                name=b.account.name,
                type=b.account.type,
                group_name=b.account.group_name,
                debit=net if net > 0 else Decimal("0.00"),
                credit=-net if net < 0 else Decimal("0.00"),
            )
        )
    return TrialBalanceOut(
        as_of=on,
        rows=rows,
        total_debit=sum((r.debit for r in rows), Decimal("0.00")),
        total_credit=sum((r.credit for r in rows), Decimal("0.00")),
    )


class LedgerRow(BaseModel):
    entry_id: uuid.UUID
    number: str
    entry_date: date
    narration: str | None
    description: str | None
    debit: Decimal
    credit: Decimal
    balance: Decimal


class AccountLedgerOut(BaseModel):
    account: AccountOut
    date_from: date
    date_to: date
    opening: Decimal
    rows: list[LedgerRow]
    closing: Decimal


@router.get("/accounts/{account_id}/ledger")
def account_ledger(
    account_id: uuid.UUID,
    tenant: BookDep,
    db: DbDep,
    date_from: date | None = None,
    date_to: date | None = None,
) -> AccountLedgerOut:
    """Every posting to one account with a running balance on its normal side."""
    org = tenant.organization_id
    tiers.require(db, org, "reports.ledger")
    s = ledger.settings_of(db, org)
    a = _account(db, org, account_id)
    start = date_from or s.books_start
    end = date_to or date.today()
    if end < start:
        raise AppError(422, "invalid_range", "date_to is before date_from")
    sign = Decimal(1) if a.type in ("asset", "expense") else Decimal(-1)
    opening = Decimal("0.00")
    if start > s.books_start:
        for b in ledger.balances(db, org, as_of=start - timedelta(days=1)):
            if b.account.id == a.id:
                opening = b.balance
    running = opening
    rows = []
    for ln, e in db.execute(
        select(JournalLine, JournalEntry)
        .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
        .where(
            JournalLine.account_id == a.id,
            JournalEntry.organization_id == org,
            JournalEntry.entry_date >= start,
            JournalEntry.entry_date <= end,
        )
        .order_by(JournalEntry.entry_date, JournalEntry.created_at, JournalLine.line_no)
        .limit(5000)
    ):
        running += sign * (ln.debit - ln.credit)
        rows.append(
            LedgerRow(
                entry_id=e.id,
                number=e.number,
                entry_date=e.entry_date,
                narration=e.narration,
                description=ln.description,
                debit=ln.debit,
                credit=ln.credit,
                balance=running,
            )
        )
    return AccountLedgerOut(
        account=_account_out(a),
        date_from=start,
        date_to=end,
        opening=opening,
        rows=rows,
        closing=running,
    )
