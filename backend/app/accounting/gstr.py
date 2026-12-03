"""GST returns prepared from the books (Phase 9.4): GSTR-1, GSTR-1A, GSTR-3B and CMP-08.

Each return is built from issued invoices, credit notes, supplier bills, expenses and debit notes
dated in its period, in the layout of the GST portal's offline JSON. The JSON is for the
company to check in the portal's offline tool and upload; filing through a GST Suvidha Provider
needs the owner's approval because of its cost.

GSTR-1 tables
  b2b    tax invoices to registered customers (with GSTIN)
  b2cl   inter-state invoices to unregistered customers above Rs 1,00,000
  b2cs   all other sales to unregistered customers, by place of supply and rate
  cdnr   credit notes to registered customers; cdnur: against B2CL invoices
  nil    nil-rated lines (0%), by inter/intra and B2B/B2C. The books do not tell nil-rated from
         exempt or non-GST supplies yet, so all 0% lines are reported as nil-rated.
  hsn    HSN summary, split B2B and B2C (Table 12 since May 2025)
  doc_issue  number ranges of invoices and credit notes, with cancelled counts (Table 13)
Advances (Table 11) are not reported: receipts kept as advances carry no GST in the books yet.

GSTR-3B
  3.1(a) outward taxable supplies, 3.1(c) nil-rated, 3.2 inter-state supplies to unregistered
  persons by place of supply, 4 input tax credit (books: bills and expenses with credit claimed,
  less debit notes), 5 nil/exempt inward supplies, 6.1 tax payable with credit set off in the
  Rule 88A order (IGST credit first).
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.accounting import ledger
from app.api.errors import AppError
from app.db.models import (
    AccountingSettings,
    AdjustmentNote,
    AdjustmentNoteLine,
    Expense,
    SalesInvoice,
    SalesInvoiceLine,
    SupplierBill,
    SupplierBillLine,
)

ZERO = Decimal("0.00")
B2CL_LIMIT = Decimal("100000")  # inter-state B2C invoices above this go to b2cl (from Aug 2024)
# States whose quarterly (QRMP) GSTR-3B is due on the 22nd; the rest on the 24th.
QRMP_22 = {"22", "23", "24", "26", "27", "29", "30", "31", "32", "33", "34", "35", "36", "37"}
UQC = {
    "nos": "NOS", "no": "NOS", "pcs": "PCS", "pc": "PCS", "set": "SET", "sets": "SET",
    "kg": "KGS", "kgs": "KGS", "m": "MTR", "mtr": "MTR", "l": "LTR", "ltr": "LTR",
    "box": "BOX", "unit": "UNT", "units": "UNT", "sqm": "SQM", "roll": "ROL", "pair": "PRS",
    "ton": "TON", "km": "KME",
}  # fmt: skip


def n(v: Decimal) -> float:
    """Portal JSON numbers: rupees with two decimals."""
    return float(v.quantize(ZERO))


def ddmmyyyy(d: date) -> str:
    return d.strftime("%d-%m-%Y")


# ---------------------------------------------------------------- periods
@dataclass(frozen=True)
class Period:
    code: str  # MMYYYY of the period's last month, as the portal names it
    start: date
    end: date


def _month_end(y: int, m: int) -> date:
    return (date(y + (m == 12), m % 12 + 1, 1)) - timedelta(days=1)


def period_of(s: AccountingSettings, code: str, *, quarterly: bool | None = None) -> Period:
    """`code` is MMYYYY. Quarterly filers (QRMP) name a quarter by its last month."""
    if len(code) != 6 or not code.isdigit() or not 1 <= int(code[:2]) <= 12:
        raise AppError(422, "invalid_period", "Write the period as MMYYYY, for example 042026")
    m, y = int(code[:2]), int(code[2:])
    q = (s.gst_filing == "quarterly") if quarterly is None else quarterly
    if q:
        if m % 3:
            raise AppError(
                422, "invalid_period", "Quarterly returns are named by June, September, "
                "December or March"
            )  # fmt: skip
        start = date(y, m - 2, 1)
    else:
        start = date(y, m, 1)
    return Period(code, start, _month_end(y, m))


def periods_in_year(s: AccountingSettings, fy: str, *, quarterly: bool) -> list[Period]:
    y = int(fy[:4])
    months = [(y, m) for m in range(4, 13)] + [(y + 1, m) for m in range(1, 4)]
    if quarterly:
        months = [(yy, m) for yy, m in months if m % 3 == 0]
    return [period_of(s, f"{m:02d}{yy}", quarterly=quarterly) for yy, m in months]


def due_dates(s: AccountingSettings, p: Period) -> dict[str, date]:
    nxt = p.end + timedelta(days=1)
    if s.gst_registration == "composition":
        return {"CMP08": nxt.replace(day=18)}
    if s.gst_filing == "quarterly":
        day = 22 if s.gst_state_code in QRMP_22 else 24
        return {"GSTR1": nxt.replace(day=13), "GSTR3B": nxt.replace(day=day)}
    return {"GSTR1": nxt.replace(day=11), "GSTR3B": nxt.replace(day=20)}


# ---------------------------------------------------------------- GSTR-1
def _uqc(unit: str | None, hsn: str | None) -> str:
    if hsn and hsn.startswith("99"):
        return "NA"  # services
    return UQC.get((unit or "").lower(), "OTH")


EXPORT_POS = "97"  # place of supply for exports (other territory)


def _class(inv: SalesInvoice) -> str:
    if inv.customer_gstin:
        return "b2b"
    if inv.supply_type == "inter" and inv.total > B2CL_LIMIT:
        return "b2cl"
    return "b2cs"


def _itms(lines: list[Any]) -> list[dict[str, Any]]:
    by: dict[Decimal, list[Decimal]] = defaultdict(lambda: [ZERO, ZERO, ZERO, ZERO])
    for ln in lines:
        if ln.gst_rate:
            r = by[ln.gst_rate]
            r[0] += ln.taxable_value
            r[1] += ln.igst
            r[2] += ln.cgst
            r[3] += ln.sgst
    return [
        {
            "num": i,
            "itm_det": {
                "txval": n(v[0]),
                "rt": float(rt),
                "iamt": n(v[1]),
                "camt": n(v[2]),
                "samt": n(v[3]),
                "csamt": 0.0,
            },
        }  # fmt: skip
        for i, (rt, v) in enumerate(sorted(by.items()), start=1)
    ]


class _Hsn:
    def __init__(self) -> None:
        self.rows: dict[tuple[str, str, Decimal], list[Decimal]] = defaultdict(lambda: [ZERO] * 5)

    def add(self, ln: Any, unit: str | None, sign: int) -> None:
        hsn = ln.hsn_sac or "NA"
        r = self.rows[(hsn, _uqc(unit, ln.hsn_sac), ln.gst_rate)]
        qty = getattr(ln, "quantity", None)
        if qty is not None and sign > 0 and not hsn.startswith("99"):
            r[0] += Decimal(qty)
        r[1] += sign * ln.taxable_value
        r[2] += sign * ln.igst
        r[3] += sign * ln.cgst
        r[4] += sign * ln.sgst

    def out(self) -> list[dict[str, Any]]:
        return [
            {
                "num": i,
                "hsn_sc": h,
                "desc": "",
                "uqc": u,
                "qty": float(v[0]),
                "rt": float(rt),
                "txval": n(v[1]),
                "iamt": n(v[2]),
                "camt": n(v[3]),
                "samt": n(v[4]),
                "csamt": 0.0,
            }  # fmt: skip
            for i, ((h, u, rt), v) in enumerate(sorted(self.rows.items()), start=1)
        ]


def _settings_for_returns(s: AccountingSettings) -> None:
    if s.gst_registration != "regular" or not s.gstin:
        raise AppError(
            409, "not_regular_gst", "GSTR-1 and GSTR-3B are for regular GST registrations"
        )


def _ranges(numbers: list[tuple[str, bool]]) -> list[dict[str, Any]]:
    """Group document numbers by series prefix (INV/2026-27/) into from-to ranges."""
    by: dict[str, list[tuple[str, bool]]] = defaultdict(list)
    for num, cancelled in numbers:
        by[num.rsplit("/", 1)[0]].append((num, cancelled))
    out = []
    for i, (_, docs) in enumerate(sorted(by.items()), start=1):
        docs.sort()
        cancel = sum(1 for _, c in docs if c)
        out.append({
            "num": i, "from": docs[0][0], "to": docs[-1][0], "totnum": len(docs),
            "cancel": cancel, "net_issue": len(docs) - cancel,
        })  # fmt: skip
    return out


def gstr1(db: Session, org: uuid.UUID, s: AccountingSettings, p: Period) -> dict[str, Any]:
    _settings_for_returns(s)
    invoices = list(
        db.scalars(
            select(SalesInvoice)
            .where(
                SalesInvoice.organization_id == org,
                SalesInvoice.status.in_(("issued", "cancelled")),
                SalesInvoice.invoice_date.between(p.start, p.end),
            )
            .order_by(SalesInvoice.invoice_date, SalesInvoice.number)
        )
    )
    live = [i for i in invoices if i.status == "issued"]
    lines: dict[uuid.UUID, list[SalesInvoiceLine]] = defaultdict(list)
    for ln in db.scalars(
        select(SalesInvoiceLine)
        .where(SalesInvoiceLine.invoice_id.in_([i.id for i in live]))
        .order_by(SalesInvoiceLine.line_no)
    ):
        lines[ln.invoice_id].append(ln)

    b2b: dict[str, list[dict[str, Any]]] = defaultdict(list)
    b2cl: dict[str, list[dict[str, Any]]] = defaultdict(list)
    b2cs: dict[tuple[str, str, Decimal], list[Decimal]] = defaultdict(lambda: [ZERO] * 4)
    nil: dict[str, Decimal] = defaultdict(lambda: ZERO)
    exp: dict[str, list[dict[str, Any]]] = defaultdict(list)
    hsn_b2b, hsn_b2c = _Hsn(), _Hsn()

    def nil_key(supply: str, registered: bool) -> str:
        return (
            ("INTRB2B" if supply == "inter" else "INTRAB2B")
            if registered
            else ("INTRB2C" if supply == "inter" else "INTRAB2C")
        )

    for inv in live:
        cls, ls = _class(inv), lines[inv.id]
        assert inv.number is not None  # noqa: S101 - issued
        if inv.place_of_supply == EXPORT_POS:
            for ln in ls:
                hsn_b2c.add(ln, ln.unit_code, 1)
            typ = "WPAY" if inv.igst else "WOPAY"
            exp[typ].append({
                "inum": inv.number, "idt": ddmmyyyy(inv.invoice_date), "val": n(inv.total),
                "itms": [
                    {"txval": n(ln.taxable_value), "rt": float(ln.gst_rate),
                     "iamt": n(ln.igst), "csamt": 0.0}
                    for ln in ls
                ],
            })  # fmt: skip
            continue
        for ln in ls:
            if not ln.gst_rate:
                nil[nil_key(inv.supply_type, cls == "b2b")] += ln.taxable_value
            (hsn_b2b if cls == "b2b" else hsn_b2c).add(ln, ln.unit_code, 1)
        itms = _itms(ls)
        if not itms:
            continue
        doc = {"inum": inv.number, "idt": ddmmyyyy(inv.invoice_date), "val": n(inv.total)}
        if cls == "b2b":
            assert inv.customer_gstin is not None  # noqa: S101
            b2b[inv.customer_gstin].append(
                doc | {"pos": inv.place_of_supply, "rchrg": "N", "inv_typ": "R", "itms": itms}
            )
        elif cls == "b2cl":
            b2cl[inv.place_of_supply].append(doc | {"itms": itms})
        else:
            for ln in ls:
                if ln.gst_rate:
                    r = b2cs[(inv.supply_type, inv.place_of_supply, ln.gst_rate)]
                    r[0] += ln.taxable_value
                    r[1] += ln.igst
                    r[2] += ln.cgst
                    r[3] += ln.sgst

    notes = list(
        db.scalars(
            select(AdjustmentNote)
            .where(
                AdjustmentNote.organization_id == org,
                AdjustmentNote.kind == "credit",
                AdjustmentNote.status.in_(("posted", "cancelled")),
                AdjustmentNote.note_date.between(p.start, p.end),
            )
            .order_by(AdjustmentNote.note_date, AdjustmentNote.number)
        )
    )
    cdnr: dict[str, list[dict[str, Any]]] = defaultdict(list)
    cdnur: list[dict[str, Any]] = []
    for note in notes:
        if note.status != "posted":
            continue
        inv_ = db.get(SalesInvoice, note.invoice_id)
        assert inv_ is not None  # noqa: S101 - composite FK
        cls = _class(inv_)
        nls = list(
            db.scalars(select(AdjustmentNoteLine).where(AdjustmentNoteLine.note_id == note.id))
        )
        units = {
            ln.hsn_sac: ln.unit_code
            for ln in db.scalars(
                select(SalesInvoiceLine).where(SalesInvoiceLine.invoice_id == inv_.id)
            )
        }
        for nl in nls:
            if not nl.gst_rate:
                nil[nil_key(note.supply_type, cls == "b2b")] -= nl.taxable_value
            (hsn_b2b if cls == "b2b" else hsn_b2c).add(nl, units.get(nl.hsn_sac), -1)
        itms = _itms(nls)
        if not itms:
            continue
        doc = {
            "ntty": "C", "nt_num": note.number, "nt_dt": ddmmyyyy(note.note_date),
            "val": n(note.total), "pos": inv_.place_of_supply, "itms": itms,
        }  # fmt: skip
        if cls == "b2b":
            assert inv_.customer_gstin is not None  # noqa: S101
            cdnr[inv_.customer_gstin].append(doc | {"rchrg": "N", "inv_typ": "R"})
        elif cls == "b2cl":
            cdnur.append(doc | {"typ": "B2CL"})
        else:
            for nl in nls:
                if nl.gst_rate:
                    r = b2cs[(note.supply_type, inv_.place_of_supply, nl.gst_rate)]
                    r[0] -= nl.taxable_value
                    r[1] -= nl.igst
                    r[2] -= nl.cgst
                    r[3] -= nl.sgst

    doc_issue = []
    inv_ranges = _ranges([(i.number, i.status == "cancelled") for i in invoices if i.number])
    if inv_ranges:
        doc_issue.append({"doc_num": 1, "doc_typ": "Invoices for outward supply",
                          "docs": inv_ranges})  # fmt: skip
    cn_ranges = _ranges([(x.number, x.status == "cancelled") for x in notes])
    if cn_ranges:
        doc_issue.append({"doc_num": 5, "doc_typ": "Credit Note", "docs": cn_ranges})

    body: dict[str, Any] = {"gstin": s.gstin, "fp": p.code, "version": "GST3.2", "hash": "hash"}
    if b2b:
        body["b2b"] = [{"ctin": k, "inv": v} for k, v in sorted(b2b.items())]
    if b2cl:
        body["b2cl"] = [{"pos": k, "inv": v} for k, v in sorted(b2cl.items())]
    if exp:
        body["exp"] = [{"exp_typ": k, "inv": v} for k, v in sorted(exp.items())]
    if b2cs:
        body["b2cs"] = [
            {
                "sply_ty": sup.upper(),
                "pos": pos,
                "typ": "OE",
                "rt": float(rt),
                "txval": n(v[0]),
                "iamt": n(v[1]),
                "camt": n(v[2]),
                "samt": n(v[3]),
                "csamt": 0.0,
            }  # fmt: skip
            for (sup, pos, rt), v in sorted(b2cs.items())
            if any(v)
        ]
    if cdnr:
        body["cdnr"] = [{"ctin": k, "nt": v} for k, v in sorted(cdnr.items())]
    if cdnur:
        body["cdnur"] = cdnur
    if any(nil.values()):
        body["nil"] = {
            "inv": [
                {"sply_ty": k, "nil_amt": n(v), "expt_amt": 0.0, "ngsup_amt": 0.0}
                for k, v in sorted(nil.items())
            ]
        }
    hb, hc = hsn_b2b.out(), hsn_b2c.out()
    if hb or hc:
        body["hsn"] = {"hsn_b2b": hb, "hsn_b2c": hc}
    if doc_issue:
        body["doc_issue"] = {"doc_det": doc_issue}
    return body


def gstr1_summary(body: dict[str, Any]) -> dict[str, Any]:
    """Counts and totals per table, for the screen."""

    def tot(items: list[dict[str, Any]]) -> dict[str, float]:
        t = {"txval": 0.0, "iamt": 0.0, "camt": 0.0, "samt": 0.0}
        for it in items:
            for k in t:
                t[k] += it[k]
        return {k: round(v, 2) for k, v in t.items()}

    def docs_items(section: str, key: str) -> tuple[int, list[dict[str, Any]]]:
        docs = [d for grp in body.get(section, []) for d in grp[key]]
        return len(docs), [i["itm_det"] for d in docs for i in d["itms"]]

    out: dict[str, Any] = {}
    for section, key in (("b2b", "inv"), ("b2cl", "inv"), ("cdnr", "nt")):
        cnt, items = docs_items(section, key)
        out[section] = {"count": cnt, **tot(items)}
    out["cdnur"] = {
        "count": len(body.get("cdnur", [])),
        **tot([i["itm_det"] for d in body.get("cdnur", []) for i in d["itms"]]),
    }
    out["b2cs"] = {"count": len(body.get("b2cs", [])), **tot(body.get("b2cs", []))}
    exp_items = [i for g in body.get("exp", []) for d in g["inv"] for i in d["itms"]]
    out["exp"] = {
        "count": sum(len(g["inv"]) for g in body.get("exp", [])),
        "txval": round(sum(i["txval"] for i in exp_items), 2),
        "iamt": round(sum(i["iamt"] for i in exp_items), 2),
    }
    out["nil"] = round(sum(r["nil_amt"] for r in body.get("nil", {}).get("inv", [])), 2)
    hsn = body.get("hsn", {})
    out["hsn"] = {"b2b": len(hsn.get("hsn_b2b", [])), "b2c": len(hsn.get("hsn_b2c", []))}
    out["documents"] = sum(
        d["totnum"] for g in body.get("doc_issue", {}).get("doc_det", []) for d in g["docs"]
    )
    return out


def gstr1a(current: dict[str, Any], filed: dict[str, Any]) -> dict[str, Any]:
    """Documents added or changed since the filed GSTR-1, and B2CS rows that differ."""

    def docs(body: dict[str, Any], section: str, key: str, num: str) -> dict[str, Any]:
        return {
            d[num]: (grp.get("ctin") or grp.get("pos"), d)
            for grp in body.get(section, [])
            for d in grp[key]
        }

    out: dict[str, Any] = {"gstin": current["gstin"], "fp": current["fp"], "version": "GST3.2"}
    for section, key, num, party in (
        ("b2b", "inv", "inum", "ctin"),
        ("b2cl", "inv", "inum", "pos"),
        ("cdnr", "nt", "nt_num", "ctin"),
    ):
        now, was = docs(current, section, key, num), docs(filed, section, key, num)
        changed: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for k, (grp, d) in now.items():
            if k not in was or was[k][1] != d:
                changed[grp].append(d)
        if changed:
            out[section] = [{party: g, key: v} for g, v in sorted(changed.items())]
    cdnur_was = {d["nt_num"]: d for d in filed.get("cdnur", [])}
    cdnur = [d for d in current.get("cdnur", []) if cdnur_was.get(d["nt_num"]) != d]
    if cdnur:
        out["cdnur"] = cdnur

    def b2cs_key(r: dict[str, Any]) -> tuple[str, str, float]:
        return (r["sply_ty"], r["pos"], r["rt"])

    was_b2cs = {b2cs_key(r): r for r in filed.get("b2cs", [])}
    b2cs = [r for r in current.get("b2cs", []) if was_b2cs.get(b2cs_key(r)) != r]
    if b2cs:
        out["b2cs"] = b2cs
    return out


# ---------------------------------------------------------------- GSTR-3B
def _heads() -> dict[str, Decimal]:
    return {"txval": ZERO, "iamt": ZERO, "camt": ZERO, "samt": ZERO}


def _plus(t: dict[str, Decimal], txval: Decimal, i: Decimal, c: Decimal, s_: Decimal,
          sign: int = 1) -> None:  # fmt: skip
    t["txval"] += sign * txval
    t["iamt"] += sign * i
    t["camt"] += sign * c
    t["samt"] += sign * s_


def set_off(liability: dict[str, Decimal], credit: dict[str, Decimal]) -> dict[str, Any]:
    """Use input credit against output tax in the Rule 88A order: IGST credit first (against
    IGST, then CGST, then SGST); then CGST credit (CGST, then IGST); then SGST credit (SGST,
    then IGST). CGST and SGST credit never cross."""
    due = {k: max(liability.get(k, ZERO), ZERO) for k in ("iamt", "camt", "samt")}
    left = {k: max(credit.get(k, ZERO), ZERO) for k in ("iamt", "camt", "samt")}
    used: dict[str, dict[str, Decimal]] = {
        k: {"iamt": ZERO, "camt": ZERO, "samt": ZERO} for k in ("iamt", "camt", "samt")
    }

    def use(src: str, dst: str) -> None:
        amt = min(left[src], due[dst])
        left[src] -= amt
        due[dst] -= amt
        used[dst][src] += amt

    for src, dsts in (
        ("iamt", ("iamt", "camt", "samt")),
        ("camt", ("camt", "iamt")),
        ("samt", ("samt", "iamt")),
    ):
        for dst in dsts:
            use(src, dst)
    return {"paid_by_credit": {k: sum(v.values(), ZERO) for k, v in used.items()},
            "detail": used, "cash": due, "credit_left": left}  # fmt: skip


def gstr3b(db: Session, org: uuid.UUID, s: AccountingSettings, p: Period) -> dict[str, Any]:
    _settings_for_returns(s)
    osup, nil_out = _heads(), ZERO
    zero = [ZERO, ZERO]  # exports: taxable value, IGST
    unreg: dict[str, list[Decimal]] = defaultdict(lambda: [ZERO, ZERO])
    for inv, ln in db.execute(
        select(SalesInvoice, SalesInvoiceLine)
        .join(SalesInvoiceLine, SalesInvoiceLine.invoice_id == SalesInvoice.id)
        .where(
            SalesInvoice.organization_id == org,
            SalesInvoice.status == "issued",
            SalesInvoice.invoice_date.between(p.start, p.end),
        )
    ):
        if inv.place_of_supply == EXPORT_POS:
            zero[0] += ln.taxable_value
            zero[1] += ln.igst
            continue
        if not ln.gst_rate:
            nil_out += ln.taxable_value
            continue
        _plus(osup, ln.taxable_value, ln.igst, ln.cgst, ln.sgst)
        if inv.supply_type == "inter" and not inv.customer_gstin:
            u = unreg[inv.place_of_supply]
            u[0] += ln.taxable_value
            u[1] += ln.igst
    itc_rev = _heads()
    for note, nl in db.execute(
        select(AdjustmentNote, AdjustmentNoteLine)
        .join(AdjustmentNoteLine, AdjustmentNoteLine.note_id == AdjustmentNote.id)
        .where(
            AdjustmentNote.organization_id == org,
            AdjustmentNote.status == "posted",
            AdjustmentNote.note_date.between(p.start, p.end),
        )
    ):
        if note.kind == "credit":
            if not nl.gst_rate:
                nil_out -= nl.taxable_value
                continue
            _plus(osup, nl.taxable_value, nl.igst, nl.cgst, nl.sgst, -1)
            inv_ = db.get(SalesInvoice, note.invoice_id)
            if inv_ is not None and inv_.supply_type == "inter" and not inv_.customer_gstin:
                u = unreg[inv_.place_of_supply]
                u[0] -= nl.taxable_value
                u[1] -= nl.igst
        elif note.gst_adjusted:
            _plus(itc_rev, nl.taxable_value, nl.igst, nl.cgst, nl.sgst)

    itc = _heads()
    exempt_in = {"inter": ZERO, "intra": ZERO}
    for bill, bl in db.execute(
        select(SupplierBill, SupplierBillLine)
        .join(SupplierBillLine, SupplierBillLine.bill_id == SupplierBill.id)
        .where(
            SupplierBill.organization_id == org,
            SupplierBill.status == "posted",
            SupplierBill.bill_date.between(p.start, p.end),
        )
    ):
        if not bl.gst_rate:
            exempt_in[bill.supply_type] += bl.taxable_value
        elif bill.itc_claimed:
            _plus(itc, bl.taxable_value, bl.igst, bl.cgst, bl.sgst)
    for e in db.scalars(
        select(Expense).where(
            Expense.organization_id == org,
            Expense.status == "posted",
            Expense.expense_date.between(p.start, p.end),
        )
    ):
        if not e.gst_rate:
            exempt_in[e.supply_type] += e.amount
        elif e.itc_claimed:
            _plus(itc, e.amount, e.igst, e.cgst, e.sgst)
    net = {k: itc[k] - itc_rev[k] for k in ("iamt", "camt", "samt")}
    pay = set_off({"iamt": osup["iamt"] + zero[1], "camt": osup["camt"], "samt": osup["samt"]}, net)

    def money(t: dict[str, Decimal], *keys: str) -> dict[str, float]:
        return {k: n(t[k]) for k in keys} | ({"csamt": 0.0} if "iamt" in keys else {})

    tax = ("iamt", "camt", "samt")
    body: dict[str, Any] = {
        "gstin": s.gstin,
        "ret_period": p.code,
        "sup_details": {
            "osup_det": money(osup, "txval", *tax),
            "osup_zero": {"txval": n(zero[0]), "iamt": n(zero[1]), "csamt": 0.0},
            "osup_nil_exmp": {"txval": n(nil_out)},
            "isup_rev": {"txval": 0.0, "iamt": 0.0, "camt": 0.0, "samt": 0.0, "csamt": 0.0},
            "osup_nongst": {"txval": 0.0},
        },
        "inter_sup": {
            "unreg_details": [
                {"pos": pos, "txval": n(v[0]), "iamt": n(v[1])}
                for pos, v in sorted(unreg.items())
                if v[0] or v[1]
            ],
            "comp_details": [],
            "uin_details": [],
        },
        "itc_elg": {
            "itc_avl": [
                {"ty": t, "iamt": 0.0, "camt": 0.0, "samt": 0.0, "csamt": 0.0}
                for t in ("IMPG", "IMPS", "ISRC", "ISD")
            ]
            + [{"ty": "OTH"} | money(itc, *tax)],
            "itc_rev": [
                {"ty": "RUL", "iamt": 0.0, "camt": 0.0, "samt": 0.0, "csamt": 0.0},
                {"ty": "OTH"} | money(itc_rev, *tax),
            ],
            "itc_net": {k: n(v) for k, v in net.items()} | {"csamt": 0.0},
            "itc_inelg": [
                {"ty": t, "iamt": 0.0, "camt": 0.0, "samt": 0.0, "csamt": 0.0}
                for t in ("RUL", "OTH")
            ],
        },
        "inward_sup": {
            "isup_details": [
                {"ty": "GST", "inter": n(exempt_in["inter"]), "intra": n(exempt_in["intra"])},
                {"ty": "NONGST", "inter": 0.0, "intra": 0.0},
            ]
        },
    }
    payment = {
        "tax_due": {k: n(osup[k]) for k in tax},
        "paid_by_credit": {k: n(v) for k, v in pay["paid_by_credit"].items()},
        "cash": {k: n(v) for k, v in pay["cash"].items()},
        "credit_left": {k: n(v) for k, v in pay["credit_left"].items()},
    }
    return {"json": body, "payment": payment}


# ---------------------------------------------------------------- CMP-08
def cmp08(db: Session, org: uuid.UUID, s: AccountingSettings, p: Period) -> dict[str, Any]:
    if s.gst_registration != "composition":
        raise AppError(409, "not_composition", "CMP-08 is for composition registrations")
    if s.composition_rate is None:
        raise AppError(
            409, "composition_rate_missing", "Add your composition tax rate in the GST settings"
        )
    turnover = ZERO
    for inv in db.scalars(
        select(SalesInvoice).where(
            SalesInvoice.organization_id == org,
            SalesInvoice.status == "issued",
            SalesInvoice.invoice_date.between(p.start, p.end),
        )
    ):
        turnover += inv.subtotal
    for note in db.scalars(
        select(AdjustmentNote).where(
            AdjustmentNote.organization_id == org,
            AdjustmentNote.kind == "credit",
            AdjustmentNote.status == "posted",
            AdjustmentNote.note_date.between(p.start, p.end),
        )
    ):
        turnover -= note.subtotal
    half = (turnover * s.composition_rate / 200).quantize(ZERO)
    return {
        "gstin": s.gstin,
        "ret_period": p.code,
        "outward": {"txval": n(turnover), "camt": n(half), "samt": n(half), "iamt": 0.0},
        "rate": float(s.composition_rate),
        "tax_payable": n(half * 2),
    }


# ---------------------------------------------------------------- GSTR-9 and GSTR-9C
def fy_period(fy: str) -> Period:
    y = int(fy[:4])
    if f"{y}-{(y + 1) % 100:02d}" != fy:
        raise AppError(422, "invalid_fiscal_year", "Write the financial year like 2025-26")
    return Period(fy, date(y, 4, 1), date(y + 1, 3, 31))


def _sum_items(docs: list[dict[str, Any]]) -> dict[str, Decimal]:
    t = {"txval": ZERO, "iamt": ZERO, "camt": ZERO, "samt": ZERO}
    for d in docs:
        for it in d["itms"]:
            for k in t:
                t[k] += Decimal(str(it["itm_det"][k]))
    return t


def gstr9(
    db: Session, org: uuid.UUID, s: AccountingSettings, fy: str, itc_2b: dict[str, Decimal],
    paid: dict[str, Decimal],
) -> dict[str, Any]:  # fmt: skip
    """Annual return worksheet: the year's outward supplies (Table 4, 5), input credit (6, 7, 8),
    tax paid through GSTR-3B (9) and the HSN summary of outward supplies (17)."""
    p = fy_period(fy)
    g1 = gstr1(db, org, s, p)
    g3 = gstr3b(db, org, s, p)["json"]
    b2b = _sum_items([d for g in g1.get("b2b", []) for d in g["inv"]])
    b2c = _sum_items([d for g in g1.get("b2cl", []) for d in g["inv"]])
    for r in g1.get("b2cs", []):
        for k in b2c:
            b2c[k] += Decimal(str(r[k]))
    cn = _sum_items([d for g in g1.get("cdnr", []) for d in g["nt"]] + list(g1.get("cdnur", [])))
    total = {k: b2b[k] + b2c[k] - cn[k] for k in b2b}
    nil = sum((Decimal(str(r["nil_amt"])) for r in g1.get("nil", {}).get("inv", [])), ZERO)
    itc = g3["itc_elg"]
    avl = {k: Decimal(str(itc["itc_avl"][-1][k])) for k in ("iamt", "camt", "samt")}
    rev = {k: Decimal(str(itc["itc_rev"][-1][k])) for k in ("iamt", "camt", "samt")}
    net = {k: avl[k] - rev[k] for k in avl}
    two_b = {"iamt": itc_2b.get("igst", ZERO), "camt": itc_2b.get("cgst", ZERO),
             "samt": itc_2b.get("sgst", ZERO)}  # fmt: skip
    hsn: dict[tuple[str, str, float], dict[str, float]] = {}
    for row in g1.get("hsn", {}).get("hsn_b2b", []) + g1.get("hsn", {}).get("hsn_b2c", []):
        key = (row["hsn_sc"], row["uqc"], row["rt"])
        h = hsn.setdefault(key, {"qty": 0.0, "txval": 0.0, "iamt": 0.0, "camt": 0.0,
                                 "samt": 0.0})  # fmt: skip
        for k in h:
            h[k] = round(h[k] + row[k], 2)

    def f(t: dict[str, Decimal]) -> dict[str, float]:
        return {k: n(v) for k, v in t.items()}

    return {
        "gstin": s.gstin,
        "fy": fy,
        "table4": {
            "4A_b2c": f(b2c),
            "4B_b2b": f(b2b),
            "4I_credit_notes": f(cn),
            "4N_total": f(total),
        },  # fmt: skip
        "table5": {"5D_nil_rated": n(nil), "5N_total": n(total["txval"] + nil)},
        "table6": {"6B_inputs_and_services": f(avl)},
        "table7": {"7H_reversed": f(rev)},
        "table8": {
            "8A_as_per_2b": f(two_b),
            "8B_as_per_books": f(net),
            "8D_difference": f({k: two_b[k] - net[k] for k in net}),
        },  # fmt: skip
        "table9": {
            "payable": f({k: total[k] for k in ("iamt", "camt", "samt")}),
            "paid_through_3b": f(paid),
        },  # fmt: skip
        "table17": [{"hsn_sc": h, "uqc": u, "rt": rt} | v for (h, u, rt), v in sorted(hsn.items())],
    }


def gstr9c(
    db: Session, org: uuid.UUID, s: AccountingSettings, g9: dict[str, Any]
) -> dict[str, Any]:
    """Reconciliation statement (self-certified): turnover, tax and input credit in the books
    against the annual return, with the differences to explain."""
    p = fy_period(g9["fy"])
    rows = ledger.balances(db, org, as_of=p.end, since=p.start, exclude_closing=True)
    turnover = sum(
        (r.balance for r in rows
         if r.account.type == "income" and r.account.group_name == "Revenue from operations"),
        ZERO,
    )  # fmt: skip
    keys = {"output_igst": "iamt", "output_cgst": "camt", "output_sgst": "samt",
            "input_igst": "iamt", "input_cgst": "camt", "input_sgst": "samt"}  # fmt: skip
    out_tax = {"iamt": ZERO, "camt": ZERO, "samt": ZERO}
    in_tax = {"iamt": ZERO, "camt": ZERO, "samt": ZERO}
    for r in rows:
        k = keys.get(r.account.system_key or "")
        if k is None:
            continue
        if r.account.system_key and r.account.system_key.startswith("output"):
            out_tax[k] += r.credit - r.debit
        else:
            in_tax[k] += r.debit - r.credit
    declared = Decimal(str(g9["table5"]["5N_total"]))
    tax_ret = {k: Decimal(str(v)) for k, v in g9["table9"]["payable"].items()}
    itc_ret = {k: Decimal(str(v)) for k, v in g9["table8"]["8B_as_per_books"].items()}

    def f(t: dict[str, Decimal]) -> dict[str, float]:
        return {k: n(v) for k, v in t.items()}

    return {
        "gstin": s.gstin,
        "fy": g9["fy"],
        "turnover": {
            "books": n(turnover),
            "gstr9": n(declared),
            "difference": n(turnover - declared),
        },  # fmt: skip
        "tax": {
            "books": f(out_tax),
            "gstr9": f(tax_ret),
            "difference": f({k: out_tax[k] - tax_ret[k] for k in out_tax}),
        },  # fmt: skip
        "itc": {
            "books": f(in_tax),
            "gstr9": f(itc_ret),
            "difference": f({k: in_tax[k] - itc_ret[k] for k in in_tax}),
        },  # fmt: skip
        "note": "Differences come from entries posted outside invoices, bills, expenses and "
        "notes (manual journals, opening balances), from bills recorded late, or from "
        "income booked to other revenue accounts.",
    }
