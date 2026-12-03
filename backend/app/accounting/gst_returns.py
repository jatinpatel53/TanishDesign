"""GST return screens and filing record (Phase 9.4).

GET  /gst/calendar?fy=2026-27        each period's returns, due dates and whether filed
GET  /gst/gstr1/{period}             GSTR-1 prepared from the books (?format=json downloads it)
GET  /gst/gstr3b/{period}            GSTR-3B with the tax payable after credit set-off
GET  /gst/cmp08/{period}             CMP-08 for composition registrations
GET  /gst/gstr1a/{period}            Advanced: what changed since the filed GSTR-1
POST /gst/returns/{type}/{period}/filed   record that it was filed (ARN); freezes a snapshot
POST /gst/returns/GSTR1/{period}/amend    Advanced: reopen for GSTR-1A until GSTR-3B is filed

A filed GSTR-1 (or CMP-08) locks sales documents dated in its period: invoices cannot be issued
or cancelled there and credit notes cannot be dated there. Corrections go in a later period, or
through GSTR-1A before the GSTR-3B is filed.
"""

from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.accounting import gstr, ledger, tiers
from app.api.errors import AppError
from app.api.schemas import StrictIn
from app.audit import record
from app.auth.deps import DbDep
from app.db.models import AccountingSettings, GstReturn
from app.tenancy.context import TenantContext, require_role

router = APIRouter(prefix="/api/v1/accounting/gst", tags=["accounting"])

BookDep = Annotated[TenantContext, Depends(require_role("owner", "admin"))]
ReturnType = Literal["GSTR1", "GSTR1A", "GSTR3B", "CMP08"]
Fy = Annotated[str, Query(pattern=r"^[0-9]{4}-[0-9]{2}$")]


def sales_locked(db: Session, org: uuid.UUID, on: date) -> None:
    """Refuse a sales document dated in a period whose GSTR-1 or CMP-08 has been filed."""
    r = db.scalars(
        select(GstReturn).where(
            GstReturn.organization_id == org,
            GstReturn.return_type.in_(("GSTR1", "CMP08")),
            GstReturn.status == "filed",
            GstReturn.period_start <= on,
            GstReturn.period_end >= on,
        )
    ).first()
    if r is not None:
        raise AppError(
            409,
            "gst_period_filed",
            f"{r.return_type} for {r.period} is filed. Date the document in an open period, "
            "or correct it with a credit note.",
        )


def _settings(db: Session, org: uuid.UUID, *, need_filing: bool = True) -> AccountingSettings:
    s = ledger.settings_of(db, org)
    if need_filing and s.gst_registration == "regular" and s.gst_filing is None:
        raise AppError(
            409,
            "gst_filing_missing",
            "Choose monthly or quarterly (QRMP) filing in the GST settings first",
        )
    return s


def _period(s: AccountingSettings, rtype: str, code: str) -> gstr.Period:
    return gstr.period_of(s, code, quarterly=True if rtype == "CMP08" else None)


def _filed(db: Session, org: uuid.UUID, rtype: str, code: str) -> GstReturn | None:
    return db.scalars(
        select(GstReturn).where(
            GstReturn.organization_id == org,
            GstReturn.return_type == rtype,
            GstReturn.period == code,
        )
    ).first()


class FiledInfo(BaseModel):
    status: str
    arn: str | None
    filed_on: date
    updated_at: datetime


def _info(r: GstReturn | None) -> FiledInfo | None:
    return FiledInfo.model_validate(r, from_attributes=True) if r else None


def _json_file(body: dict[str, Any], name: str) -> Response:
    return Response(
        content=json.dumps(body, indent=1),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{name}.json"'},
    )


# ---------------------------------------------------------------- calendar
class CalendarRow(BaseModel):
    period: str
    start: date
    end: date
    returns: dict[str, date]  # type -> due date
    filed: dict[str, FiledInfo]


class Calendar(BaseModel):
    fiscal_year: str
    gst_registration: str
    gst_filing: str | None
    periods: list[CalendarRow]


