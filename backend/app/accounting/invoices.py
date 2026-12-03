"""Sales invoices (Phase 9.2, Basic accounting).

A draft can be written by owners, admins and sales staff, and changed or deleted freely. Owners
and admins issue it: it gets the next INV number for its financial year, is frozen and posted to
the ledger. Issued invoices are only ever cancelled (reversal), and only while nothing has been
received against them. Registered businesses issue tax invoices; composition and unregistered
businesses issue bills of supply, which carry no GST.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.accounting import gst, ledger, posting, tiers
from app.accounting.gst_returns import sales_locked
from app.api.errors import AppError
from app.api.schemas import StrictIn
from app.audit import record
from app.auth.deps import DbDep
from app.boms import service as bom_svc
from app.db.models import (
    AccountingSettings,
    BomHeader,
    Customer,
    Project,
    ProjectRevision,
    SalesInvoice,
    SalesInvoiceLine,
    Site,
)
from app.storage.router import BlobStoreDep
from app.tenancy.context import TenantContext, require_role

router = APIRouter(prefix="/api/v1/accounting/invoices", tags=["accounting"])

DRAFTERS = ("owner", "admin", "sales")
DraftDep = Annotated[TenantContext, Depends(require_role(*DRAFTERS))]
IssueDep = Annotated[TenantContext, Depends(require_role("owner", "admin"))]
StateCode = Annotated[str, Field(pattern=r"^[0-9]{2}$")]
Hsn = Annotated[str, Field(pattern=r"^[0-9]{4,8}$")]


class LineIn(StrictIn):
    description: str = Field(min_length=1, max_length=500)
    hsn_sac: Hsn | None = None
    quantity: Decimal = Field(gt=0, max_digits=15, decimal_places=3)
    unit_code: str = Field(default="nos", pattern=r"^[a-z]{1,10}$")
    unit_price: Decimal = Field(ge=0, max_digits=16, decimal_places=2)
    discount_percent: Decimal = Field(default=Decimal(0), ge=0, le=100, decimal_places=2)
    gst_rate: Decimal = Field(ge=0, le=40, decimal_places=2)
    account_id: uuid.UUID | None = None


class InvoiceIn(StrictIn):
    customer_id: uuid.UUID
    project_id: uuid.UUID | None = None
    invoice_date: date
    due_date: date | None = None
    place_of_supply: StateCode | None = None
    billing_address: str | None = Field(default=None, max_length=500)
    notes: str | None = Field(default=None, max_length=2000)
    lines: list[LineIn] = Field(min_length=1, max_length=200)
    # Export invoices only: prices are in this currency, converted at exchange_rate.
    currency_code: str = Field(default="INR", pattern=r"^[A-Z]{3}$")
    exchange_rate: Decimal | None = Field(default=None, gt=0, max_digits=14, decimal_places=6)
    export_lut: str | None = Field(default=None, max_length=40)


class FromBomIn(StrictIn):
    bom_id: uuid.UUID
    invoice_date: date
    due_date: date | None = None
    percent: Decimal = Field(default=Decimal(100), gt=0, le=100, decimal_places=2)
    place_of_supply: StateCode | None = None
    notes: str | None = Field(default=None, max_length=2000)


class CancelIn(StrictIn):
    reason: str = Field(min_length=3, max_length=300)
    cancel_date: date | None = None


class LineOut(BaseModel):
    line_no: int
    description: str
    hsn_sac: str | None
    quantity: Decimal
    unit_code: str
    unit_price: Decimal
    discount_percent: Decimal
    taxable_value: Decimal
    gst_rate: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    foreign_unit_price: Decimal | None = None
    account_id: uuid.UUID


class InvoiceOut(BaseModel):
    id: uuid.UUID
    number: str | None
    status: str
    kind: str
    customer_id: uuid.UUID
    customer_name: str
    customer_gstin: str | None
    billing_address: str | None
    project_id: uuid.UUID | None
    bom_id: uuid.UUID | None
    invoice_date: date
    due_date: date | None
    place_of_supply: str
    supply_type: str
    subtotal: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    round_off: Decimal
    total: Decimal
    paid: Decimal
    credited: Decimal
    balance: Decimal
    payment_status: str  # draft, unpaid, part_paid, paid, overdue, cancelled
    notes: str | None
    journal_entry_id: uuid.UUID | None
    cancel_reason: str | None
    issued_at: datetime | None
    cancelled_at: datetime | None
    created_at: datetime
    currency_code: str = "INR"
    exchange_rate: Decimal | None = None
    foreign_total: Decimal | None = None
    foreign_balance: Decimal | None = None
    export_lut: str | None = None
    lines: list[LineOut] | None = None


def payment_status(inv: SalesInvoice, paid: Decimal, today: date | None = None) -> str:
    if inv.status != "issued":
        return inv.status
    if paid >= inv.total:
        return "paid"
    due = inv.due_date or inv.invoice_date
    if due < (today or date.today()):
        return "overdue"
    return "part_paid" if paid > 0 else "unpaid"


def invoice_out(db: Session, inv: SalesInvoice, *, with_lines: bool) -> InvoiceOut:
    live = inv.status == "issued"
    paid = posting.received(db, invoice_id=inv.id) if live else Decimal(0)
    credit = posting.credited(db, invoice_id=inv.id) if live else Decimal(0)
    out = InvoiceOut(
        **{f: getattr(inv, f) for f in InvoiceOut.model_fields if hasattr(inv, f)},
        paid=paid,
        credited=credit,
        balance=inv.total - paid - credit if live else Decimal(0),
        payment_status=payment_status(inv, paid + credit),
    )
    if inv.currency_code != "INR" and inv.foreign_total is not None:
        out.foreign_balance = (
            inv.foreign_total - posting.foreign_received(db, inv.id) if live else Decimal(0)
        )
    if with_lines:
        out.lines = [LineOut.model_validate(ln, from_attributes=True) for ln in _lines(db, inv.id)]
    return out


def _lines(db: Session, invoice_id: uuid.UUID) -> list[SalesInvoiceLine]:
    return list(
        db.scalars(
            select(SalesInvoiceLine)
            .where(SalesInvoiceLine.invoice_id == invoice_id)
            .order_by(SalesInvoiceLine.line_no)
        )
    )


def _invoice(
    db: Session, org: uuid.UUID, invoice_id: uuid.UUID, *, lock: bool = False
) -> SalesInvoice:
    q = select(SalesInvoice).where(
        SalesInvoice.id == invoice_id, SalesInvoice.organization_id == org
    )
    if lock:
        q = q.with_for_update()
    inv = db.scalars(q).first()
    if inv is None:
        raise AppError(404, "invoice_not_found", "Invoice not found")
    return inv


def _customer(db: Session, org: uuid.UUID, customer_id: uuid.UUID) -> Customer:
    c = db.scalars(
        select(Customer).where(Customer.id == customer_id, Customer.organization_id == org)
    ).first()
    if c is None:
        raise AppError(422, "customer_not_found", "Customer not found")
    return c


def _project(db: Session, org: uuid.UUID, project_id: uuid.UUID) -> Project:
    p = db.scalars(
        select(Project).where(Project.id == project_id, Project.organization_id == org)
    ).first()
    if p is None:
        raise AppError(422, "project_not_found", "Project not found")
    return p


def _address(*parts: str | None) -> str | None:
    s = ", ".join(p.strip() for p in parts if p and p.strip())
    return s[:500] or None


def _place(s: AccountingSettings, c: Customer, site: Site | None, explicit: str | None) -> str:
    """Explicit choice, else the customer's GSTIN state, else the installation site's state,
    else the customer's state, else the company's own state."""
    if explicit:
        if explicit not in gst.STATE_NAMES and explicit != "97":
            raise AppError(422, "invalid_state", "Unknown place of supply")
        return explicit
    return (
        gst.state_from(c.gstin, None)
        or (gst.state_from(None, site.region) if site else None)
        or gst.state_from(None, c.region)
        or s.gst_state_code
    )


def _fill(
    db: Session,
    inv: SalesInvoice,
    s: AccountingSettings,
    lines: list[LineIn],
) -> list[SalesInvoiceLine]:
    """Work out kind, supply type, line taxes and totals; replace the draft's lines."""
    org = inv.organization_id
    inv.kind = "tax_invoice" if s.gst_registration == "regular" else "bill_of_supply"
    inv.supply_type = gst.supply_type(s.gst_state_code, inv.place_of_supply)
    sales = ledger.system_account(db, org, "sales").id
    rows: list[SalesInvoiceLine] = []
    taxes = []
    foreign = Decimal(0)
    for i, ln in enumerate(lines, start=1):
        rate = gst.check_rate(ln.gst_rate)
        if inv.kind == "bill_of_supply" and rate:
            raise AppError(
                422,
                "no_gst_on_bill_of_supply",
                "Your business is not registered for regular GST, so invoices carry no GST",
            )
        acct = ln.account_id or sales
        if ln.account_id:
            posting.check_account(db, org, acct, types=("income",), label="income account")
        price = ln.unit_price
        if inv.exchange_rate is not None:
            price = gst.money(ln.unit_price * inv.exchange_rate)
            foreign += ln.quantity * ln.unit_price * (100 - ln.discount_percent) / 100
        taxable = gst.money(ln.quantity * price * (100 - ln.discount_percent) / 100)
        t = gst.line_tax(taxable, rate, inv.supply_type)
        if inv.exchange_rate is not None:
            foreign += t.tax / inv.exchange_rate
        taxes.append(t)
        rows.append(
            SalesInvoiceLine(
                organization_id=org,
                line_no=i,
                description=ln.description,
                hsn_sac=ln.hsn_sac,
                quantity=ln.quantity,
                unit_code=ln.unit_code,
                unit_price=price,
                foreign_unit_price=ln.unit_price if inv.exchange_rate is not None else None,
                discount_percent=ln.discount_percent,
                taxable_value=t.taxable,
                gst_rate=rate,
                cgst=t.cgst,
                sgst=t.sgst,
                igst=t.igst,
                account_id=acct,
            )
        )
    # Foreign-currency invoices are not rounded to the rupee: the customer pays the foreign total.
    tot = gst.totals(taxes, round_to_rupee=inv.exchange_rate is None)
    inv.foreign_total = gst.money(foreign) if inv.exchange_rate is not None else None
    inv.subtotal, inv.cgst, inv.sgst, inv.igst = tot.subtotal, tot.cgst, tot.sgst, tot.igst
    inv.round_off, inv.total = tot.round_off, tot.total
    return rows


