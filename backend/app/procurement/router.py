"""Procurement API: purchase requests, supplier quotes, purchase orders, receiving (Phase 7.5).

Flow: someone raises a purchase request for stock items; an owner or admin approves it; buyers ask
suppliers for quotes and record the prices they send back; the request page compares them line by
line; a purchase order is raised from the chosen quote (or directly), issued, and received into a
warehouse. Receiving posts ordinary stock receipts that point at the order line, and the database
keeps each line's received quantity equal to the ledger, so a receipt reversed in Inventory is
also taken off the order. Supplier quotes are prices for this company only; they are never stock
and never change catalogue offers."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.api.errors import AppError
from app.api.schemas import StrictIn
from app.audit import record
from app.auth.deps import DbDep
from app.db.models import (
    InventoryItem,
    Project,
    PurchaseOrder,
    PurchaseOrderLine,
    PurchaseRequest,
    PurchaseRequestLine,
    QuoteLine,
    QuoteRequest,
    StockBalance,
    StockMovement,
    Supplier,
    User,
    Warehouse,
)
from app.inventory.router import IdemKey, Qty, post_movements
from app.tenancy.context import TenantContext, TenantDep, require_role

router = APIRouter(prefix="/api/v1/procurement", tags=["procurement"])

REQUESTERS = ("owner", "admin", "engineer", "sales", "procurement", "warehouse")
APPROVERS = ("owner", "admin")
BUYERS = ("owner", "admin", "procurement")
RECEIVERS = ("owner", "admin", "procurement", "warehouse")
RequesterDep = Annotated[TenantContext, Depends(require_role(*REQUESTERS))]
ApproverDep = Annotated[TenantContext, Depends(require_role(*APPROVERS))]
BuyerDep = Annotated[TenantContext, Depends(require_role(*BUYERS))]
ReceiverDep = Annotated[TenantContext, Depends(require_role(*RECEIVERS))]
Price = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=6)]
Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
CENT = Decimal("0.01")


def _audit(
    db: Session, tenant: TenantContext, action: str, rtype: str, rid: uuid.UUID, **meta: object
) -> None:
    record(
        db,
        action=action,
        resource_type=rtype,
        resource_id=rid,
        organization_id=tenant.organization_id,
        actor_user_id=tenant.user_id,
        metadata=dict(meta),
    )


def _next_number(
    db: Session, tenant: TenantContext, model: type[PurchaseRequest] | type[PurchaseOrder]
) -> int:
    """Next PR/PO number for this company; an advisory lock serialises concurrent creates."""
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:k))"),
        {"k": f"{model.__tablename__}:{tenant.organization_id}"},
    )
    top = db.scalar(
        select(func.max(model.number)).where(model.organization_id == tenant.organization_id)
    )
    return (top or 0) + 1


def _flush_status(db: Session) -> None:
    try:
        db.flush()
    except DBAPIError as e:
        diag = getattr(e.orig, "diag", None)
        if getattr(diag, "constraint_name", None) == "ck_procurement_status_flow":
            raise AppError(409, "invalid_status", "That step is not allowed any more") from e
        raise


def _names(db: Session, raw: Iterable[uuid.UUID | None]) -> dict[uuid.UUID, str]:
    ids = {i for i in raw if i is not None}
    if not ids:
        return {}
    return dict(db.execute(select(User.id, User.full_name).where(User.id.in_(ids))).all())


def _items(
    db: Session, tenant: TenantContext, ids: set[uuid.UUID]
) -> dict[uuid.UUID, InventoryItem]:
    if not ids:
        return {}
    found = {
        i.id: i
        for i in db.scalars(
            select(InventoryItem).where(
                InventoryItem.organization_id == tenant.organization_id,
                InventoryItem.id.in_(ids),
            )
        )
    }
    if len(found) != len(ids):
        raise AppError(422, "item_not_found", "A stock item on this list was not found")
    return found


def _supplier(db: Session, tenant: TenantContext, sid: uuid.UUID) -> Supplier:
    s = db.get(Supplier, sid)
    if s is None or s.organization_id not in (None, tenant.organization_id):
        raise AppError(422, "supplier_not_found", "Supplier not found")
    return s


def _warehouse(db: Session, tenant: TenantContext, wid: uuid.UUID) -> Warehouse:
    w = db.get(Warehouse, wid)
    if w is None or w.organization_id != tenant.organization_id:
        raise AppError(422, "warehouse_not_found", "Warehouse not found")
    if not w.is_active:
        raise AppError(409, "inactive", "That warehouse is closed")
    return w


def _money(v: Decimal) -> Decimal:
    return v.quantize(CENT)


# ================================================================ purchase requests
class RequestLineIn(StrictIn):
    item_id: uuid.UUID
    quantity: Qty
    note: str | None = Field(default=None, max_length=300)


class RequestIn(StrictIn):
    title: str = Field(min_length=1, max_length=160)
    needed_by: date | None = None
    project_id: uuid.UUID | None = None
    notes: str | None = Field(default=None, max_length=2000)
    lines: list[RequestLineIn] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def _unique(self) -> RequestIn:
        if len({ln.item_id for ln in self.lines}) != len(self.lines):
            raise ValueError("each stock item can appear once; combine the quantities")
        return self


class RequestPatch(StrictIn):
    title: str | None = Field(default=None, min_length=1, max_length=160)
    needed_by: date | None = None
    project_id: uuid.UUID | None = None
    notes: str | None = Field(default=None, max_length=2000)
    lines: list[RequestLineIn] | None = Field(default=None, min_length=1, max_length=100)

    @model_validator(mode="after")
    def _unique(self) -> RequestPatch:
        if self.lines and len({ln.item_id for ln in self.lines}) != len(self.lines):
            raise ValueError("each stock item can appear once; combine the quantities")
        return self


class DecisionIn(StrictIn):
    note: str | None = Field(default=None, max_length=500)


class RejectIn(StrictIn):
    note: str = Field(min_length=3, max_length=500)


class RequestSummaryOut(BaseModel):
    id: uuid.UUID
    number: int
    code: str
    title: str
    status: str
    needed_by: date | None
    project_id: uuid.UUID | None
    project_name: str | None
    line_count: int
    quote_count: int
    requested_by_name: str
    created_at: datetime


class RequestLineOut(BaseModel):
    id: uuid.UUID
    item_id: uuid.UUID
    item_sku: str
    item_name: str
    unit_code: str
    quantity: Decimal
    on_hand: Decimal
    ordered: Decimal
    note: str | None
    best_quote_id: uuid.UUID | None


class QuoteLineOut(BaseModel):
    request_line_id: uuid.UUID
    unit_price: Decimal
    line_total: Decimal
    lead_time_days: int | None
    note: str | None


class QuoteOut(BaseModel):
    id: uuid.UUID
    supplier_id: uuid.UUID
    supplier_name: str
    status: str
    currency_code: str | None
    valid_until: date | None
    supplier_reference: str | None
    notes: str | None
    lines: list[QuoteLineOut]
    quoted_lines: int
    total: Decimal | None
    order_id: uuid.UUID | None
    responded_at: datetime | None
    created_at: datetime


class OrderSummaryOut(BaseModel):
    id: uuid.UUID
    number: int
    code: str
    status: str
    supplier_id: uuid.UUID
    supplier_name: str
    warehouse_code: str
    currency_code: str
    total: Decimal
    received_percent: int
    request_id: uuid.UUID | None
    request_code: str | None
    expected_date: date | None
    created_at: datetime


class RequestOut(RequestSummaryOut):
    notes: str | None
    submitted_at: datetime | None
    decided_by_name: str | None
    decided_at: datetime | None
    decision_note: str | None
    requested_by: uuid.UUID
    lines: list[RequestLineOut]
    quotes: list[QuoteOut]
    orders: list[OrderSummaryOut]


def _pr_code(n: int) -> str:
    return f"PR-{n:04d}"


def _po_code(n: int) -> str:
    return f"PO-{n:04d}"


def _request(
    db: Session, tenant: TenantContext, rid: uuid.UUID, lock: bool = False
) -> PurchaseRequest:
    stmt = select(PurchaseRequest).where(
        PurchaseRequest.id == rid, PurchaseRequest.organization_id == tenant.organization_id
    )
    r = db.scalar(stmt.with_for_update() if lock else stmt)
    if r is None:
        raise AppError(404, "request_not_found", "Purchase request not found")
    return r


def _project_names(db: Session, raw: Iterable[uuid.UUID | None]) -> dict[uuid.UUID, str]:
    ids = {i for i in raw if i is not None}
    if not ids:
        return {}
    return dict(db.execute(select(Project.id, Project.name).where(Project.id.in_(ids))).all())


def _request_summaries(db: Session, rows: list[PurchaseRequest]) -> list[RequestSummaryOut]:
    ids = [r.id for r in rows]
    lines = dict(
        db.execute(
            select(PurchaseRequestLine.request_id, func.count())
            .where(PurchaseRequestLine.request_id.in_(ids))
            .group_by(PurchaseRequestLine.request_id)
        ).all()
    )
    quotes = dict(
        db.execute(
            select(QuoteRequest.request_id, func.count())
            .where(QuoteRequest.request_id.in_(ids))
            .group_by(QuoteRequest.request_id)
        ).all()
    )
    users = _names(db, {r.requested_by for r in rows})
    projects = _project_names(db, {r.project_id for r in rows})
    return [
        RequestSummaryOut(
            id=r.id,
            number=r.number,
            code=_pr_code(r.number),
            title=r.title,
            status=r.status,
            needed_by=r.needed_by,
            project_id=r.project_id,
            project_name=projects.get(r.project_id) if r.project_id else None,
            line_count=lines.get(r.id, 0),
            quote_count=quotes.get(r.id, 0),
            requested_by_name=users.get(r.requested_by, ""),
            created_at=r.created_at,
        )
        for r in rows
    ]


def _quotes_out(
    db: Session, quotes: list[QuoteRequest], qty_by_line: dict[uuid.UUID, Decimal]
) -> list[QuoteOut]:
    if not quotes:
        return []
    suppliers = dict(
        db.execute(
            select(Supplier.id, Supplier.name).where(
                Supplier.id.in_({q.supplier_id for q in quotes})
            )
        ).all()
    )
    by_quote: dict[uuid.UUID, list[QuoteLine]] = {q.id: [] for q in quotes}
    for ql in db.scalars(select(QuoteLine).where(QuoteLine.quote_id.in_(list(by_quote)))):
        by_quote[ql.quote_id].append(ql)
    orders = dict(
        db.execute(
            select(PurchaseOrder.quote_id, PurchaseOrder.id).where(
                PurchaseOrder.quote_id.in_(list(by_quote))
            )
        ).all()
    )
    out = []
    for q in quotes:
        qls = [ql for ql in by_quote[q.id] if ql.request_line_id in qty_by_line]
        lines = [
            QuoteLineOut(
                request_line_id=ql.request_line_id,
                unit_price=ql.unit_price,
                line_total=_money(ql.unit_price * qty_by_line[ql.request_line_id]),
                lead_time_days=ql.lead_time_days,
                note=ql.note,
            )
            for ql in qls
        ]
        out.append(
            QuoteOut(
                id=q.id,
                supplier_id=q.supplier_id,
                supplier_name=suppliers.get(q.supplier_id, ""),
                status=q.status,
                currency_code=q.currency_code,
                valid_until=q.valid_until,
                supplier_reference=q.supplier_reference,
                notes=q.notes,
                lines=lines,
                quoted_lines=len(lines),
                total=sum((ln.line_total for ln in lines), Decimal(0))
                if q.status == "received"
                else None,
                order_id=orders.get(q.id),
                responded_at=q.responded_at,
                created_at=q.created_at,
            )
        )
    return out


def _request_out(db: Session, tenant: TenantContext, r: PurchaseRequest) -> RequestOut:
    summary = _request_summaries(db, [r])[0]
    lines = list(
        db.scalars(
            select(PurchaseRequestLine)
            .where(PurchaseRequestLine.request_id == r.id)
            .order_by(PurchaseRequestLine.id)
        )
    )
    items = _items(db, tenant, {ln.item_id for ln in lines}) if lines else {}
    on_hand = dict(
        db.execute(
            select(StockBalance.item_id, func.sum(StockBalance.on_hand))
            .where(StockBalance.item_id.in_(list(items)))
            .group_by(StockBalance.item_id)
        ).all()
    )
    ordered = dict(
        db.execute(
            select(PurchaseOrderLine.request_line_id, func.sum(PurchaseOrderLine.quantity))
            .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderLine.order_id)
            .where(
                PurchaseOrderLine.request_line_id.in_([ln.id for ln in lines]),
                PurchaseOrder.status != "cancelled",
            )
            .group_by(PurchaseOrderLine.request_line_id)
        ).all()
    )
    quotes = list(
        db.scalars(
            select(QuoteRequest)
            .where(QuoteRequest.request_id == r.id)
            .order_by(QuoteRequest.created_at)
        )
    )
    qty_by_line = {ln.id: ln.quantity for ln in lines}
    quotes_out = _quotes_out(db, quotes, qty_by_line)
    # Cheapest received quote per line (same currency only: compare INR with INR).
    best: dict[uuid.UUID, tuple[Decimal, uuid.UUID]] = {}
    currencies = {q.currency_code for q in quotes_out if q.status == "received"}
    if len(currencies) == 1:
        for q in quotes_out:
            if q.status != "received":
                continue
            for ql in q.lines:
                cur = best.get(ql.request_line_id)
                if cur is None or ql.unit_price < cur[0]:
                    best[ql.request_line_id] = (ql.unit_price, q.id)
    orders = list(
        db.scalars(
            select(PurchaseOrder)
            .where(PurchaseOrder.request_id == r.id)
            .order_by(PurchaseOrder.number)
        )
    )
    decided = _names(db, {r.decided_by})
    return RequestOut(
        **summary.model_dump(),
        notes=r.notes,
        submitted_at=r.submitted_at,
        decided_by_name=decided.get(r.decided_by) if r.decided_by else None,
        decided_at=r.decided_at,
        decision_note=r.decision_note,
        requested_by=r.requested_by,
        lines=[
            RequestLineOut(
                id=ln.id,
                item_id=ln.item_id,
                item_sku=items[ln.item_id].sku,
                item_name=items[ln.item_id].name,
                unit_code=items[ln.item_id].unit_code,
                quantity=ln.quantity,
                on_hand=on_hand.get(ln.item_id) or Decimal(0),
                ordered=ordered.get(ln.id) or Decimal(0),
                note=ln.note,
                best_quote_id=best[ln.id][1] if ln.id in best else None,
            )
            for ln in lines
        ],
        quotes=quotes_out,
        orders=_order_summaries(db, orders),
    )


def _check_project(db: Session, tenant: TenantContext, pid: uuid.UUID | None) -> None:
    if pid is None:
        return
    p = db.get(Project, pid)
    if p is None or p.organization_id != tenant.organization_id:
        raise AppError(422, "project_not_found", "Project not found")


def _set_lines(
    db: Session, tenant: TenantContext, r: PurchaseRequest, lines: list[RequestLineIn]
) -> None:
    items = _items(db, tenant, {ln.item_id for ln in lines})
    if any(not it.is_active for it in items.values()):
        raise AppError(409, "inactive", "An archived stock item cannot be requested")
    for old in db.scalars(
        select(PurchaseRequestLine).where(PurchaseRequestLine.request_id == r.id)
    ):
        db.delete(old)
    db.flush()
    for ln in lines:
        db.add(
            PurchaseRequestLine(
                organization_id=tenant.organization_id,
                request_id=r.id,
                item_id=ln.item_id,
                quantity=ln.quantity,
                note=ln.note.strip() if ln.note else None,
            )
        )


@router.get("/requests")
def list_requests(
    tenant: TenantDep,
    db: DbDep,
    status_: Annotated[
        Literal[
            "open", "draft", "submitted", "approved", "rejected", "ordered", "cancelled", "all"
        ],
        Query(alias="status"),
    ] = "all",
) -> list[RequestSummaryOut]:
    stmt = select(PurchaseRequest).where(PurchaseRequest.organization_id == tenant.organization_id)
    if status_ == "open":
        stmt = stmt.where(PurchaseRequest.status.in_(("draft", "submitted", "approved")))
    elif status_ != "all":
        stmt = stmt.where(PurchaseRequest.status == status_)
    rows = list(db.scalars(stmt.order_by(PurchaseRequest.number.desc()).limit(200)))
    return _request_summaries(db, rows)


@router.post("/requests", status_code=status.HTTP_201_CREATED)
def create_request(body: RequestIn, tenant: RequesterDep, db: DbDep) -> RequestOut:
    _check_project(db, tenant, body.project_id)
    r = PurchaseRequest(
        organization_id=tenant.organization_id,
        number=_next_number(db, tenant, PurchaseRequest),
        title=body.title.strip(),
        needed_by=body.needed_by,
        project_id=body.project_id,
        notes=body.notes,
        requested_by=tenant.user_id,
    )
    db.add(r)
    db.flush()
    _set_lines(db, tenant, r, body.lines)
    db.flush()
    _audit(
        db, tenant, "procurement.request_created", "purchase_request", r.id,
        number=r.number, lines=len(body.lines),
    )  # fmt: skip
    db.commit()
    db.refresh(r)
    return _request_out(db, tenant, r)


@router.get("/requests/{request_id}")
def get_request(request_id: uuid.UUID, tenant: TenantDep, db: DbDep) -> RequestOut:
    return _request_out(db, tenant, _request(db, tenant, request_id))


def _own_or_approver(tenant: TenantContext, r: PurchaseRequest) -> None:
    if r.requested_by != tenant.user_id and tenant.role not in APPROVERS:
        raise AppError(403, "forbidden", "Only the requester or an owner or admin can do this")


@router.patch("/requests/{request_id}")
def update_request(
    request_id: uuid.UUID, body: RequestPatch, tenant: RequesterDep, db: DbDep
) -> RequestOut:
    r = _request(db, tenant, request_id, lock=True)
    _own_or_approver(tenant, r)
    if r.status != "draft":
        raise AppError(409, "not_draft", "Only a draft request can be changed")
    changed = body.model_fields_set
    if "title" in changed:
        if body.title is None:
            raise AppError(422, "invalid_value", "title cannot be empty")
        r.title = body.title.strip()
    if "project_id" in changed:
        _check_project(db, tenant, body.project_id)
        r.project_id = body.project_id
    for f in ("needed_by", "notes"):
        if f in changed:
            setattr(r, f, getattr(body, f))
    if "lines" in changed:
        if body.lines is None:
            raise AppError(422, "invalid_value", "a request needs at least one line")
        _set_lines(db, tenant, r, body.lines)
    db.flush()
    _audit(
        db, tenant, "procurement.request_updated", "purchase_request", r.id, fields=sorted(changed)
    )
    db.commit()
    db.refresh(r)
    return _request_out(db, tenant, r)


@router.post("/requests/{request_id}/submit")
def submit_request(request_id: uuid.UUID, tenant: RequesterDep, db: DbDep) -> RequestOut:
    r = _request(db, tenant, request_id, lock=True)
    _own_or_approver(tenant, r)
    if r.status != "draft":
        raise AppError(409, "not_draft", "Only a draft request can be submitted")
    r.status = "submitted"
    r.submitted_at = datetime.now(UTC)
    _flush_status(db)
    _audit(db, tenant, "procurement.request_submitted", "purchase_request", r.id)
    db.commit()
    db.refresh(r)
    return _request_out(db, tenant, r)


@router.post("/requests/{request_id}/approve")
def approve_request(
    request_id: uuid.UUID, body: DecisionIn, tenant: ApproverDep, db: DbDep
) -> RequestOut:
    r = _request(db, tenant, request_id, lock=True)
    if r.status != "submitted":
        raise AppError(409, "not_submitted", "Only a submitted request can be approved")
    # Four eyes: an admin cannot approve their own request; the owner can.
    if r.requested_by == tenant.user_id and tenant.role != "owner":
        raise AppError(403, "own_request", "Someone else must approve your own request")
    r.status = "approved"
    r.decided_by = tenant.user_id
    r.decided_at = datetime.now(UTC)
    r.decision_note = body.note.strip() if body.note else None
    _flush_status(db)
    _audit(db, tenant, "procurement.request_approved", "purchase_request", r.id)
    db.commit()
    db.refresh(r)
    return _request_out(db, tenant, r)


@router.post("/requests/{request_id}/reject")
def reject_request(
    request_id: uuid.UUID, body: RejectIn, tenant: ApproverDep, db: DbDep
) -> RequestOut:
    r = _request(db, tenant, request_id, lock=True)
    if r.status != "submitted":
        raise AppError(409, "not_submitted", "Only a submitted request can be rejected")
    r.status = "rejected"
    r.decided_by = tenant.user_id
    r.decided_at = datetime.now(UTC)
    r.decision_note = body.note.strip()
    _flush_status(db)
    _audit(db, tenant, "procurement.request_rejected", "purchase_request", r.id)
    db.commit()
    db.refresh(r)
    return _request_out(db, tenant, r)


@router.post("/requests/{request_id}/cancel")
def cancel_request(
    request_id: uuid.UUID, body: DecisionIn, tenant: RequesterDep, db: DbDep
) -> RequestOut:
    r = _request(db, tenant, request_id, lock=True)
    _own_or_approver(tenant, r)
    if r.status not in ("draft", "submitted", "approved"):
        raise AppError(409, "invalid_status", "This request can no longer be cancelled")
    r.status = "cancelled"
    if body.note:
        r.decision_note = body.note.strip()
    _flush_status(db)
    _audit(db, tenant, "procurement.request_cancelled", "purchase_request", r.id)
    db.commit()
    db.refresh(r)
    return _request_out(db, tenant, r)


# ================================================================ supplier quotes
class QuoteRequestIn(StrictIn):
    supplier_id: uuid.UUID
    notes: str | None = Field(default=None, max_length=1000)


class QuoteLineIn(StrictIn):
    request_line_id: uuid.UUID
    unit_price: Price
    lead_time_days: int | None = Field(default=None, ge=0, le=365)
    note: str | None = Field(default=None, max_length=300)


class QuoteRecordIn(StrictIn):
    currency_code: Currency = "INR"
    valid_until: date | None = None
    supplier_reference: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=1000)
    lines: list[QuoteLineIn] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def _unique(self) -> QuoteRecordIn:
        if len({ln.request_line_id for ln in self.lines}) != len(self.lines):
            raise ValueError("price each request line once")
        return self


def _quote(db: Session, tenant: TenantContext, qid: uuid.UUID) -> QuoteRequest:
    q = db.scalar(
        select(QuoteRequest)
        .where(QuoteRequest.id == qid, QuoteRequest.organization_id == tenant.organization_id)
        .with_for_update()
    )
    if q is None:
        raise AppError(404, "quote_not_found", "Quote not found")
    return q


@router.post("/requests/{request_id}/quotes", status_code=status.HTTP_201_CREATED)
def request_quote(
    request_id: uuid.UUID, body: QuoteRequestIn, tenant: BuyerDep, db: DbDep
) -> RequestOut:
    r = _request(db, tenant, request_id, lock=True)
    if r.status not in ("submitted", "approved", "ordered"):
        raise AppError(409, "invalid_status", "Submit the request before asking for quotes")
    s = _supplier(db, tenant, body.supplier_id)
    if s.status != "active":
        raise AppError(409, "inactive", "That supplier is inactive")
    q = QuoteRequest(
        organization_id=tenant.organization_id,
        request_id=r.id,
        supplier_id=s.id,
        notes=body.notes,
        created_by=tenant.user_id,
    )
    db.add(q)
    try:
        db.flush()
    except IntegrityError as e:
        raise AppError(409, "quote_exists", "This supplier was already asked for a quote") from e
    _audit(
        db, tenant, "procurement.quote_requested", "quote_request", q.id,
        request=r.number, supplier=s.name,
    )  # fmt: skip
    db.commit()
    return _request_out(db, tenant, r)


@router.post("/quotes/{quote_id}/record")
def record_quote(
    quote_id: uuid.UUID, body: QuoteRecordIn, tenant: BuyerDep, db: DbDep
) -> RequestOut:
    q = _quote(db, tenant, quote_id)
    r = _request(db, tenant, q.request_id, lock=True)
    if r.status not in ("submitted", "approved", "ordered"):
        raise AppError(409, "invalid_status", "This request is closed")
    if db.scalar(select(PurchaseOrder.id).where(PurchaseOrder.quote_id == q.id)):
        raise AppError(409, "quote_ordered", "An order was raised from this quote; it is final")
    valid_lines = set(
        db.scalars(select(PurchaseRequestLine.id).where(PurchaseRequestLine.request_id == r.id))
    )
    if any(ln.request_line_id not in valid_lines for ln in body.lines):
        raise AppError(422, "line_not_found", "A priced line is not on this request")
    for old in db.scalars(select(QuoteLine).where(QuoteLine.quote_id == q.id)):
        db.delete(old)
    db.flush()
    for ln in body.lines:
        db.add(
            QuoteLine(
                quote_id=q.id,
                request_line_id=ln.request_line_id,
                unit_price=ln.unit_price,
                lead_time_days=ln.lead_time_days,
                note=ln.note,
            )
        )
    q.status = "received"
    q.currency_code = body.currency_code
    q.valid_until = body.valid_until
    q.supplier_reference = body.supplier_reference
    if body.notes is not None:
        q.notes = body.notes
    q.responded_at = datetime.now(UTC)
    db.flush()
    _audit(
        db, tenant, "procurement.quote_recorded", "quote_request", q.id,
        request=r.number, lines=len(body.lines), currency=body.currency_code,
    )  # fmt: skip
    db.commit()
    return _request_out(db, tenant, r)


@router.post("/quotes/{quote_id}/decline")
def decline_quote(quote_id: uuid.UUID, body: DecisionIn, tenant: BuyerDep, db: DbDep) -> RequestOut:
    q = _quote(db, tenant, quote_id)
    if db.scalar(select(PurchaseOrder.id).where(PurchaseOrder.quote_id == q.id)):
        raise AppError(409, "quote_ordered", "An order was raised from this quote; it is final")
    q.status = "declined"
    if body.note:
        q.notes = body.note.strip()
    q.responded_at = datetime.now(UTC)
    db.flush()
    _audit(db, tenant, "procurement.quote_declined", "quote_request", q.id)
    db.commit()
    return _request_out(db, tenant, _request(db, tenant, q.request_id))


# ================================================================ purchase orders
class OrderLineIn(StrictIn):
    item_id: uuid.UUID
    quantity: Qty
    unit_price: Price


class OrderIn(StrictIn):
    supplier_id: uuid.UUID
    warehouse_id: uuid.UUID
    currency_code: Currency = "INR"
    expected_date: date | None = None
    notes: str | None = Field(default=None, max_length=2000)
    lines: list[OrderLineIn] = Field(min_length=1, max_length=100)
    idempotency_key: IdemKey | None = None

    @model_validator(mode="after")
    def _unique(self) -> OrderIn:
        if len({ln.item_id for ln in self.lines}) != len(self.lines):
            raise ValueError("each stock item can appear once; combine the quantities")
        return self


class OrderFromQuoteIn(StrictIn):
    warehouse_id: uuid.UUID
    expected_date: date | None = None
    notes: str | None = Field(default=None, max_length=2000)
    idempotency_key: IdemKey | None = None


class OrderPatch(StrictIn):
    warehouse_id: uuid.UUID | None = None
    expected_date: date | None = None
    notes: str | None = Field(default=None, max_length=2000)
    lines: list[OrderLineIn] | None = Field(default=None, min_length=1, max_length=100)

    @model_validator(mode="after")
    def _unique(self) -> OrderPatch:
        if self.lines and len({ln.item_id for ln in self.lines}) != len(self.lines):
            raise ValueError("each stock item can appear once; combine the quantities")
        return self


class CloseIn(StrictIn):
    note: str = Field(min_length=3, max_length=500)


class ReceiveLineIn(StrictIn):
    line_id: uuid.UUID
    quantity: Qty


class ReceiveIn(StrictIn):
    warehouse_id: uuid.UUID | None = None
    reference: str | None = Field(default=None, max_length=120)
    note: str | None = Field(default=None, max_length=500)
    lines: list[ReceiveLineIn] = Field(min_length=1, max_length=100)
    idempotency_key: IdemKey | None = None

    @model_validator(mode="after")
    def _unique(self) -> ReceiveIn:
        if len({ln.line_id for ln in self.lines}) != len(self.lines):
            raise ValueError("receive each order line once per delivery")
        return self


class OrderLineOut(BaseModel):
    id: uuid.UUID
    item_id: uuid.UUID
    item_sku: str
    item_name: str
    unit_code: str
    quantity: Decimal
    unit_price: Decimal
    line_total: Decimal
    received_quantity: Decimal
    outstanding: Decimal


class ReceiptOut(BaseModel):
    movement_id: uuid.UUID
    line_id: uuid.UUID
    item_sku: str
    warehouse_code: str
    kind: str
    quantity: Decimal
    reference: str | None
    created_by_name: str
    created_at: datetime


class OrderOut(OrderSummaryOut):
    warehouse_id: uuid.UUID
    warehouse_name: str
    quote_id: uuid.UUID | None
    notes: str | None
    issued_at: datetime | None
    closed_at: datetime | None
    close_note: str | None
    created_by_name: str
    lines: list[OrderLineOut]
    receipts: list[ReceiptOut]


def _order(db: Session, tenant: TenantContext, oid: uuid.UUID, lock: bool = False) -> PurchaseOrder:
    stmt = select(PurchaseOrder).where(
        PurchaseOrder.id == oid, PurchaseOrder.organization_id == tenant.organization_id
    )
    o = db.scalar(stmt.with_for_update() if lock else stmt)
    if o is None:
        raise AppError(404, "order_not_found", "Purchase order not found")
    return o


def _order_summaries(db: Session, rows: list[PurchaseOrder]) -> list[OrderSummaryOut]:
    if not rows:
        return []
    ids = [o.id for o in rows]
    totals: dict[uuid.UUID, tuple[Decimal, Decimal, Decimal]] = {}
    for oid, total, qty, rec in db.execute(
        select(
            PurchaseOrderLine.order_id,
            func.sum(PurchaseOrderLine.quantity * PurchaseOrderLine.unit_price),
            func.sum(PurchaseOrderLine.quantity),
            func.sum(PurchaseOrderLine.received_quantity),
        )
        .where(PurchaseOrderLine.order_id.in_(ids))
        .group_by(PurchaseOrderLine.order_id)
    ):
        totals[oid] = (total, qty, rec)
    suppliers = dict(
        db.execute(
            select(Supplier.id, Supplier.name).where(Supplier.id.in_({o.supplier_id for o in rows}))
        ).all()
    )
    whs = dict(
        db.execute(
            select(Warehouse.id, Warehouse.code).where(
                Warehouse.id.in_({o.warehouse_id for o in rows})
            )
        ).all()
    )
    reqs = dict(
        db.execute(
            select(PurchaseRequest.id, PurchaseRequest.number).where(
                PurchaseRequest.id.in_({o.request_id for o in rows if o.request_id})
            )
        ).all()
    )
    out = []
    for o in rows:
        total, qty, rec = totals.get(o.id, (Decimal(0), Decimal(0), Decimal(0)))
        out.append(
            OrderSummaryOut(
                id=o.id,
                number=o.number,
                code=_po_code(o.number),
                status=o.status,
                supplier_id=o.supplier_id,
                supplier_name=suppliers.get(o.supplier_id, ""),
                warehouse_code=whs.get(o.warehouse_id, ""),
                currency_code=o.currency_code,
                total=_money(total),
                received_percent=int(rec * 100 / qty) if qty else 0,
                request_id=o.request_id,
                request_code=_pr_code(reqs[o.request_id]) if o.request_id in reqs else None,
                expected_date=o.expected_date,
                created_at=o.created_at,
            )
        )
    return out


def _order_out(db: Session, tenant: TenantContext, o: PurchaseOrder) -> OrderOut:
    summary = _order_summaries(db, [o])[0]
    lines = list(
        db.scalars(
            select(PurchaseOrderLine)
            .where(PurchaseOrderLine.order_id == o.id)
            .order_by(PurchaseOrderLine.id)
        )
    )
    items = _items(db, tenant, {ln.item_id for ln in lines}) if lines else {}
    w = db.get(Warehouse, o.warehouse_id)
    moves = list(
        db.scalars(
            select(StockMovement)
            .where(StockMovement.purchase_order_line_id.in_([ln.id for ln in lines]))
            .order_by(StockMovement.created_at.desc())
        )
    )
    whs = dict(
        db.execute(
            select(Warehouse.id, Warehouse.code).where(
                Warehouse.id.in_({m.warehouse_id for m in moves} | {o.warehouse_id})
            )
        ).all()
    )
    users = _names(db, [o.created_by, *(m.created_by for m in moves)])
    return OrderOut(
        **summary.model_dump(),
        warehouse_id=o.warehouse_id,
        warehouse_name=w.name if w else "",
        quote_id=o.quote_id,
        notes=o.notes,
        issued_at=o.issued_at,
        closed_at=o.closed_at,
        close_note=o.close_note,
        created_by_name=users.get(o.created_by, ""),
        lines=[
            OrderLineOut(
                id=ln.id,
                item_id=ln.item_id,
                item_sku=items[ln.item_id].sku,
                item_name=items[ln.item_id].name,
                unit_code=items[ln.item_id].unit_code,
                quantity=ln.quantity,
                unit_price=ln.unit_price,
                line_total=_money(ln.quantity * ln.unit_price),
                received_quantity=ln.received_quantity,
                outstanding=ln.quantity - ln.received_quantity,
            )
            for ln in lines
        ],
        receipts=[
            ReceiptOut(
                movement_id=m.id,
                line_id=m.purchase_order_line_id,
                item_sku=items[m.item_id].sku,
                warehouse_code=whs.get(m.warehouse_id, ""),
                kind=m.kind,
                quantity=m.quantity,
                reference=m.reference,
                created_by_name=users.get(m.created_by, ""),
                created_at=m.created_at,
            )
            for m in moves
        ],
    )


def _replay_order(db: Session, tenant: TenantContext, key: str | None) -> OrderOut | None:
    if key is None:
        return None
    o = db.scalar(
        select(PurchaseOrder).where(
            PurchaseOrder.organization_id == tenant.organization_id,
            PurchaseOrder.idempotency_key == key,
        )
    )
    return _order_out(db, tenant, o) if o else None


def _add_order_lines(
    db: Session,
    tenant: TenantContext,
    o: PurchaseOrder,
    lines: list[tuple[uuid.UUID, Decimal, Decimal, uuid.UUID | None]],
) -> None:
    items = _items(db, tenant, {ln[0] for ln in lines})
    if any(not it.is_active for it in items.values()):
        raise AppError(409, "inactive", "An archived stock item cannot be ordered")
    for item_id, qty, price, req_line in lines:
        db.add(
            PurchaseOrderLine(
                organization_id=tenant.organization_id,
                order_id=o.id,
                item_id=item_id,
                quantity=qty,
                unit_price=price,
                request_line_id=req_line,
            )
        )


def _insert_order(db: Session, o: PurchaseOrder) -> None:
    db.add(o)
    try:
        db.flush()
    except IntegrityError as e:
        if "idempotency" in str(e.orig):
            raise AppError(409, "duplicate_request", "This order was already created") from e
        if "quote_id" in str(e.orig):
            raise AppError(
                409, "quote_ordered", "An order was already raised from this quote"
            ) from e
        raise


@router.get("/orders")
def list_orders(
    tenant: TenantDep,
    db: DbDep,
    status_: Annotated[
        Literal[
            "open",
            "draft",
            "issued",
            "partially_received",
            "received",
            "closed",
            "cancelled",
            "all",
        ],
        Query(alias="status"),
    ] = "all",
) -> list[OrderSummaryOut]:
    stmt = select(PurchaseOrder).where(PurchaseOrder.organization_id == tenant.organization_id)
    if status_ == "open":
        stmt = stmt.where(PurchaseOrder.status.in_(("draft", "issued", "partially_received")))
    elif status_ != "all":
        stmt = stmt.where(PurchaseOrder.status == status_)
    return _order_summaries(
        db, list(db.scalars(stmt.order_by(PurchaseOrder.number.desc()).limit(200)))
    )


@router.post("/orders", status_code=status.HTTP_201_CREATED)
def create_order(body: OrderIn, tenant: BuyerDep, db: DbDep) -> OrderOut:
    if (done := _replay_order(db, tenant, body.idempotency_key)) is not None:
        return done
    s = _supplier(db, tenant, body.supplier_id)
    if s.status != "active":
        raise AppError(409, "inactive", "That supplier is inactive")
    w = _warehouse(db, tenant, body.warehouse_id)
    o = PurchaseOrder(
        organization_id=tenant.organization_id,
        number=_next_number(db, tenant, PurchaseOrder),
        supplier_id=s.id,
        warehouse_id=w.id,
        currency_code=body.currency_code,
        expected_date=body.expected_date,
        notes=body.notes,
        idempotency_key=body.idempotency_key,
        created_by=tenant.user_id,
    )
    _insert_order(db, o)
    _add_order_lines(
        db, tenant, o, [(ln.item_id, ln.quantity, ln.unit_price, None) for ln in body.lines]
    )
    db.flush()
    _audit(
        db, tenant, "procurement.order_created", "purchase_order", o.id,
        number=o.number, supplier=s.name, lines=len(body.lines),
    )  # fmt: skip
    db.commit()
    db.refresh(o)
    return _order_out(db, tenant, o)


@router.post("/quotes/{quote_id}/order", status_code=status.HTTP_201_CREATED)
def order_from_quote(
    quote_id: uuid.UUID, body: OrderFromQuoteIn, tenant: BuyerDep, db: DbDep
) -> OrderOut:
    if (done := _replay_order(db, tenant, body.idempotency_key)) is not None:
        return done
    q = _quote(db, tenant, quote_id)
    r = _request(db, tenant, q.request_id, lock=True)
    if r.status not in ("approved", "ordered"):
        raise AppError(409, "not_approved", "The request must be approved before ordering")
    if q.status != "received" or q.currency_code is None:
        raise AppError(409, "quote_not_received", "Record the supplier's prices first")
    s = _supplier(db, tenant, q.supplier_id)
    if s.status != "active":
        raise AppError(409, "inactive", "That supplier is inactive")
    w = _warehouse(db, tenant, body.warehouse_id)
    priced = list(
        db.execute(
            select(QuoteLine, PurchaseRequestLine)
            .join(PurchaseRequestLine, PurchaseRequestLine.id == QuoteLine.request_line_id)
            .where(QuoteLine.quote_id == q.id)
            .order_by(PurchaseRequestLine.id)
        ).all()
    )
    if not priced:
        raise AppError(409, "quote_not_received", "This quote has no prices")
    o = PurchaseOrder(
        organization_id=tenant.organization_id,
        number=_next_number(db, tenant, PurchaseOrder),
        supplier_id=s.id,
        warehouse_id=w.id,
        request_id=r.id,
        quote_id=q.id,
        currency_code=q.currency_code,
        expected_date=body.expected_date,
        notes=body.notes,
        idempotency_key=body.idempotency_key,
        created_by=tenant.user_id,
    )
    _insert_order(db, o)
    _add_order_lines(
        db, tenant, o, [(rl.item_id, rl.quantity, ql.unit_price, rl.id) for ql, rl in priced]
    )
    if r.status == "approved":
        r.status = "ordered"
    _flush_status(db)
    _audit(
        db, tenant, "procurement.order_created", "purchase_order", o.id,
        number=o.number, supplier=s.name, request=r.number, quote=str(q.id),
    )  # fmt: skip
    db.commit()
    db.refresh(o)
    return _order_out(db, tenant, o)


@router.get("/orders/{order_id}")
def get_order(order_id: uuid.UUID, tenant: TenantDep, db: DbDep) -> OrderOut:
    return _order_out(db, tenant, _order(db, tenant, order_id))


@router.patch("/orders/{order_id}")
def update_order(order_id: uuid.UUID, body: OrderPatch, tenant: BuyerDep, db: DbDep) -> OrderOut:
    o = _order(db, tenant, order_id, lock=True)
    if o.status != "draft":
        raise AppError(409, "not_draft", "Only a draft order can be changed")
    changed = body.model_fields_set
    if "warehouse_id" in changed:
        if body.warehouse_id is None:
            raise AppError(422, "invalid_value", "choose a warehouse")
        o.warehouse_id = _warehouse(db, tenant, body.warehouse_id).id
    for f in ("expected_date", "notes"):
        if f in changed:
            setattr(o, f, getattr(body, f))
    if "lines" in changed:
        if body.lines is None:
            raise AppError(422, "invalid_value", "an order needs at least one line")
        if o.quote_id is not None:
            raise AppError(
                409, "quote_order", "Lines of an order raised from a quote follow the quote"
            )
        for old in db.scalars(select(PurchaseOrderLine).where(PurchaseOrderLine.order_id == o.id)):
            db.delete(old)
        db.flush()
        _add_order_lines(
            db, tenant, o, [(ln.item_id, ln.quantity, ln.unit_price, None) for ln in body.lines]
        )
    db.flush()
    _audit(db, tenant, "procurement.order_updated", "purchase_order", o.id, fields=sorted(changed))
    db.commit()
    db.refresh(o)
    return _order_out(db, tenant, o)


@router.post("/orders/{order_id}/issue")
def issue_order(order_id: uuid.UUID, tenant: BuyerDep, db: DbDep) -> OrderOut:
    o = _order(db, tenant, order_id, lock=True)
    if o.status != "draft":
        raise AppError(409, "not_draft", "Only a draft order can be issued")
    o.status = "issued"
    o.issued_at = datetime.now(UTC)
    _flush_status(db)
    _audit(db, tenant, "procurement.order_issued", "purchase_order", o.id, number=o.number)
    db.commit()
    db.refresh(o)
    return _order_out(db, tenant, o)


@router.post("/orders/{order_id}/cancel")
def cancel_order(order_id: uuid.UUID, body: CloseIn, tenant: BuyerDep, db: DbDep) -> OrderOut:
    o = _order(db, tenant, order_id, lock=True)
    if o.status not in ("draft", "issued"):
        raise AppError(
            409, "invalid_status", "Stock was received on this order; close it short instead"
        )
    o.status = "cancelled"
    o.closed_at = datetime.now(UTC)
    o.close_note = body.note.strip()
    _flush_status(db)
    _audit(db, tenant, "procurement.order_cancelled", "purchase_order", o.id, number=o.number)
    db.commit()
    db.refresh(o)
    return _order_out(db, tenant, o)


@router.post("/orders/{order_id}/close")
def close_order(order_id: uuid.UUID, body: CloseIn, tenant: BuyerDep, db: DbDep) -> OrderOut:
    o = _order(db, tenant, order_id, lock=True)
    if o.status != "partially_received":
        raise AppError(409, "invalid_status", "Only a partly received order can be closed short")
    o.status = "closed"
    o.closed_at = datetime.now(UTC)
    o.close_note = body.note.strip()
    _flush_status(db)
    _audit(db, tenant, "procurement.order_closed", "purchase_order", o.id, number=o.number)
    db.commit()
    db.refresh(o)
    return _order_out(db, tenant, o)


@router.post("/orders/{order_id}/receive", status_code=status.HTTP_201_CREATED)
def receive_order(order_id: uuid.UUID, body: ReceiveIn, tenant: ReceiverDep, db: DbDep) -> OrderOut:
    o = _order(db, tenant, order_id, lock=True)
    key = body.idempotency_key
    if key is not None and db.scalar(
        select(StockMovement.id).where(
            StockMovement.organization_id == tenant.organization_id,
            StockMovement.idempotency_key == key,
        )
    ):
        return _order_out(db, tenant, o)
    if o.status not in ("issued", "partially_received"):
        raise AppError(409, "order_not_open", "Issue the order before receiving against it")
    w = _warehouse(db, tenant, body.warehouse_id or o.warehouse_id)
    lines = {
        ln.id: ln
        for ln in db.scalars(select(PurchaseOrderLine).where(PurchaseOrderLine.order_id == o.id))
    }
    rows = []
    for n, rl in enumerate(body.lines):
        ln = lines.get(rl.line_id)
        if ln is None:
            raise AppError(422, "line_not_found", "A received line is not on this order")
        if rl.quantity > ln.quantity - ln.received_quantity:
            raise AppError(
                409,
                "over_receipt",
                "That is more than is still outstanding on the order",
                details={
                    "line_id": str(ln.id),
                    "outstanding": str(ln.quantity - ln.received_quantity),
                },
            )
        rows.append(
            StockMovement(
                organization_id=tenant.organization_id,
                warehouse_id=w.id,
                item_id=ln.item_id,
                kind="receipt",
                quantity=rl.quantity,
                unit_cost=ln.unit_price,
                currency_code=o.currency_code,
                reference=(body.reference or _po_code(o.number))[:120],
                note=body.note.strip() if body.note else None,
                purchase_order_line_id=ln.id,
                idempotency_key=None if key is None else (key if n == 0 else f"{key}:{n}"),
                created_by=tenant.user_id,
            )
        )
    post_movements(db, rows)
    _audit(
        db, tenant, "procurement.order_received", "purchase_order", o.id,
        number=o.number, warehouse=w.code, lines=len(rows),
    )  # fmt: skip
    db.commit()
    db.expire_all()
    return _order_out(db, tenant, _order(db, tenant, order_id))
