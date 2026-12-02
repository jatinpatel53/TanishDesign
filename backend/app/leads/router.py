"""Leads: enquiries for solar systems, worked through a sales pipeline until won or lost.

Leads are private to one organization. Every member can read them; owner, admin, sales and
engineer (the CRM writers) can add and work them; owner and admin can delete one that was not
converted (to honour a request to erase personal data) and set up the public enquiry form.
A won lead converts into a customer, a site and, optionally, a draft project.
Audit events name what changed, never the person's details."""

import csv
import io
import secrets
import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Response, status
from pydantic import ValidationError
from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from app.api.errors import AppError
from app.audit import record
from app.auth.deps import DbDep
from app.auth.sessions import now
from app.catalogue.visibility import like_pattern
from app.crm.customers import get_customer_row
from app.crm.project_schemas import AssumptionsIn
from app.crm.projects import code as project_code
from app.crm.projects import start_project
from app.db.models import (
    Customer,
    CustomerContact,
    Lead,
    LeadActivity,
    LeadCapture,
    Project,
    Site,
    User,
)
from app.exports.csvfile import Cell, csv_response
from app.leads import service
from app.leads.schemas import (
    CLOSED_STAGES,
    CONTACT_KINDS,
    OPEN_STAGES,
    STAGES,
    ActivityIn,
    ActivityOut,
    BoardColumn,
    BoardOut,
    CaptureIn,
    CaptureOut,
    ConvertIn,
    ImportIn,
    ImportOut,
    ImportRowError,
    LeadIn,
    LeadOut,
    LeadPageOut,
    LeadPatch,
    LeadSummary,
    LeadSummaryOut,
    LinkRef,
    PersonRef,
    SourceCount,
    StageCount,
    StageIn,
)
from app.tenancy.context import MEMBER_MANAGERS, TenantContext, TenantDep, require_role

router = APIRouter(prefix="/api/v1/leads", tags=["leads"])

WRITERS = ("owner", "admin", "sales", "engineer")
WriterDep = Annotated[TenantContext, Depends(require_role(*WRITERS))]
ManagerDep = Annotated[TenantContext, Depends(require_role(*MEMBER_MANAGERS))]
PAGE_MAX = 100
BOARD_PER_STAGE = 50
EXPORT_MAX_ROWS = 20000
IMPORT_MAX_ROWS = 2000
ZERO = Decimal(0)

_FIELDS = (
    "name",
    "company",
    "phone",
    "email",
    "address",
    "city",
    "region",
    "postal_code",
    "customer_type",
    "source",
    "source_detail",
    "system_type",
    "capacity_kwp",
    "monthly_bill",
    "monthly_consumption_kwh",
    "roof_type",
    "estimated_value",
    "requirement",
    "priority",
)
_REQUIRED = ("name", "customer_type", "source", "priority")

StageFilter = Literal[
    "open", "closed", "all", "new", "contacted", "site_visit", "proposal", "negotiation",
    "won", "lost",
]  # fmt: skip
Due = Literal["overdue", "today", "none"]
Sort = Literal["follow_up", "newest", "updated"]


# ------------------------------------------------------------------ helpers
def _get(db: Session, tenant: TenantContext, lead_id: uuid.UUID, *, lock: bool = False) -> Lead:
    stmt = select(Lead).where(Lead.id == lead_id, Lead.organization_id == tenant.organization_id)
    lead = db.scalar(stmt.with_for_update() if lock else stmt)
    if lead is None:
        raise AppError(404, "not_found", "Lead not found")
    return lead


def _people(db: Session, ids: set[uuid.UUID | None]) -> dict[uuid.UUID, str]:
    wanted = {i for i in ids if i is not None}
    if not wanted:
        return {}
    return {u: n for u, n in db.execute(select(User.id, User.full_name).where(User.id.in_(wanted)))}


def _person(uid: uuid.UUID | None, names: dict[uuid.UUID, str]) -> PersonRef | None:
    return PersonRef(id=uid, name=names.get(uid, "Former member")) if uid else None


def _summary(lead: Lead, names: dict[uuid.UUID, str]) -> LeadSummary:
    return LeadSummary(
        id=lead.id,
        number=lead.number,
        code=service.code(lead.number),
        name=lead.name,
        company=lead.company,
        phone=lead.phone,
        email=lead.email,
        city=lead.city,
        customer_type=lead.customer_type,
        source=lead.source,
        stage=lead.stage,
        priority=lead.priority,
        capacity_kwp=lead.capacity_kwp,
        estimated_value=lead.estimated_value,
        assigned_to=_person(lead.assigned_to, names),
        next_follow_up_at=lead.next_follow_up_at,
        last_contacted_at=lead.last_contacted_at,
        created_at=lead.created_at,
        updated_at=lead.updated_at,
    )