def _save_draft(db: Session, inv: SalesInvoice, body: InvoiceIn, s: AccountingSettings) -> None:
    org = inv.organization_id
    c = _customer(db, org, body.customer_id)
    site = None
    if body.project_id is not None:
        p = _project(db, org, body.project_id)
        if p.customer_id is not None and p.customer_id != c.id:
            raise AppError(422, "project_customer", "The project belongs to another customer")
        site = db.get(Site, p.site_id) if p.site_id else None
    if body.due_date is not None and body.due_date < body.invoice_date:
        raise AppError(422, "due_before_invoice", "The due date is before the invoice date")
    inv.customer_id = c.id
    inv.customer_name = c.name[:200]
    inv.customer_gstin = gst.valid_gstin(c.gstin)
    inv.billing_address = body.billing_address or _address(
        c.address_line1, c.address_line2, c.city, c.region, c.postal_code
    )
    inv.project_id = body.project_id
    inv.invoice_date = body.invoice_date
    inv.due_date = body.due_date
    inv.notes = body.notes
    pos = body.place_of_supply
    if body.currency_code == "INR":
        if body.exchange_rate is not None:
            raise AppError(422, "rate_for_inr", "An exchange rate is only for a foreign currency")
        inv.currency_code, inv.exchange_rate, inv.export_lut = "INR", None, None
    else:
        if body.exchange_rate is None:
            raise AppError(422, "exchange_rate_required", "Give the exchange rate in rupees")
        if body.place_of_supply not in (None, "97"):
            raise AppError(
                422, "foreign_currency_export_only", "Foreign currency is only for exports"
            )
        pos = "97"
        inv.currency_code, inv.exchange_rate = body.currency_code, body.exchange_rate
        inv.export_lut = body.export_lut
    inv.place_of_supply = _place(s, c, site, pos)
    rows = _fill(db, inv, s, body.lines)
    if inv.id is None:
        db.add(inv)
    db.flush()
    db.execute(delete(SalesInvoiceLine).where(SalesInvoiceLine.invoice_id == inv.id))
    for r in rows:
        r.invoice_id = inv.id
    db.add_all(rows)
    db.flush()