@router.get("/calendar")
def calendar(tenant: BookDep, db: DbDep, fy: Fy | None = None) -> Calendar:
    org = tenant.organization_id
    tiers.require(db, org, "gst.returns")
    s = _settings(db, org, need_filing=False)
    year = fy or ledger.fiscal_year(date.today())
    rows: list[CalendarRow] = []
    if s.gst_registration == "composition" or s.gst_filing is not None:
        quarterly = s.gst_registration == "composition" or s.gst_filing == "quarterly"
        done = {
            (r.return_type, r.period): r
            for r in db.scalars(select(GstReturn).where(GstReturn.organization_id == org))
        }
        for p in gstr.periods_in_year(s, year, quarterly=quarterly):
            due = gstr.due_dates(s, p)
            filed = {
                t: info
                for t in (*due, "GSTR1A")
                if (info := _info(done.get((t, p.code)))) is not None
            }
            rows.append(CalendarRow(period=p.code, start=p.start, end=p.end, returns=due,
                                    filed=filed))  # fmt: skip
    return Calendar(fiscal_year=year, gst_registration=s.gst_registration,
                    gst_filing=s.gst_filing, periods=rows)  # fmt: skip


# ---------------------------------------------------------------- returns
class Prepared(BaseModel):
    return_type: str
    period: str
    start: date
    end: date
    filed: FiledInfo | None
    summary: dict[str, Any]
    payload: dict[str, Any]  # the portal JSON


Fmt = Literal["view", "json"]


@router.get("/gstr1/{period}", response_model=None)
def get_gstr1(period: str, tenant: BookDep, db: DbDep, format: Fmt = "view") -> Prepared | Response:  # noqa: A002, E501
    org = tenant.organization_id
    tiers.require(db, org, "gst.returns")
    s = _settings(db, org)
    p = _period(s, "GSTR1", period)
    body = gstr.gstr1(db, org, s, p)
    if format == "json":
        return _json_file(body, f"GSTR1_{s.gstin}_{p.code}")
    return Prepared(return_type="GSTR1", period=p.code, start=p.start, end=p.end,
                    filed=_info(_filed(db, org, "GSTR1", p.code)),
                    summary=gstr.gstr1_summary(body), payload=body)  # fmt: skip


@router.get("/gstr3b/{period}", response_model=None)
def get_gstr3b(
    period: str, tenant: BookDep, db: DbDep, format: Fmt = "view"
) -> Prepared | Response:  # noqa: A002, E501
    org = tenant.organization_id
    tiers.require(db, org, "gst.returns")
    s = _settings(db, org)
    p = _period(s, "GSTR3B", period)
    out = gstr.gstr3b(db, org, s, p)
    if format == "json":
        return _json_file(out["json"], f"GSTR3B_{s.gstin}_{p.code}")
    return Prepared(return_type="GSTR3B", period=p.code, start=p.start, end=p.end,
                    filed=_info(_filed(db, org, "GSTR3B", p.code)),
                    summary=out["payment"], payload=out["json"])  # fmt: skip


@router.get("/cmp08/{period}", response_model=None)
def get_cmp08(period: str, tenant: BookDep, db: DbDep, format: Fmt = "view") -> Prepared | Response:  # noqa: A002, E501
    org = tenant.organization_id
    tiers.require(db, org, "gst.returns")
    s = _settings(db, org, need_filing=False)
    p = _period(s, "CMP08", period)
    body = gstr.cmp08(db, org, s, p)
    if format == "json":
        return _json_file(body, f"CMP08_{s.gstin}_{p.code}")
    return Prepared(return_type="CMP08", period=p.code, start=p.start, end=p.end,
                    filed=_info(_filed(db, org, "CMP08", p.code)),
                    summary={"tax_payable": body["tax_payable"]}, payload=body)  # fmt: skip


@router.get("/gstr1a/{period}", response_model=None)
def get_gstr1a(
    period: str, tenant: BookDep, db: DbDep, format: Fmt = "view"
) -> Prepared | Response:  # noqa: A002, E501
    org = tenant.organization_id
    tiers.require(db, org, "gst.amend")
    s = _settings(db, org)
    p = _period(s, "GSTR1", period)
    filed = _filed(db, org, "GSTR1", p.code)
    if filed is None:
        raise AppError(409, "gstr1_not_filed", "GSTR-1A amends a filed GSTR-1")
    body = gstr.gstr1a(gstr.gstr1(db, org, s, p), filed.summary)
    if format == "json":
        return _json_file(body, f"GSTR1A_{s.gstin}_{p.code}")
    changed = {k: len(v) for k, v in body.items() if isinstance(v, list)}
    return Prepared(return_type="GSTR1A", period=p.code, start=p.start, end=p.end,
                    filed=_info(_filed(db, org, "GSTR1A", p.code)),
                    summary={"changed": changed}, payload=body)  # fmt: skip


