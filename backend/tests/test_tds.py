"""TDS (Phase 9.6c): deduction on supplier bills, TDS suffered on invoices, deposits with late
interest, the register and the quarterly statement data."""

import csv
import io
from collections.abc import Callable
from datetime import date
from decimal import Decimal

import pytest

from app.accounting import tds
from tests.clients import Client, invite, join, signup
from tests.test_accounting import AC, _books
from tests.test_accounting_advanced import _jlines
from tests.test_accounting_documents import _customer, _draft, _issue, _line, _supplier
from tests.test_billing import PL, _make_admin, _plan
from tests.test_design import store  # noqa: F401 - in-memory file store fixture

pytestmark = pytest.mark.usefixtures("store")

T = f"{AC}/tds"
D = Decimal


def test_rules() -> None:
    sec = tds.SECTIONS["contractor"]
    assert tds.rate_for(sec, "ABCPR1234F") == (D(1), "1023")
    assert tds.rate_for(sec, "AAACB1234F") == (D(2), "1024")
    assert tds.rate_for(sec, None) == (D(20), "1024")
    assert tds.rate_for(tds.SECTIONS["goods"], None)[0] == D(5)
    assert tds.tds_amount(D("33333.33"), D(2)) == D("667.00")
    assert tds.due_date(date(2027, 3, 15)) == date(2027, 4, 30)
    assert tds.due_date(date(2026, 12, 31)) == date(2027, 1, 7)
    assert tds.late_interest(D(1000), date(2026, 5, 5), date(2026, 6, 7)) == D("0.00")
    assert tds.late_interest(D(1000), date(2026, 5, 31), date(2026, 6, 8)) == D("30.00")
    assert tds.quarter_of(date(2027, 1, 1)) == "Q4"


def _bill(cl: Client, supplier: str, number: str, on: str, value: str, rate: str = "18") -> dict:
    r = cl.post(
        f"{AC}/bills",
        {
            "supplier_id": supplier,
            "supplier_invoice_number": number,
            "bill_date": on,
            "lines": [
                {"description": "Work", "quantity": "1", "unit_price": value, "gst_rate": rate,
                 "hsn_sac": "995461"}
            ],
        },
    )  # fmt: skip
    assert r.status_code == 201, r.text
    return r.json()


def _deduct(cl: Client, bill: dict, section: str, on: str, **kw: object):  # noqa: ANN202
    return cl.post(
        f"{T}/deductions", {"bill_id": bill["id"], "section": section, "deducted_on": on, **kw}
    )


@pytest.mark.db
def test_deduct_deposit_and_report(new_client: Callable[[], Client], clean_db: str) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    acc = _books(a)
    ravi = _supplier(a, "Ravi Installers", gstin="27ABCPR1234F1Z5")
    bright = _supplier(a, "Bright Engineers", gstin="27AAACB1234F1Z5")
    local = _supplier(a, "Local Electrician")
    b1 = _bill(a, ravi["id"], "R-1", "2026-05-05", "100000")
    b2 = _bill(a, bright["id"], "BE-9", "2026-05-20", "50000")
    b3 = _bill(a, local["id"], "L-3", "2026-06-10", "10000", rate="0")

    r = _deduct(a, b1, "contractor", "2026-05-05")
    assert r.status_code == 201, r.text
    e1 = r.json()
    assert (e1["pan"], e1["rate"], e1["amount"], e1["payment_code"]) == (
        "ABCPR1234F", "1.000", "1000.00", "1023",
    )  # fmt: skip
    assert e1["number"] == "TDS/2026-27/00001" and e1["due_date"] == "2026-06-07"
    assert e1["base_amount"] == "100000.00"  # before GST
    je = a.get(f"{AC}/settlements?direction=out").json()
    tds_settlement = next(s for s in je if s["number"] == e1["number"])
    assert _jlines(a, tds_settlement["journal_entry_id"]) == {
        "2100": ("1000.00", "0.00"),
        "2300": ("0.00", "1000.00"),
    }
    bill = a.get(f"{AC}/bills/{b1['id']}").json()
    assert bill["balance"] == "117000.00"
    assert _deduct(a, b1, "contractor", "2026-05-06").json()["code"] == "tds_already_deducted"
    assert _deduct(a, b2, "professional", "2026-05-19").json()["code"] == "before_bill"
    e2 = _deduct(a, b2, "professional", "2026-05-31").json()
    assert (e2["rate"], e2["amount"]) == ("10.000", "5000.00")
    e3 = _deduct(a, b3, "technical", "2026-06-10").json()
    assert (e3["pan"], e3["rate"], e3["amount"]) == (None, "20.000", "2000.00")
    # A TDS settlement is cancelled on the TDS screen only.
    r = a.post(f"{AC}/settlements/{tds_settlement['id']}/cancel", {"reason": "test"})
    assert r.json()["code"] == "is_tds"

    reg = a.get(f"{T}/register?fy=2026-27&today=2026-06-20").json()
    assert [(m["period"], m["amount"], m["overdue"]) for m in reg["to_deposit"]] == [
        ("2026-05", "6000.00", True),
        ("2026-06", "2000.00", False),
    ]
    # Deposited late: 1.5% a month or part, May and June, on each deduction.
    ch = {
        "period": "2026-05",
        "paid_on": "2026-06-20",
        "bank_account_id": acc["bank"],
        "challan_number": "00012",
        "bsr_code": "0510308",
    }
    r = a.post(f"{T}/challans", ch)
    assert r.status_code == 201, r.text
    c = r.json()
    assert (c["amount"], c["interest"], c["entries"]) == ("6000.00", "180.00", 2)
    lines = _jlines(a, c["journal_entry_id"])
    assert lines["2300"] == ("6000.00", "0.00") and lines["1200"] == ("0.00", "6180.00")
    assert next(v for k, v in lines.items() if k not in ("2300", "1200")) == ("180.00", "0.00")
    assert a.post(f"{T}/challans", ch).json()["code"] == "nothing_to_deposit"
    assert a.post(f"{T}/entries/{e1['id']}/cancel", {}).json()["code"] == "tds_deposited"
    r = a.post(f"{T}/entries/{e3['id']}/cancel", {})
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert a.get(f"{AC}/bills/{b3['id']}").json()["balance"] == "10000.00"
    assert (
        a.post(f"{T}/challans", ch | {"period": "2026-06"}).json()["code"] == "nothing_to_deposit"
    )

    reg = a.get(f"{T}/register?fy=2026-27").json()
    assert (reg["deducted_total"], reg["deposited_total"]) == ("6000.00", "6000.00")
    assert reg["to_deposit"] == [] and len(reg["deducted"]) == 3

    r = a.get(f"{T}/returns/2026-27/Q1")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert [(x["Deductee"], x["PAN"], x["TDS"], x["Challan number"]) for x in rows] == [
        ("Ravi Installers", "ABCPR1234F", "1000.00", "00012"),
        ("Bright Engineers", "AAACB1234F", "5000.00", "00012"),
    ]
    assert len(list(csv.DictReader(io.StringIO(a.get(f"{T}/returns/2026-27/Q2").text)))) == 0
    assert a.get(f"{T}/register?fy=2026-28").status_code == 422