def _summaries(db: Session, leads: list[Lead]) -> list[LeadSummary]:
    names = _people(db, {lead.assigned_to for lead in leads})
    return [_summary(lead, names) for lead in leads]


def _out(db: Session, lead: Lead) -> LeadOut:
    acts = list(
        db.scalars(
            select(LeadActivity)
            .where(LeadActivity.lead_id == lead.id)
            .order_by(LeadActivity.created_at.desc(), LeadActivity.id.desc())
            .limit(500)
        )
    )
    names = _people(db, {lead.assigned_to} | {a.created_by for a in acts})
    customer = site = project = None
    if lead.customer_id:
        cname = db.scalar(select(Customer.name).where(Customer.id == lead.customer_id))
        customer = LinkRef(id=lead.customer_id, label=cname or "Customer")
    if lead.site_id:
        sname = db.scalar(select(Site.name).where(Site.id == lead.site_id))
        site = LinkRef(id=lead.site_id, label=sname or "Site")
    if lead.project_id:
        prow = db.execute(
            select(Project.number, Project.name).where(Project.id == lead.project_id)
        ).first()
        label = f"{project_code(prow.number)} {prow.name}" if prow else "Project"
        project = LinkRef(id=lead.project_id, label=label)
    return LeadOut(
        **_summary(lead, names).model_dump(),
        address=lead.address,
        region=lead.region,
        postal_code=lead.postal_code,
        source_detail=lead.source_detail,
        system_type=lead.system_type,
        monthly_bill=lead.monthly_bill,
        monthly_consumption_kwh=lead.monthly_consumption_kwh,
        roof_type=lead.roof_type,
        requirement=lead.requirement,
        lost_reason=lead.lost_reason,
        closed_at=lead.closed_at,
        customer=customer,
        site=site,
        project=project,
        converted_at=lead.converted_at,
        activities=[
            ActivityOut(
                id=a.id,
                kind=a.kind,
                body=a.body,
                details=a.details,
                created_by=_person(a.created_by, names),
                created_at=a.created_at,
            )
            for a in acts
        ],
    )


def _check_assignee(db: Session, tenant: TenantContext, user_id: uuid.UUID | None) -> None:
    if user_id is not None and not service.is_member(db, tenant.organization_id, user_id):
        raise AppError(422, "invalid_assignee", "Assign the lead to a member of your team")


def _check_duplicate(
    db: Session,
    tenant: TenantContext,
    phone: str | None,
    email: str | None,
    exclude: uuid.UUID | None,
) -> None:
    dup = service.open_duplicate(db, tenant.organization_id, phone, email, exclude)
    if dup is not None:
        raise AppError(
            409,
            "duplicate_lead",
            f"{service.code(dup.number)} ({dup.name}) is an open lead with this phone or email",
            {"existing_lead_id": str(dup.id), "existing_lead_code": service.code(dup.number)},
        )


def _conditions(
    tenant: TenantContext,
    at: datetime,
    *,
    q: str | None = None,
    stage: str = "all",
    assigned: str | None = None,
    source: str | None = None,
    priority: str | None = None,
    due: Due | None = None,
) -> list[ColumnElement[bool]]:
    conds: list[ColumnElement[bool]] = [Lead.organization_id == tenant.organization_id]
    if stage == "open":
        conds.append(Lead.stage.in_(OPEN_STAGES))
    elif stage == "closed":
        conds.append(Lead.stage.in_(CLOSED_STAGES))
    elif stage != "all":
        conds.append(Lead.stage == stage)
    if assigned == "me":
        conds.append(Lead.assigned_to == tenant.user_id)
    elif assigned == "unassigned":
        conds.append(Lead.assigned_to.is_(None))
    elif assigned:
        try:
            conds.append(Lead.assigned_to == uuid.UUID(assigned))
        except ValueError as exc:
            raise AppError(
                422, "invalid_filter", "assigned must be me, unassigned or an id"
            ) from exc
    if source:
        conds.append(Lead.source == source)
    if priority:
        conds.append(Lead.priority == priority)
    if due is not None:
        conds.append(Lead.stage.in_(OPEN_STAGES))
        if due == "overdue":
            conds.append(Lead.next_follow_up_at < at)
        elif due == "today":
            conds.append(Lead.next_follow_up_at < service.end_of_today(at))
        else:
            conds.append(Lead.next_follow_up_at.is_(None))
    if q:
        pat = like_pattern(q)
        text_match: list[ColumnElement[bool]] = [
            Lead.name.ilike(pat, escape="\\"),
            Lead.company.ilike(pat, escape="\\"),
            Lead.email.ilike(pat, escape="\\"),
            Lead.city.ilike(pat, escape="\\"),
            Lead.phone.ilike(pat, escape="\\"),
        ]
        key = service.phone_key(q)
        if key and len(key) >= 6:
            text_match.append(service.phone_digits(Lead.phone).contains(key))
        plain = q.strip().upper().removeprefix("LD-").strip("- ")
        if plain.isdigit():
            text_match.append(cast(Lead.number, String) == str(int(plain)))
        conds.append(or_(*text_match))
    return conds