def _audit(db: Session, t: TenantContext, action: str, inv: SalesInvoice, **m: object) -> None:
    record(
        db,
        action=action,
        resource_type="sales_invoice",
        resource_id=inv.id,
        organization_id=t.organization_id,
        actor_user_id=t.user_id,
        metadata={"number": inv.number, **m},
    )


@router.post("", status_code=status.HTTP_201_CREATED)
def create_invoice(body: InvoiceIn, tenant: DraftDep, db: DbDep) -> InvoiceOut:
    org = tenant.organization_id
    tiers.require(db, org, "invoices")
    s = ledger.settings_of(db, org)
    inv = SalesInvoice(organization_id=org, status="draft", created_by=tenant.user_id)
    _save_draft(db, inv, body, s)
    _audit(db, tenant, "accounting.invoice_drafted", inv)
    db.commit()
    db.refresh(inv)
    return invoice_out(db, inv, with_lines=True)


@router.post("/from-bom", status_code=status.HTTP_201_CREATED)
def invoice_from_bom(body: FromBomIn, tenant: DraftDep, db: DbDep) -> InvoiceOut:
    """Draft an invoice from a released BOM at its frozen prices and GST rates. `percent` makes
    a milestone invoice (for example 30% on order, 60% on delivery, 10% on commissioning)."""
    org = tenant.organization_id
    tiers.require(db, org, "invoices")
    s = ledger.settings_of(db, org)
    bom = db.scalars(
        select(BomHeader).where(BomHeader.id == body.bom_id, BomHeader.organization_id == org)
    ).first()
    if bom is None:
        raise AppError(422, "bom_not_found", "BOM not found")
    if bom.status != "released":
        raise AppError(409, "bom_not_released", "Only a released BOM can be invoiced")
    if bom.currency_code != s.base_currency:
        raise AppError(
            409,
            "bom_currency",
            f"The BOM is in {bom.currency_code}; invoices are in {s.base_currency}",
        )
    rev = db.get(ProjectRevision, bom.project_revision_id)
    assert rev is not None  # noqa: S101 - foreign key
    p = db.get(Project, rev.project_id)
    assert p is not None  # noqa: S101 - foreign key
    if p.customer_id is None:
        raise AppError(409, "project_without_customer", "Add a customer to the project first")
    share = body.percent / 100
    suffix = (
        "" if body.percent == 100 else f" ({body.percent.normalize():f}% of BOM {bom.bom_number})"
    )
    lines = []
    for v in bom_svc.load_lines(db, bom):
        pr = bom_svc.line_price(bom, v)
        assert pr is not None and v.snapshot is not None  # noqa: S101 - released BOMs are priced
        rate = v.snapshot.tax_rate_percent or Decimal(0)
        lines.append(
            LineIn(
                description=(v.line.description_snapshot + suffix)[:500],
                hsn_sac=v.line.hsn_code_snapshot
                if v.line.hsn_code_snapshot and v.line.hsn_code_snapshot.isdigit()
                else None,
                quantity=v.line.quantity.quantize(Decimal("0.001")),
                unit_code=v.line.unit_code if v.line.unit_code.isalpha() else "nos",
                unit_price=gst.money(pr.unit_net * share),
                gst_rate=rate.quantize(Decimal("0.01"))
                if s.gst_registration == "regular"
                else Decimal(0),
            )
        )
    if not lines:
        raise AppError(409, "bom_empty", "The BOM has no lines")
    inv = SalesInvoice(
        organization_id=org, status="draft", created_by=tenant.user_id, bom_id=bom.id
    )
    _save_draft(
        db,
        inv,
        InvoiceIn(
            customer_id=p.customer_id,
            project_id=p.id,
            invoice_date=body.invoice_date,
            due_date=body.due_date,
            place_of_supply=body.place_of_supply,
            notes=body.notes,
            lines=lines,
        ),
        s,
    )
    _audit(db, tenant, "accounting.invoice_drafted", inv, bom=str(bom.id))
    db.commit()
    db.refresh(inv)
    return invoice_out(db, inv, with_lines=True)