class FiledIn(StrictIn):
    arn: str | None = Field(default=None, pattern=r"^[A-Z0-9]{10,20}$")
    filed_on: date


def _audit(db: Session, t: TenantContext, action: str, r: GstReturn) -> None:
    record(
        db,
        action=action,
        resource_type="gst_return",
        resource_id=r.id,
        organization_id=t.organization_id,
        actor_user_id=t.user_id,
        metadata={"return_type": r.return_type, "period": r.period, "arn": r.arn},
    )


@router.post("/returns/{return_type}/{period}/filed", status_code=status.HTTP_201_CREATED)
def mark_filed(
    return_type: ReturnType, period: str, body: FiledIn, tenant: BookDep, db: DbDep
) -> Prepared:
    """Record that the return was filed on the portal. The prepared figures are frozen with it,
    and a GSTR-1 or CMP-08 locks the period's sales documents."""
    org = tenant.organization_id
    tiers.require(db, org, "gst.amend" if return_type == "GSTR1A" else "gst.returns")
    s = _settings(db, org, need_filing=return_type != "CMP08")
    p = _period(s, return_type, period)
    if body.filed_on < p.end + timedelta(days=1):
        raise AppError(422, "filed_before_period_end", "A return is filed after its period ends")
    if body.filed_on > date.today():
        raise AppError(422, "filed_in_future", "The filing date is in the future")
    if return_type == "GSTR1":
        snap = gstr.gstr1(db, org, s, p)
    elif return_type == "GSTR3B":
        snap = gstr.gstr3b(db, org, s, p)
    elif return_type == "CMP08":
        snap = gstr.cmp08(db, org, s, p)
    else:
        g1 = _filed(db, org, "GSTR1", p.code)
        if g1 is None or g1.status != "amending":
            raise AppError(409, "gstr1_not_amending", "Reopen the GSTR-1 for amendment first")
        snap = gstr.gstr1(db, org, s, p)
        g1.status = "filed"
        g1.summary = snap
    if _filed(db, org, return_type, p.code) is not None:
        raise AppError(409, "return_filed", f"{return_type} for {p.code} is already recorded")
    r = GstReturn(
        organization_id=org, return_type=return_type, period=p.code, period_start=p.start,
        period_end=p.end, arn=body.arn, filed_on=body.filed_on, summary=snap,
        filed_by=tenant.user_id,
    )  # fmt: skip
    db.add(r)
    db.flush()
    _audit(db, tenant, "accounting.gst_return_filed", r)
    db.commit()
    return Prepared(return_type=return_type, period=p.code, start=p.start, end=p.end,
                    filed=_info(r), summary={}, payload=snap)  # fmt: skip


@router.post("/returns/GSTR1/{period}/amend")
def amend_gstr1(period: str, tenant: BookDep, db: DbDep) -> FiledInfo:
    """Reopen a filed GSTR-1 so sales in the period can be corrected and sent in GSTR-1A. Only
    before the period's GSTR-3B is filed, and once per period."""
    org = tenant.organization_id
    tiers.require(db, org, "gst.amend")
    s = _settings(db, org)
    p = _period(s, "GSTR1", period)
    g1 = _filed(db, org, "GSTR1", p.code)
    if g1 is None:
        raise AppError(409, "gstr1_not_filed", "GSTR-1 for this period is not filed")
    if g1.status == "amending":
        raise AppError(409, "already_amending", "This GSTR-1 is already open for amendment")
    if _filed(db, org, "GSTR3B", p.code) is not None:
        raise AppError(409, "gstr3b_filed", "GSTR-1A is not allowed after GSTR-3B is filed")
    if _filed(db, org, "GSTR1A", p.code) is not None:
        raise AppError(409, "gstr1a_filed", "GSTR-1A for this period is already filed")
    g1.status = "amending"
    db.flush()
    _audit(db, tenant, "accounting.gst_return_amending", g1)
    db.commit()
    db.refresh(g1)
    return FiledInfo.model_validate(g1, from_attributes=True)
