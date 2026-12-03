"""GSTR-2B import, matching with supplier bills, and IMS actions (Phase 9.4b, Advanced).

The company downloads its GSTR-2B JSON from the GST portal and uploads it here. Every supplier
document in it (B2B invoices, credit and debit notes) is stored and matched to a supplier bill
by supplier GSTIN and invoice number (compared without spaces, slashes, dashes or case).

  matched           found, and taxable value and tax agree within Rs 1
  mismatch          found, but the amounts differ
  missing_in_books  in GSTR-2B but no bill recorded: record the bill or reject it in IMS
  missing_in_2b     a bill with input credit claimed whose supplier has not reported it yet

IMS (Invoice Management System) actions are recorded here per document (accept, reject, keep
pending) so the team can take them on the portal; taking them on the portal directly needs a
GST Suvidha Provider.
"""

from __future__ import annotations

import re
import uuid
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Body, Depends, Path
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.accounting import gst, gstr, ledger, tiers
from app.api.errors import AppError
from app.api.schemas import StrictIn
from app.audit import record
from app.auth.deps import DbDep
from app.db.models import Gstr2bDocument, SupplierBill, SupplierBillLine
from app.tenancy.context import TenantContext, require_role

router = APIRouter(prefix="/api/v1/accounting/gst/gstr2b", tags=["accounting"])

BookDep = Annotated[TenantContext, Depends(require_role("owner", "admin"))]
ZERO = Decimal("0.00")
TOLERANCE = Decimal("1.00")
MAX_DOCS = 20_000