@pytest.mark.db
def test_tds_suffered_on_invoice(new_client: Callable[[], Client], clean_db: str) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    _books(a)
    cust = _customer(a, "Big Factory Ltd", gstin="27ABCDE1234F1Z5")
    inv = _issue(a, _draft(a, cust["id"], _line("Solar plant", "1", "100000", "18")))
    body = {"invoice_id": inv["id"], "section": "contractor", "deducted_on": "2026-05-20",
            "amount": "2000", "certificate": "ABCD1234"}  # fmt: skip
    r = a.post(f"{T}/suffered", body)
    assert r.status_code == 201, r.text
    e = r.json()
    assert (e["direction"], e["rate"], e["document_number"]) == ("suffered", "2.000", inv["number"])
    settlement = next(s for s in a.get(f"{AC}/settlements").json() if s["number"] == e["number"])
    assert _jlines(a, settlement["journal_entry_id"]) == {
        "1530": ("2000.00", "0.00"),
        "1300": ("0.00", "2000.00"),
    }
    assert a.get(f"{AC}/invoices/{inv['id']}").json()["balance"] == "116000.00"
    r = a.post(f"{T}/suffered", body | {"amount": "116001"})
    assert r.json()["code"] == "tds_exceeds_balance"
    reg = a.get(f"{T}/register?fy=2026-27").json()
    assert reg["suffered_total"] == "2000.00" and reg["to_deposit"] == []


@pytest.mark.db
def test_tds_isolation_roles_and_tier(new_client: Callable[[], Client], clean_db: str) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    _books(a)
    ravi = _supplier(a, "Ravi Installers", gstin="27ABCPR1234F1Z5")
    b1 = _bill(a, ravi["id"], "R-1", "2026-05-05", "100000")
    e1 = _deduct(a, b1, "contractor", "2026-05-05").json()
    b = signup(new_client, "b@example.com", "Org B")
    _books(b, gstin="27AABCB1234K1Z5", pan="AABCB1234K")
    assert _deduct(b, b1, "contractor", "2026-05-06").status_code == 404
    assert b.post(f"{T}/entries/{e1['id']}/cancel", {}).status_code == 404
    assert b.get(f"{T}/register?fy=2026-27").json()["deducted"] == []
    rows = list(csv.DictReader(io.StringIO(b.get(f"{T}/returns/2026-27/Q1").text)))
    assert rows == []

    sales = join(new_client, invite(a, "s@example.com", "sales"))
    assert sales.get(f"{T}/register?fy=2026-27").status_code == 403

    staff = signup(new_client, "ops@example.com", "Platform Ops")
    _make_admin(clean_db, staff)
    plan = _plan(staff, "starter", "0")
    assert staff.patch(f"{PL}/plans/{plan['id']}", {"is_default": True}).status_code == 200
    assert a.get(f"{T}/sections").status_code == 402
    assert _deduct(a, b1, "contractor", "2026-05-06").status_code == 402