@router.put("/{invoice_id}")
def update_draft(invoice_id: uuid.UUID, body: InvoiceIn, tenant: DraftDep, db: DbDep) -> InvoiceOut:
    org = tenant.organization_id
    tiers.require(db, org, "invoices")
    s = ledger.settings_of(db, org)
    inv = _invoice(db, org, invoice_id, lock=True)
    if inv.status != "draft":
        raise AppError(409, "invoice_not_draft", "Only a draft can be changed")
    _save_draft(db, inv, body, s)
    db.commit()
    db.refresh(inv)
    return invoice_out(db, inv, with_lines=True)


@router.delete("/{invoice_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_draft(invoice_id: uuid.UUID, tenant: DraftDep, db: DbDep) -> Response:
    org = tenant.organization_id
    tiers.require(db, org, "invoices")
    inv = _invoice(db, org, invoice_id, lock=True)
    if inv.status != "draft":
        raise AppError(409, "invoice_not_draft", "An issued invoice is cancelled, not deleted")
    db.delete(inv)
    db.commit()
    return Response(status_code=204)


@router.post("/{invoice_id}/issue")
def issue_invoice(invoice_id: uuid.UUID, tenant: IssueDep, db: DbDep) -> InvoiceOut:
    org = tenant.organization_id
    tiers.require(db, org, "invoices")
    s = ledger.settings_of(db, org)
    inv = _invoice(db, org, invoice_id, lock=True)
    if inv.status != "draft":
        raise AppError(409, "invoice_not_draft", "This invoice is already issued")
    sales_locked(db, org, inv.invoice_date)
    # Recompute with today's settings: the GST registration or state may have changed.
    old = _lines(db, inv.id)
    body = [
        LineIn(
            description=ln.description,
            hsn_sac=ln.hsn_sac,
            quantity=ln.quantity,
            unit_code=ln.unit_code,
            unit_price=ln.foreign_unit_price
            if inv.exchange_rate is not None and ln.foreign_unit_price is not None
            else ln.unit_price,
            discount_percent=ln.discount_percent,
            gst_rate=ln.gst_rate,
            account_id=ln.account_id,
        )
        for ln in old
    ]
    rows = _fill(db, inv, s, body)
    if inv.total <= 0:
        raise AppError(422, "invoice_zero", "An invoice must be for more than zero")
    if inv.kind == "tax_invoice" and any(r.hsn_sac is None for r in rows):
        raise AppError(422, "hsn_required", "Every line of a tax invoice needs its HSN or SAC code")
    db.execute(delete(SalesInvoiceLine).where(SalesInvoiceLine.invoice_id == inv.id))
    for r in rows:
        r.invoice_id = inv.id
    db.add_all(rows)
    db.flush()
    number = ledger.next_number(db, org, "INV", inv.invoice_date)
    entry = posting.post_invoice(db, inv, rows, tenant.user_id, number)
    inv.number = number
    inv.journal_entry_id = entry.id
    inv.status = "issued"
    inv.issued_at = posting.now()
    db.flush()
    _audit(db, tenant, "accounting.invoice_issued", inv, total=str(inv.total))
    db.commit()
    db.refresh(inv)
    return invoice_out(db, inv, with_lines=True)


@router.post("/{invoice_id}/cancel")
def cancel_invoice(
    invoice_id: uuid.UUID, body: CancelIn, tenant: IssueDep, db: DbDep
) -> InvoiceOut:
    org = tenant.organization_id
    tiers.require(db, org, "invoices")
    inv = _invoice(db, org, invoice_id, lock=True)
    if inv.status != "issued":
        raise AppError(409, "invoice_not_issued", "Only an issued invoice can be cancelled")
    sales_locked(db, org, inv.invoice_date)
    sales_locked(db, org, body.cancel_date or date.today())
    if posting.received(db, invoice_id=inv.id) > 0:
        raise AppError(
            409, "invoice_has_receipts", "Cancel the receipts against this invoice first"
        )
    if posting.has_notes(db, invoice_id=inv.id):
        raise AppError(
            409, "invoice_has_notes", "Cancel the credit notes against this invoice first"
        )
    assert inv.journal_entry_id is not None  # noqa: S101 - issued invoices are posted
    rev = posting.reverse_document(
        db, org, inv.journal_entry_id, body.cancel_date or date.today(), tenant.user_id,
        f"invoice {inv.number}",
    )  # fmt: skip
    inv.status = "cancelled"
    inv.cancel_journal_entry_id = rev.id
    inv.cancel_reason = body.reason
    inv.cancelled_at = posting.now()
    db.flush()
    _audit(db, tenant, "accounting.invoice_cancelled", inv)
    db.commit()
    db.refresh(inv)
    return invoice_out(db, inv, with_lines=True)


@router.get("")
def list_invoices(
    tenant: DraftDep,
    db: DbDep,
    status_: Annotated[
        Literal["draft", "issued", "cancelled"] | None, Query(alias="status")
    ] = None,
    customer_id: uuid.UUID | None = None,
    project_id: uuid.UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> list[InvoiceOut]:
    org = tenant.organization_id
    tiers.require(db, org, "invoices")
    q = select(SalesInvoice).where(SalesInvoice.organization_id == org)
    if status_:
        q = q.where(SalesInvoice.status == status_)
    if customer_id:
        q = q.where(SalesInvoice.customer_id == customer_id)
    if project_id:
        q = q.where(SalesInvoice.project_id == project_id)
    if date_from:
        q = q.where(SalesInvoice.invoice_date >= date_from)
    if date_to:
        q = q.where(SalesInvoice.invoice_date <= date_to)
    q = q.order_by(SalesInvoice.invoice_date.desc(), SalesInvoice.created_at.desc())
    return [invoice_out(db, i, with_lines=False) for i in db.scalars(q.limit(limit).offset(offset))]


@router.get("/{invoice_id}")
def get_invoice(invoice_id: uuid.UUID, tenant: DraftDep, db: DbDep) -> InvoiceOut:
    tiers.require(db, tenant.organization_id, "invoices")
    return invoice_out(db, _invoice(db, tenant.organization_id, invoice_id), with_lines=True)


@router.get("/{invoice_id}/pdf")
def invoice_pdf(
    invoice_id: uuid.UUID, tenant: DraftDep, db: DbDep, store: BlobStoreDep
) -> Response:
    """Rendered from the invoice's own stored values, so an issued invoice always prints the
    same. Drafts print with a DRAFT mark."""
    from app.accounting.pdf import render_invoice
    from app.documents.data import brand_for
    from app.documents.router import _logo

    org = tenant.organization_id
    tiers.require(db, org, "invoices")
    inv = _invoice(db, org, invoice_id)
    brand = brand_for(db, org, _logo(db, store, org))
    content = render_invoice(inv, _lines(db, inv.id), ledger.settings_of(db, org), brand)
    name = (inv.number or f"draft-{str(inv.id)[:8]}").replace("/", "-")
    return Response(
        content=content,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{name}.pdf"',
            "Cache-Control": "no-store",
        },
    )