def norm(num: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", num.upper())


def _d(v: Any) -> Decimal:
    try:
        return gst.money(Decimal(str(v or 0)))
    except InvalidOperation as e:
        raise AppError(422, "invalid_gstr2b", f"Not a number in the file: {v!r}") from e


def _date(v: Any) -> date:
    try:
        return datetime.strptime(str(v), "%d-%m-%Y").date()
    except ValueError as e:
        raise AppError(422, "invalid_gstr2b", f"Not a date in the file: {v!r}") from e


def parse(payload: dict[str, Any], period: str) -> list[dict[str, Any]]:
    """Supplier documents from a GSTR-2B JSON as the portal gives it (with or without the outer
    `data` object)."""
    data = payload.get("data", payload)
    if not isinstance(data, dict):
        raise AppError(422, "invalid_gstr2b", "This does not look like a GSTR-2B file")
    rtn = str(data.get("rtnprd") or period)
    if rtn != period:
        raise AppError(422, "gstr2b_period", f"The file is for {rtn}, not {period}")
    docdata = data.get("docdata") or {}
    out: list[dict[str, Any]] = []

    def items(d: dict[str, Any]) -> tuple[Decimal, Decimal, Decimal, Decimal]:
        its = d.get("items") or []
        if its:
            return (
                sum((_d(i.get("txval")) for i in its), ZERO),
                sum((_d(i.get("igst")) for i in its), ZERO),
                sum((_d(i.get("cgst")) for i in its), ZERO),
                sum((_d(i.get("sgst")) for i in its), ZERO),
            )
        return _d(d.get("txval")), _d(d.get("igst")), _d(d.get("cgst")), _d(d.get("sgst"))

    for sec, key, numk in (("b2b", "inv", "inum"), ("cdnr", "nt", "ntnum")):
        for sup in docdata.get(sec) or []:
            gstin = gst.valid_gstin(str(sup.get("ctin", "")).upper())
            if gstin is None:
                raise AppError(422, "invalid_gstr2b", f"Bad supplier GSTIN {sup.get('ctin')!r}")
            for d in sup.get(key) or []:
                tx, ig, cg, sg = items(d)
                typ = "invoice" if sec == "b2b" else (
                    "credit_note" if str(d.get("typ", "C")).upper() == "C" else "debit_note"
                )  # fmt: skip
                num = str(d.get(numk) or "").strip()[:40]
                if not num:
                    raise AppError(422, "invalid_gstr2b", "A document has no number")
                out.append({
                    "supplier_gstin": gstin, "supplier_name": (sup.get("trdnm") or None),
                    "doc_type": typ, "doc_number": num, "doc_date": _date(d.get("dt")),
                    "taxable": tx, "igst": ig, "cgst": cg, "sgst": sg,
                    "total": _d(d.get("val")) or tx + ig + cg + sg,
                    "itc_available": str(d.get("itcavl", "Y")).upper() != "N",
                    "reverse_charge": str(d.get("rev", "N")).upper() == "Y",
                })  # fmt: skip
                if len(out) > MAX_DOCS:
                    raise AppError(413, "gstr2b_too_large", "Too many documents in one file")
    return out


def _bill_totals(db: Session, bill: SupplierBill) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    tx = ZERO
    for ln in db.scalars(select(SupplierBillLine).where(SupplierBillLine.bill_id == bill.id)):
        if ln.gst_rate:
            tx += ln.taxable_value
    return tx, bill.igst, bill.cgst, bill.sgst


def _match(db: Session, org: uuid.UUID, doc: Gstr2bDocument) -> None:
    if doc.doc_type != "invoice":
        doc.bill_id = None
        return
    want = norm(doc.doc_number)
    for b in db.scalars(
        select(SupplierBill).where(
            SupplierBill.organization_id == org,
            SupplierBill.supplier_gstin == doc.supplier_gstin,
            SupplierBill.status == "posted",
        )
    ):
        if norm(b.supplier_invoice_number) == want:
            doc.bill_id = b.id
            return
    doc.bill_id = None


class DocOut(BaseModel):
    id: uuid.UUID
    supplier_gstin: str
    supplier_name: str | None
    doc_type: str
    doc_number: str
    doc_date: date
    taxable: Decimal
    igst: Decimal
    cgst: Decimal
    sgst: Decimal
    total: Decimal
    itc_available: bool
    reverse_charge: bool
    ims_action: str
    ims_reason: str | None
    bill_id: uuid.UUID | None
    bill_number: str | None = None
    status: str  # matched, mismatch, missing_in_books, note
    differences: dict[str, Decimal] = Field(default_factory=dict)


class BookOnly(BaseModel):
    bill_id: uuid.UUID
    number: str
    supplier_name: str
    supplier_gstin: str | None
    supplier_invoice_number: str
    bill_date: date
    igst: Decimal
    cgst: Decimal
    sgst: Decimal


class Heads(BaseModel):
    igst: Decimal = ZERO
    cgst: Decimal = ZERO
    sgst: Decimal = ZERO


class Reconciliation(BaseModel):
    period: str
    imported: bool
    documents: list[DocOut]
    missing_in_2b: list[BookOnly]
    counts: dict[str, int]
    itc_2b: Heads  # available in 2B and not rejected (pending counts as accepted)
    itc_books: Heads  # claimed on bills dated in the period


def reconcile(db: Session, org: uuid.UUID, period: str) -> Reconciliation:
    s = ledger.settings_of(db, org)
    p = gstr.period_of(s, period, quarterly=False)
    docs = list(
        db.scalars(
            select(Gstr2bDocument)
            .where(Gstr2bDocument.organization_id == org, Gstr2bDocument.period == period)
            .order_by(Gstr2bDocument.supplier_gstin, Gstr2bDocument.doc_date)
        )
    )
    out: list[DocOut] = []
    seen: set[uuid.UUID] = set()
    itc_2b = Heads()
    for d in docs:
        row = DocOut(
            **{f: getattr(d, f) for f in DocOut.model_fields if hasattr(d, f)}, status="note"
        )
        if d.doc_type == "invoice":
            if d.bill_id is None:
                row.status = "missing_in_books"
            else:
                b = db.get(SupplierBill, d.bill_id)
                assert b is not None  # noqa: S101 - composite FK
                seen.add(b.id)
                row.bill_number = b.number
                tx, ig, cg, sg = _bill_totals(db, b)
                diff = {
                    k: v
                    for k, v in (("taxable", d.taxable - tx), ("igst", d.igst - ig),
                                 ("cgst", d.cgst - cg), ("sgst", d.sgst - sg))
                    if abs(v) > TOLERANCE
                }  # fmt: skip
                row.status = "mismatch" if diff else "matched"
                row.differences = diff
        if d.itc_available and d.ims_action != "rejected" and not d.reverse_charge:
            sign = -1 if d.doc_type == "credit_note" else 1
            itc_2b.igst += sign * d.igst
            itc_2b.cgst += sign * d.cgst
            itc_2b.sgst += sign * d.sgst
        out.append(row)
    books = Heads()
    missing = []
    for b in db.scalars(
        select(SupplierBill)
        .where(
            SupplierBill.organization_id == org,
            SupplierBill.status == "posted",
            SupplierBill.itc_claimed,
            SupplierBill.bill_date.between(p.start, p.end),
        )
        .order_by(SupplierBill.bill_date)
    ):
        books.igst += b.igst
        books.cgst += b.cgst
        books.sgst += b.sgst
        if b.id not in seen:
            missing.append(BookOnly(
                bill_id=b.id, number=b.number, supplier_name=b.supplier_name,
                supplier_gstin=b.supplier_gstin, supplier_invoice_number=b.supplier_invoice_number,
                bill_date=b.bill_date, igst=b.igst, cgst=b.cgst, sgst=b.sgst,
            ))  # fmt: skip
    counts: dict[str, int] = {}
    for r in out:
        counts[r.status] = counts.get(r.status, 0) + 1
    counts["missing_in_2b"] = len(missing)
    return Reconciliation(period=period, imported=bool(docs), documents=out,
                          missing_in_2b=missing, counts=counts, itc_2b=itc_2b,
                          itc_books=books)  # fmt: skip


def _audit(db: Session, t: TenantContext, what: str, **m: object) -> None:
    record(
        db, action=what, resource_type="gstr2b", resource_id=None,
        organization_id=t.organization_id, actor_user_id=t.user_id, metadata=dict(m),
    )  # fmt: skip


@router.post("/{period}/import")
def import_2b(
    period: Annotated[str, Path(pattern=r"^[0-9]{6}$")],
    tenant: BookDep,
    db: DbDep,
    payload: Annotated[dict[str, Any], Body()],
) -> Reconciliation:
    org = tenant.organization_id
    tiers.require(db, org, "gst.2b")
    gstr.period_of(ledger.settings_of(db, org), period, quarterly=False)
    parsed = parse(payload, period)
    existing = {
        (d.supplier_gstin, d.doc_type, d.doc_number): d
        for d in db.scalars(
            select(Gstr2bDocument).where(
                Gstr2bDocument.organization_id == org, Gstr2bDocument.period == period
            )
        )
    }
    for p in parsed:
        key = (p["supplier_gstin"], p["doc_type"], p["doc_number"])
        doc = existing.pop(key, None)
        if doc is None:
            doc = Gstr2bDocument(organization_id=org, period=period, **p)
            db.add(doc)
        else:
            for k, v in p.items():
                setattr(doc, k, v)
            doc.updated_at = datetime.now().astimezone()
        _match(db, org, doc)
    for gone in existing.values():  # no longer in the statement
        db.delete(gone)
    db.flush()
    _audit(db, tenant, "accounting.gstr2b_imported", period=period, documents=len(parsed))
    db.commit()
    return reconcile(db, org, period)


@router.get("/{period}")
def get_2b(
    period: Annotated[str, Path(pattern=r"^[0-9]{6}$")], tenant: BookDep, db: DbDep
) -> Reconciliation:
    org = tenant.organization_id
    tiers.require(db, org, "gst.2b")
    return reconcile(db, org, period)


class ActionIn(StrictIn):
    action: Literal["pending", "accepted", "rejected"]
    reason: str | None = Field(default=None, max_length=300)


@router.post("/documents/{doc_id}/action")
def ims_action(doc_id: uuid.UUID, body: ActionIn, tenant: BookDep, db: DbDep) -> DocOut:
    org = tenant.organization_id
    tiers.require(db, org, "gst.2b")
    d = db.scalars(
        select(Gstr2bDocument).where(
            Gstr2bDocument.id == doc_id, Gstr2bDocument.organization_id == org
        )
    ).first()
    if d is None:
        raise AppError(404, "document_not_found", "Document not found")
    if body.action == "rejected" and not (body.reason and body.reason.strip()):
        raise AppError(422, "reason_required", "Say why the document is rejected")
    d.ims_action = body.action
    d.ims_reason = body.reason.strip() if body.reason else None
    d.updated_at = datetime.now().astimezone()
    _match(db, org, d)
    db.flush()
    _audit(db, tenant, "accounting.ims_action", document=d.doc_number, action=body.action)
    db.commit()
    rec = reconcile(db, org, d.period)
    return next(r for r in rec.documents if r.id == d.id)