def _ordering(sort: Sort) -> list[ColumnElement[Any]]:
    if sort == "newest":
        return [Lead.number.desc()]
    if sort == "updated":
        return [Lead.updated_at.desc(), Lead.number.desc()]
    return [Lead.next_follow_up_at.asc().nulls_last(), Lead.number.desc()]


# ------------------------------------------------------------------ lists
@router.get("")
def list_leads(
    tenant: TenantDep,
    db: DbDep,
    q: Annotated[str | None, Query(max_length=100)] = None,
    stage: StageFilter = "open",
    assigned: Annotated[str | None, Query(max_length=40)] = None,
    source: Annotated[str | None, Query(max_length=40)] = None,
    priority: Annotated[str | None, Query(pattern="^(hot|warm|cold)$")] = None,
    due: Due | None = None,
    sort: Sort = "follow_up",
    limit: Annotated[int, Query(ge=1, le=PAGE_MAX)] = 50,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> LeadPageOut:
    conds = _conditions(
        tenant,
        now(),
        q=q,
        stage=stage,
        assigned=assigned,
        source=source,
        priority=priority,
        due=due,
    )
    total = int(db.scalar(select(func.count()).select_from(Lead).where(*conds)) or 0)
    leads = list(
        db.scalars(
            select(Lead).where(*conds).order_by(*_ordering(sort)).offset(offset).limit(limit)
        )
    )
    nxt = offset + limit if offset + limit < total else None
    return LeadPageOut(items=_summaries(db, leads), total=total, next_offset=nxt)


@router.get("/board")
def board(
    tenant: TenantDep,
    db: DbDep,
    q: Annotated[str | None, Query(max_length=100)] = None,
    assigned: Annotated[str | None, Query(max_length=40)] = None,
    priority: Annotated[str | None, Query(pattern="^(hot|warm|cold)$")] = None,
) -> BoardOut:
    """The open pipeline, one column per stage (at most 50 cards each, follow-ups first)."""
    at = now()
    columns: list[BoardColumn] = []
    for st in OPEN_STAGES:
        conds = _conditions(tenant, at, q=q, stage=st, assigned=assigned, priority=priority)
        count, value = db.execute(
            select(func.count(), func.coalesce(func.sum(Lead.estimated_value), 0)).where(*conds)
        ).one()
        leads = list(
            db.scalars(
                select(Lead).where(*conds).order_by(*_ordering("follow_up")).limit(BOARD_PER_STAGE)
            )
        )
        columns.append(
            BoardColumn(
                stage=st,
                count=int(count),
                value=Decimal(value or 0),
                items=_summaries(db, leads),
            )
        )
    return BoardOut(columns=columns)


@router.get("/summary")
def summary(tenant: TenantDep, db: DbDep) -> LeadSummaryOut:
    org = tenant.organization_id
    at = now()
    since = at - timedelta(days=90)
    is_open = Lead.stage.in_(OPEN_STAGES)
    row = db.execute(
        select(
            func.count().filter(is_open),
            func.coalesce(func.sum(Lead.estimated_value).filter(is_open), 0),
            func.coalesce(func.sum(Lead.capacity_kwp).filter(is_open), 0),
            func.count().filter(is_open, Lead.next_follow_up_at < at),
            func.count().filter(
                is_open,
                Lead.next_follow_up_at >= at,
                Lead.next_follow_up_at < service.end_of_today(at),
            ),
            func.count().filter(is_open, Lead.assigned_to.is_(None)),
            func.count().filter(Lead.created_at >= at - timedelta(days=7)),
            func.count().filter(Lead.stage == "won", Lead.closed_at >= since),
            func.count().filter(Lead.stage == "lost", Lead.closed_at >= since),
        ).where(Lead.organization_id == org)
    ).one()
    won, lost = int(row[7]), int(row[8])
    rate = (
        (Decimal(won * 100) / Decimal(won + lost)).quantize(Decimal("0.1")) if won + lost else None
    )
    by_stage = {
        st: (int(n), Decimal(v or 0))
        for st, n, v in db.execute(
            select(Lead.stage, func.count(), func.coalesce(func.sum(Lead.estimated_value), 0))
            .where(
                Lead.organization_id == org,
                or_(is_open, Lead.closed_at >= since),
            )
            .group_by(Lead.stage)
        )
    }
    sources = [
        SourceCount(source=src, leads=int(n), won=int(w))
        for src, n, w in db.execute(
            select(Lead.source, func.count(), func.count().filter(Lead.stage == "won"))
            .where(Lead.organization_id == org, Lead.created_at >= since)
            .group_by(Lead.source)
            .order_by(func.count().desc(), Lead.source)
        )
    ]
    return LeadSummaryOut(
        open=int(row[0]),
        open_value=Decimal(row[1] or 0),
        open_kwp=Decimal(row[2] or 0),
        overdue=int(row[3]),
        due_today=int(row[4]),
        unassigned=int(row[5]),
        new_this_week=int(row[6]),
        won_90d=won,
        lost_90d=lost,
        win_rate_pct=rate,
        stages=[
            StageCount(
                stage=st, count=by_stage.get(st, (0, ZERO))[0], value=by_stage.get(st, (0, ZERO))[1]
            )
            for st in STAGES
        ],
        sources=sources,
    )


@router.get("/export.csv")
def export_leads(
    tenant: TenantDep,
    db: DbDep,
    q: Annotated[str | None, Query(max_length=100)] = None,
    stage: StageFilter = "all",
    assigned: Annotated[str | None, Query(max_length=40)] = None,
    source: Annotated[str | None, Query(max_length=40)] = None,
    priority: Annotated[str | None, Query(pattern="^(hot|warm|cold)$")] = None,
) -> Response:
    """Leads as CSV. Audited, because it is personal data."""
    if tenant.role == "viewer":
        raise AppError(403, "forbidden", "Your role does not allow exporting leads")
    conds = _conditions(
        tenant, now(), q=q, stage=stage, assigned=assigned, source=source, priority=priority
    )
    leads = list(
        db.scalars(select(Lead).where(*conds).order_by(Lead.number).limit(EXPORT_MAX_ROWS + 1))
    )
    if len(leads) > EXPORT_MAX_ROWS:
        raise AppError(
            422, "export_too_large", f"More than {EXPORT_MAX_ROWS} leads match. Narrow it."
        )
    names = _people(db, {lead.assigned_to for lead in leads})
    header = [
        "lead",
        "name",
        "company",
        "phone",
        "email",
        "address",
        "city",
        "region",
        "postal_code",
        "customer_type",
        "source",
        "source_detail",
        "stage",
        "priority",
        "system_type",
        "capacity_kwp",
        "monthly_bill",
        "monthly_consumption_kwh",
        "roof_type",
        "estimated_value",
        "requirement",
        "assigned_to",
        "next_follow_up_at",
        "last_contacted_at",
        "lost_reason",
        "created_at",
        "lead_id",
    ]
    rows: list[list[Cell]] = [
        [
            service.code(x.number),
            x.name,
            x.company,
            x.phone,
            x.email,
            x.address,
            x.city,
            x.region,
            x.postal_code,
            x.customer_type,
            x.source,
            x.source_detail,
            x.stage,
            x.priority,
            x.system_type,
            x.capacity_kwp,
            x.monthly_bill,
            x.monthly_consumption_kwh,
            x.roof_type,
            x.estimated_value,
            x.requirement,
            names.get(x.assigned_to) if x.assigned_to else None,
            x.next_follow_up_at,
            x.last_contacted_at,
            x.lost_reason,
            x.created_at,
            str(x.id),
        ]
        for x in leads
    ]
    service.audit(
        db, tenant.organization_id, tenant.user_id, "leads.exported", None, rows=len(rows)
    )
    db.commit()
    return csv_response("leads.csv", header, rows)


# ------------------------------------------------------------------ import
_ALIASES: dict[str, str] = {
    "name": "name",
    "full_name": "name",
    "lead_name": "name",
    "contact_name": "name",
    "customer_name": "name",
    "contact_person": "name",
    "company": "company",
    "company_name": "company",
    "organization": "company",
    "business_name": "company",
    "phone": "phone",
    "mobile": "phone",
    "mobile_number": "phone",
    "phone_number": "phone",
    "contact_number": "phone",
    "whatsapp": "phone",
    "whatsapp_number": "phone",
    "email": "email",
    "email_address": "email",
    "e_mail": "email",
    "address": "address",
    "city": "city",
    "town": "city",
    "district": "city",
    "state": "region",
    "region": "region",
    "pincode": "postal_code",
    "pin_code": "postal_code",
    "pin": "postal_code",
    "postal_code": "postal_code",
    "zip": "postal_code",
    "type": "customer_type",
    "customer_type": "customer_type",
    "source": "source",
    "lead_source": "source",
    "source_detail": "source_detail",
    "campaign": "source_detail",
    "priority": "priority",
    "system_type": "system_type",
    "capacity": "capacity_kwp",
    "capacity_kwp": "capacity_kwp",
    "kw": "capacity_kwp",
    "kwp": "capacity_kwp",
    "system_size": "capacity_kwp",
    "system_size_kw": "capacity_kwp",
    "monthly_bill": "monthly_bill",
    "bill": "monthly_bill",
    "electricity_bill": "monthly_bill",
    "monthly_units": "monthly_consumption_kwh",
    "units": "monthly_consumption_kwh",
    "monthly_consumption_kwh": "monthly_consumption_kwh",
    "roof_type": "roof_type",
    "estimated_value": "estimated_value",
    "value": "estimated_value",
    "budget": "estimated_value",
    "deal_value": "estimated_value",
    "requirement": "requirement",
    "notes": "requirement",
    "note": "requirement",
    "remarks": "requirement",
    "message": "requirement",
    "comments": "requirement",
}


def _column(raw: str) -> str | None:
    key = "".join(ch if ch.isalnum() else "_" for ch in raw.strip().lower()).strip("_")
    while "__" in key:
        key = key.replace("__", "_")
    return _ALIASES.get(key)


def _choice(value: str) -> str:
    return value.strip().lower().replace(" ", "_").replace("-", "_")


@router.post("/import")
def import_leads(body: ImportIn, tenant: WriterDep, db: DbDep) -> ImportOut:
    """Add leads from a CSV export (a spreadsheet, a lead portal, an ad campaign). Columns are
    matched by name; unknown ones are ignored. Rows matching an open lead or an earlier row by
    phone or email are skipped as duplicates. dry_run checks the file without saving."""
    text = body.csv.removeprefix("﻿")
    reader = csv.reader(io.StringIO(text))
    try:
        header = next(reader)
    except (StopIteration, csv.Error) as exc:
        raise AppError(422, "invalid_csv", "The file has no header row") from exc
    mapping = [_column(h) for h in header]
    if "name" not in mapping:
        raise AppError(
            422, "missing_name_column", "The file needs a name column (or full name, contact name)"
        )
    try:
        # (line number in the file, cells); blank lines are skipped but keep the numbering.
        raw_rows = [(reader.line_num, r) for r in reader if any(cell.strip() for cell in r)]
    except csv.Error as exc:
        raise AppError(422, "invalid_csv", f"The file could not be read: {exc}") from exc
    if len(raw_rows) > IMPORT_MAX_ROWS:
        raise AppError(422, "too_many_rows", f"Import at most {IMPORT_MAX_ROWS} rows at a time")
    errors: list[ImportRowError] = []
    valid: list[LeadIn] = []
    duplicates = 0
    seen_phone: set[str] = set()
    seen_email: set[str] = set()
    for n, raw in raw_rows:
        data: dict[str, object] = {}
        for col, cell in zip(mapping, raw, strict=False):
            if col and cell.strip() and col not in data:
                value = cell.strip()
                if col in ("customer_type", "source", "priority", "system_type", "roof_type"):
                    value = _choice(value)
                if col in (
                    "capacity_kwp",
                    "monthly_bill",
                    "monthly_consumption_kwh",
                    "estimated_value",
                ):
                    value = value.replace(",", "").replace("₹", "").strip()
                data[col] = value
        data.setdefault("source", body.source)
        try:
            lead = LeadIn.model_validate(data)
        except ValidationError as exc:
            first = exc.errors()[0]
            field = ".".join(str(p) for p in first["loc"]) or "row"
            errors.append(ImportRowError(row=n, message=f"{field}: {first['msg']}"))
            continue
        key = service.phone_key(lead.phone)
        email = (lead.email or "").lower() or None
        if (key and key in seen_phone) or (email and email in seen_email):
            duplicates += 1
            continue
        if service.open_duplicate(db, tenant.organization_id, lead.phone, lead.email):
            duplicates += 1
            continue
        if key:
            seen_phone.add(key)
        if email:
            seen_email.add(email)
        valid.append(lead)
    created = 0
    if not body.dry_run and valid:
        number = service.next_number(db, tenant.organization_id)
        for lead_in in valid:
            new = _new_lead(tenant, lead_in, number)
            db.add(new)
            db.flush()
            service.log(db, new, "created", tenant.user_id, None, via="import")
            number += 1
            created += 1
        service.audit(
            db, tenant.organization_id, tenant.user_id, "leads.imported", None, rows=created
        )
        db.commit()
    return ImportOut(
        rows=len(raw_rows),
        valid=len(valid),
        created=created,
        duplicates=duplicates,
        errors=errors[:200],
        columns=sorted({c for c in mapping if c}),
    )


# ------------------------------------------------------------------ public form settings
def _capture_out(db: Session, cap: LeadCapture | None) -> CaptureOut:
    if cap is None:
        return CaptureOut(enabled=False, form_key="", path="", intro=None, assign_to=None)
    names = _people(db, {cap.assign_to})
    return CaptureOut(
        enabled=cap.enabled,
        form_key=cap.form_key,
        path=f"/enquire/{cap.form_key}",
        intro=cap.intro,
        assign_to=_person(cap.assign_to, names),
    )


@router.get("/capture")
def get_capture(tenant: TenantDep, db: DbDep) -> CaptureOut:
    cap = db.get(LeadCapture, tenant.organization_id)
    return _capture_out(db, cap)


@router.put("/capture")
def set_capture(body: CaptureIn, tenant: ManagerDep, db: DbDep) -> CaptureOut:
    _check_assignee(db, tenant, body.assign_to)
    cap = db.get(LeadCapture, tenant.organization_id, with_for_update=True)
    if cap is None:
        cap = LeadCapture(
            organization_id=tenant.organization_id, form_key=secrets.token_urlsafe(16)
        )
        db.add(cap)
    cap.enabled = body.enabled
    cap.intro = body.intro
    cap.assign_to = body.assign_to
    cap.updated_by = tenant.user_id
    record(
        db,
        action="lead_form.updated",
        resource_type="lead_form",
        resource_id=None,
        organization_id=tenant.organization_id,
        actor_user_id=tenant.user_id,
        metadata={"enabled": body.enabled},
    )
    db.commit()
    db.refresh(cap)
    return _capture_out(db, cap)


@router.post("/capture/rotate")
def rotate_capture(tenant: ManagerDep, db: DbDep) -> CaptureOut:
    """A new link for the form. The old link stops working at once."""
    cap = db.get(LeadCapture, tenant.organization_id, with_for_update=True)
    if cap is None:
        raise AppError(404, "not_found", "Set up the enquiry form first")
    cap.form_key = secrets.token_urlsafe(16)
    cap.updated_by = tenant.user_id
    record(
        db,
        action="lead_form.rotated",
        resource_type="lead_form",
        resource_id=None,
        organization_id=tenant.organization_id,
        actor_user_id=tenant.user_id,
        metadata={},
    )
    db.commit()
    db.refresh(cap)
    return _capture_out(db, cap)


# ------------------------------------------------------------------ one lead
def _new_lead(tenant: TenantContext, body: LeadIn, number: int) -> Lead:
    lead = Lead(
        organization_id=tenant.organization_id,
        number=number,
        assigned_to=body.assigned_to,
        next_follow_up_at=body.next_follow_up_at,
        created_by=tenant.user_id,
    )
    for field in _FIELDS:
        setattr(lead, field, getattr(body, field))
    return lead


@router.post("", status_code=status.HTTP_201_CREATED)
def create_lead(body: LeadIn, tenant: WriterDep, db: DbDep, force: bool = False) -> LeadOut:
    """`force=true` adds the lead even when an open lead has the same phone or email."""
    _check_assignee(db, tenant, body.assigned_to)
    if not force:
        _check_duplicate(db, tenant, body.phone, body.email, None)
    lead = _new_lead(tenant, body, service.next_number(db, tenant.organization_id))
    db.add(lead)
    db.flush()
    service.log(db, lead, "created", tenant.user_id, None, via="manual")
    if body.assigned_to is not None and body.assigned_to != tenant.user_id:
        names = _people(db, {body.assigned_to})
        service.log(db, lead, "assigned", tenant.user_id, None, to=names.get(body.assigned_to))
    service.audit(
        db,
        tenant.organization_id,
        tenant.user_id,
        "lead.created",
        lead.id,
        source=lead.source,
        number=lead.number,
    )
    db.commit()
    db.refresh(lead)
    return _out(db, lead)


@router.get("/{lead_id}")
def get_lead(lead_id: uuid.UUID, tenant: TenantDep, db: DbDep) -> LeadOut:
    return _out(db, _get(db, tenant, lead_id))


@router.patch("/{lead_id}")
def update_lead(
    lead_id: uuid.UUID, body: LeadPatch, tenant: WriterDep, db: DbDep, force: bool = False
) -> LeadOut:
    lead = _get(db, tenant, lead_id, lock=True)
    changed = body.model_fields_set
    for field in _REQUIRED:
        if field in changed and getattr(body, field) is None:
            raise AppError(422, "invalid_value", f"{field} cannot be empty")
    if "assigned_to" in changed:
        _check_assignee(db, tenant, body.assigned_to)
    if not force and ({"phone", "email"} & changed):
        _check_duplicate(
            db,
            tenant,
            body.phone if "phone" in changed else None,
            body.email if "email" in changed else None,
            lead.id,
        )
    if "next_follow_up_at" in changed and body.next_follow_up_at and lead.stage in CLOSED_STAGES:
        raise AppError(409, "lead_closed", "Reopen the lead before planning a follow-up")
    for field in _FIELDS:
        if field in changed:
            setattr(lead, field, getattr(body, field))
    if "assigned_to" in changed and body.assigned_to != lead.assigned_to:
        lead.assigned_to = body.assigned_to
        names = _people(db, {body.assigned_to})
        service.log(
            db,
            lead,
            "assigned",
            tenant.user_id,
            None,
            to=names.get(body.assigned_to) if body.assigned_to else None,
        )
        service.audit(db, tenant.organization_id, tenant.user_id, "lead.assigned", lead.id)
    if "next_follow_up_at" in changed and body.next_follow_up_at != lead.next_follow_up_at:
        lead.next_follow_up_at = body.next_follow_up_at
        service.log(
            db,
            lead,
            "follow_up_set",
            tenant.user_id,
            None,
            at=body.next_follow_up_at.isoformat() if body.next_follow_up_at else None,
        )
    fields = sorted(changed & set(_FIELDS))
    if fields:
        service.audit(
            db, tenant.organization_id, tenant.user_id, "lead.updated", lead.id, fields=fields
        )
    db.commit()
    db.refresh(lead)
    return _out(db, lead)


@router.delete("/{lead_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_lead(lead_id: uuid.UUID, tenant: ManagerDep, db: DbDep) -> Response:
    """Erase a lead and its history, for example when the person asks you to. A converted lead
    stays: its customer, site and project point at it."""
    lead = _get(db, tenant, lead_id, lock=True)
    if lead.customer_id is not None:
        raise AppError(
            409, "lead_converted", "A converted lead cannot be deleted; archive the customer"
        )
    number = lead.number
    db.delete(lead)
    service.audit(
        db, tenant.organization_id, tenant.user_id, "lead.deleted", lead_id, number=number
    )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{lead_id}/stage")
def change_stage(lead_id: uuid.UUID, body: StageIn, tenant: WriterDep, db: DbDep) -> LeadOut:
    lead = _get(db, tenant, lead_id, lock=True)
    if body.stage == "lost" and not body.lost_reason:
        raise AppError(422, "lost_reason_required", "Say why the lead was lost")
    if lead.customer_id is not None and body.stage != "won":
        raise AppError(409, "lead_converted", "A converted lead stays won")
    if body.stage == lead.stage and body.stage != "lost":
        return _out(db, lead)
    before = lead.stage
    service.set_stage(lead, body.stage, now(), body.lost_reason)
    service.log(
        db,
        lead,
        "stage_changed",
        tenant.user_id,
        body.lost_reason if body.stage == "lost" else body.note,
        **{"from": before, "to": body.stage},
    )
    if body.stage == "lost" and body.note:
        service.log(db, lead, "note", tenant.user_id, body.note)
    service.audit(
        db,
        tenant.organization_id,
        tenant.user_id,
        "lead.stage_changed",
        lead.id,
        stage=body.stage,
    )
    db.commit()
    db.refresh(lead)
    return _out(db, lead)


@router.post("/{lead_id}/activities", status_code=status.HTTP_201_CREATED)
def log_activity(lead_id: uuid.UUID, body: ActivityIn, tenant: WriterDep, db: DbDep) -> LeadOut:
    """Record a call, message, meeting, site visit or note. Contact with the person moves a new
    lead to contacted. next_follow_up_at, when sent, replaces the planned follow-up."""
    lead = _get(db, tenant, lead_id, lock=True)
    at = now()
    plan = "next_follow_up_at" in body.model_fields_set
    if plan and body.next_follow_up_at and lead.stage in CLOSED_STAGES:
        raise AppError(409, "lead_closed", "Reopen the lead before planning a follow-up")
    service.log(db, lead, body.kind, tenant.user_id, body.body)
    if body.kind in CONTACT_KINDS:
        lead.last_contacted_at = at
        if lead.stage == "new":
            service.set_stage(lead, "contacted", at)
            service.log(
                db,
                lead,
                "stage_changed",
                tenant.user_id,
                None,
                **{"from": "new", "to": "contacted"},
            )
    if plan and body.next_follow_up_at != lead.next_follow_up_at:
        lead.next_follow_up_at = body.next_follow_up_at
        service.log(
            db,
            lead,
            "follow_up_set",
            tenant.user_id,
            None,
            at=body.next_follow_up_at.isoformat() if body.next_follow_up_at else None,
        )
    service.audit(
        db, tenant.organization_id, tenant.user_id, "lead.activity_logged", lead.id, kind=body.kind
    )
    db.commit()
    db.refresh(lead)
    return _out(db, lead)


@router.post("/{lead_id}/convert")
def convert_lead(
    lead_id: uuid.UUID, body: ConvertIn, tenant: WriterDep, db: DbDep, force: bool = False
) -> LeadOut:
    """Win the lead: make (or reuse) the customer, add a site at the lead's address and, when
    asked, start a draft project sized from the lead. One transaction: all or nothing."""
    lead = _get(db, tenant, lead_id, lock=True)
    if lead.customer_id is not None:
        raise AppError(409, "already_converted", "This lead was already converted")
    if lead.stage == "lost":
        raise AppError(409, "lead_lost", "Reopen the lead before converting it")
    at = now()
    org = tenant.organization_id
    if body.customer_id is not None:
        customer = get_customer_row(db, tenant, body.customer_id)
        if customer.status != "active":
            raise AppError(409, "customer_archived", "Restore the customer first")
    else:
        if not force:
            _check_customer_duplicate(db, tenant, lead)
        customer = Customer(
            organization_id=org,
            name=lead.company or lead.name,
            customer_type=lead.customer_type,
            email=lead.email,
            phone=lead.phone,
            address_line1=lead.address,
            city=lead.city,
            region=lead.region,
            postal_code=lead.postal_code,
            notes=f"From lead {service.code(lead.number)}.",
            created_by=tenant.user_id,
        )
        db.add(customer)
        db.flush()
        db.add(
            CustomerContact(
                organization_id=org,
                customer_id=customer.id,
                name=lead.name,
                email=lead.email,
                phone=lead.phone,
                is_primary=True,
            )
        )
        record(
            db,
            action="customer.created",
            resource_type="customer",
            resource_id=customer.id,
            organization_id=org,
            actor_user_id=tenant.user_id,
            metadata={"customer_type": customer.customer_type, "lead": lead.number},
        )
    site = Site(
        organization_id=org,
        customer_id=customer.id,
        name=", ".join(p for p in (lead.company or lead.name, lead.city) if p)[:200],
        address_line1=lead.address,
        city=lead.city,
        region=lead.region,
        postal_code=lead.postal_code,
        country_code="IN",
        monthly_consumption_kwh=lead.monthly_consumption_kwh,
        roof_type=lead.roof_type,
        created_by=tenant.user_id,
    )
    db.add(site)
    db.flush()
    record(
        db,
        action="site.created",
        resource_type="site",
        resource_id=site.id,
        organization_id=org,
        actor_user_id=tenant.user_id,
        metadata={"customer_id": str(customer.id), "lead": lead.number},
    )
    project: Project | None = None
    if body.create_project:
        assumptions = AssumptionsIn.model_validate(
            {"capacity_kwp": str(lead.capacity_kwp)} if lead.capacity_kwp else {}
        ).to_json()
        project = start_project(
            db,
            tenant,
            site,
            customer,
            name=None,
            system_type=lead.system_type or "grid_tied",
            notes=lead.requirement,
            assumptions=assumptions,
        )
    lead.customer_id = customer.id
    lead.site_id = site.id
    lead.project_id = project.id if project else None
    lead.converted_at = at
    before = lead.stage
    service.set_stage(lead, "won", at)
    if before != "won":
        service.log(
            db, lead, "stage_changed", tenant.user_id, None, **{"from": before, "to": "won"}
        )
    service.log(
        db,
        lead,
        "converted",
        tenant.user_id,
        None,
        customer=customer.name,
        project=project_code(project.number) if project else None,
    )
    service.audit(
        db,
        org,
        tenant.user_id,
        "lead.converted",
        lead.id,
        customer_id=str(customer.id),
        project_id=str(project.id) if project else None,
    )
    db.commit()
    db.refresh(lead)
    return _out(db, lead)


def _check_customer_duplicate(db: Session, tenant: TenantContext, lead: Lead) -> None:
    conds: list[ColumnElement[bool]] = []
    key = service.phone_key(lead.phone)
    if key:
        conds.append(service.phone_digits(Customer.phone) == key)
    if lead.email:
        conds.append(Customer.email == lead.email)
    if not conds:
        return
    dup = db.execute(
        select(Customer.id, Customer.name)
        .where(
            Customer.organization_id == tenant.organization_id,
            Customer.status == "active",
            or_(*conds),
        )
        .limit(1)
    ).first()
    if dup is not None:
        raise AppError(
            409,
            "duplicate_customer",
            f"{dup.name} is already a customer with this phone or email",
            {"existing_customer_id": str(dup.id), "existing_customer_name": dup.name},
        )
