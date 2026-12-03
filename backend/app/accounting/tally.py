"""Tally export (Phase 9.6a, Advanced): the books for a date range as Tally XML.

The file is a standard Tally "Import Data" envelope: first the ledger masters (each account under
the matching Tally group, and one ledger per customer and supplier under Sundry Debtors and
Sundry Creditors), then every journal entry in the range as a voucher (Sales, Purchase, Receipt,
Payment, Credit Note, Debit Note or Journal). Tally treats debits as negative amounts with
ISDEEMEDPOSITIVE Yes. Import it in Tally with Gateway of Tally > Import > Vouchers, into an empty
company or one whose ledgers have the same names.
"""

from __future__ import annotations

import uuid
import xml.etree.ElementTree as ET
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.accounting import ledger, tiers
from app.accounting.financials import BookDep
from app.api.errors import AppError
from app.auth.deps import DbDep
from app.db.models import Account, JournalEntry, JournalLine

router = APIRouter(prefix="/api/v1/accounting/export", tags=["accounting"])

MAX_DAYS = 400
PARTY_SOURCES = {"invoice", "bill", "receipt", "payment", "credit_note", "debit_note", "reversal"}
VOUCHER_TYPE = {
    "invoice": "Sales",
    "bill": "Purchase",
    "receipt": "Receipt",
    "payment": "Payment",
    "credit_note": "Credit Note",
    "debit_note": "Debit Note",
}


def tally_group(a: Account) -> str:
    if a.kind == "cash":
        return "Cash-in-Hand"
    if a.kind == "bank":
        return "Bank Accounts"
    if a.kind == "receivable":
        return "Sundry Debtors"
    if a.kind == "payable":
        return "Sundry Creditors"
    if a.kind == "tax":
        return "Duties & Taxes"
    if a.type == "asset":
        return "Fixed Assets" if a.group_name == "Fixed assets" else "Current Assets"
    if a.type == "liability":
        return "Loans (Liability)" if a.group_name == "Borrowings" else "Current Liabilities"
    if a.type == "equity":
        return "Reserves & Surplus" if a.group_name == "Reserves and surplus" else "Capital Account"
    if a.type == "income":
        return "Sales Accounts" if a.group_name == "Revenue from operations" else "Indirect Incomes"
    if a.group_name == "Cost of materials":
        return "Purchase Accounts"
    if a.group_name == "Direct expenses":
        return "Direct Expenses"
    return "Indirect Expenses"


def _amount(debit: Decimal, credit: Decimal) -> tuple[str, str]:
    """Tally: a debit is a negative amount and 'deemed positive'."""
    if debit:
        return f"-{debit:.2f}", "Yes"
    return f"{credit:.2f}", "No"


def _sub(parent: ET.Element, tag: str, text: str | None = None, **attrs: str) -> ET.Element:
    e = ET.SubElement(parent, tag, attrs)
    if text is not None:
        e.text = text
    return e


def build(db: Session, org: uuid.UUID, company: str, start: date, end: date) -> bytes:
    accounts = {a.id: a for a in db.scalars(select(Account).where(Account.organization_id == org))}
    # Unique ledger names: an account name used twice gets its code.
    seen: dict[str, int] = {}
    for a in accounts.values():
        seen[a.name.lower()] = seen.get(a.name.lower(), 0) + 1
    names = {
        a.id: a.name if seen[a.name.lower()] == 1 else f"{a.name} ({a.code})"
        for a in accounts.values()
    }
    entries = list(
        db.scalars(
            select(JournalEntry)
            .where(
                JournalEntry.organization_id == org,
                JournalEntry.entry_date >= start,
                JournalEntry.entry_date <= end,
            )
            .order_by(JournalEntry.entry_date, JournalEntry.created_at)
        )
    )
    lines: dict[uuid.UUID, list[JournalLine]] = {}
    if entries:
        for ln in db.scalars(
            select(JournalLine)
            .where(JournalLine.entry_id.in_([e.id for e in entries]))
            .order_by(JournalLine.entry_id, JournalLine.line_no)
        ):
            lines.setdefault(ln.entry_id, []).append(ln)

    parties: dict[str, str] = {}  # party ledger name -> group

    def ledger_name(e: JournalEntry, ln: JournalLine) -> str:
        a = accounts[ln.account_id]
        if a.kind in ("receivable", "payable") and e.source_type in PARTY_SOURCES:
            party = (ln.description or "").strip()
            if party and party.lower() not in seen:
                parties[party] = tally_group(a)
                return party
        return names[a.id]

    env = ET.Element("ENVELOPE")
    hdr = _sub(env, "HEADER")
    _sub(hdr, "TALLYREQUEST", "Import Data")
    body = _sub(_sub(env, "BODY"), "IMPORTDATA")
    desc = _sub(body, "REQUESTDESC")
    _sub(desc, "REPORTNAME", "Vouchers")
    _sub(_sub(desc, "STATICVARIABLES"), "SVCURRENTCOMPANY", company)
    data = _sub(body, "REQUESTDATA")

    vouchers: list[ET.Element] = []
    used: set[uuid.UUID] = set()
    for e in entries:
        msg = ET.Element("TALLYMESSAGE", {"xmlns:UDF": "TallyUDF"})
        vtype = VOUCHER_TYPE.get(e.source_type, "Journal")
        v = _sub(msg, "VOUCHER", VCHTYPE=vtype, ACTION="Create")
        _sub(v, "DATE", e.entry_date.strftime("%Y%m%d"))
        _sub(v, "VOUCHERTYPENAME", vtype)
        _sub(v, "VOUCHERNUMBER", e.number)
        _sub(v, "NARRATION", e.narration or "")
        for ln in lines.get(e.id, []):
            used.add(ln.account_id)
            le = _sub(v, "ALLLEDGERENTRIES.LIST")
            _sub(le, "LEDGERNAME", ledger_name(e, ln))
            amt, deemed = _amount(ln.debit, ln.credit)
            _sub(le, "ISDEEMEDPOSITIVE", deemed)
            _sub(le, "AMOUNT", amt)
        vouchers.append(msg)

    for aid in sorted(used, key=lambda i: accounts[i].code):
        a = accounts[aid]
        msg = _sub(data, "TALLYMESSAGE", **{"xmlns:UDF": "TallyUDF"})
        m = _sub(msg, "LEDGER", NAME=names[aid], ACTION="Create")
        _sub(m, "NAME", names[aid])
        _sub(m, "PARENT", tally_group(a))
    for party, group in sorted(parties.items()):
        msg = _sub(data, "TALLYMESSAGE", **{"xmlns:UDF": "TallyUDF"})
        m = _sub(msg, "LEDGER", NAME=party, ACTION="Create")
        _sub(m, "NAME", party)
        _sub(m, "PARENT", group)
        _sub(m, "ISBILLWISEON", "Yes")
    data.extend(vouchers)
    ET.indent(env)
    out: bytes = ET.tostring(env, encoding="utf-8", xml_declaration=True)
    return out


@router.get("/tally")
def tally_export(tenant: BookDep, db: DbDep, date_from: date, date_to: date) -> Response:
    org = tenant.organization_id
    tiers.require(db, org, "tally.export")
    s = ledger.settings_of(db, org)
    if date_to < date_from:
        raise AppError(422, "bad_range", "The end date is before the start date")
    if (date_to - date_from).days > MAX_DAYS:
        raise AppError(422, "range_too_long", "Export at most one financial year at a time")
    xml = build(db, org, s.legal_name, date_from, date_to)
    name = f"tally-{date_from.isoformat()}-to-{date_to.isoformat()}.xml"
    return Response(
        content=xml,
        media_type="application/xml",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
