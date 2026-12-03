"""Basic accounting (Phase 9.2): GST invoices, receipts, supplier bills, payments, expenses,
balances with ageing, cash book, registers, GST summary, project profit; immutability, tiers,
roles and tenant isolation."""

from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from tests.clients import Client, invite, join, signup
from tests.test_accounting import AC, SETUP, _books
from tests.test_billing import PL, _make_admin, _plan
from tests.test_design import store  # noqa: F401 - in-memory file store fixture

pytestmark = pytest.mark.usefixtures("store")

INV = f"{AC}/invoices"
D = Decimal


def _customer(cl: Client, name: str, **extra: Any) -> dict:
    r = cl.post("/api/v1/customers", {"name": name, **extra})
    assert r.status_code == 201, r.text
    return r.json()


def _supplier(cl: Client, name: str, **extra: Any) -> dict:
    r = cl.post("/api/v1/sourcing/suppliers", {"name": name, **extra})
    assert r.status_code == 201, r.text
    return r.json()


def _line(
    desc: str, qty: str, price: str, rate: str, hsn: str | None = "8541", **extra: Any
) -> dict:
    return {
        "description": desc,
        "quantity": qty,
        "unit_price": price,
        "gst_rate": rate,
        "hsn_sac": hsn,
        **extra,
    }


def _draft(cl: Client, customer: str, *lines: dict, **extra: Any) -> dict:
    r = cl.post(
        INV,
        {"customer_id": customer, "invoice_date": "2026-05-10", "lines": list(lines), **extra},
    )
    assert r.status_code == 201, r.text
    return r.json()


def _issue(cl: Client, inv: dict) -> dict:
    r = cl.post(f"{INV}/{inv['id']}/issue")
    assert r.status_code == 200, r.text
    return r.json()


def _tb(cl: Client) -> dict[str, tuple[D, D]]:
    tb = cl.get(f"{AC}/reports/trial-balance?as_of=2027-03-31").json()
    assert tb["total_debit"] == tb["total_credit"]
    return {r["code"]: (D(r["debit"]), D(r["credit"])) for r in tb["rows"]}


@pytest.mark.db
def test_invoice_gst_issue_receipts_and_cancel(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    acc = _books(a)
    local = _customer(a, "Sharma Residence", gstin="27ABCDE1234F1Z5")
    other = _customer(a, "Bengaluru Mills", gstin="29ABCDE1234F1Z5")

    inv = _draft(
        a,
        local["id"],
        _line("Solar module 550 W", "16", "11500", "5"),
        _line("Installation", "1", "25000.50", "18", hsn="9954", discount_percent="10"),
        due_date="2026-05-25",
    )
    assert inv["status"] == "draft" and inv["number"] is None and inv["kind"] == "tax_invoice"
    assert inv["place_of_supply"] == "27" and inv["supply_type"] == "intra"
    l1, l2 = inv["lines"]
    assert (l1["taxable_value"], l1["cgst"], l1["sgst"], l1["igst"]) == (
        "184000.00",
        "4600.00",
        "4600.00",
        "0.00",
    )
    assert (l2["taxable_value"], l2["cgst"]) == ("22500.45", "2025.04")
    assert (inv["subtotal"], inv["cgst"], inv["round_off"], inv["total"]) == (
        "206500.45",
        "6625.04",
        "0.47",
        "219751.00",
    )
    assert inv["payment_status"] == "draft"
    bad = a.post(
        INV,
        {
            "customer_id": local["id"],
            "invoice_date": "2026-05-10",
            "lines": [_line("x", "1", "1", "13")],
        },
    )
    assert bad.json()["code"] == "invalid_gst_rate"

    # A tax invoice needs HSN/SAC on every line.
    no_hsn = _draft(a, local["id"], _line("Misc", "1", "100", "18", hsn=None))
    assert a.post(f"{INV}/{no_hsn['id']}/issue").json()["code"] == "hsn_required"
    assert a.delete(f"{INV}/{no_hsn['id']}").status_code == 204

    issued = _issue(a, inv)
    assert issued["number"] == "INV/2026-27/00001" and issued["status"] == "issued"
    # Due 25 May 2026, so it is already overdue.
    assert issued["payment_status"] == "overdue" and issued["balance"] == "219751.00"
    je = a.get(f"{AC}/journals/{issued['journal_entry_id']}").json()
    assert je["number"] == "INV/2026-27/00001" and je["source_type"] == "invoice"
    tb = _tb(a)
    assert tb["1300"] == (D("219751.00"), 0) and tb["4100"] == (0, D("206500.45"))
    assert tb["2200"] == (0, D("6625.04")) and tb["2210"] == (0, D("6625.04"))
    assert tb["6400"] == (0, D("0.47"))
    # Issued invoices are frozen.
    body = {
        "customer_id": local["id"],
        "invoice_date": "2026-05-10",
        "lines": [_line("x", "1", "1", "5")],
    }
    assert a.put(f"{INV}/{inv['id']}", body).json()["code"] == "invoice_not_draft"
    assert a.delete(f"{INV}/{inv['id']}").json()["code"] == "invoice_not_draft"
    assert a.post(f"{INV}/{inv['id']}/issue").json()["code"] == "invoice_not_draft"

    # Inter-state: IGST.
    inter = _issue(a, _draft(a, other["id"], _line("Inverter", "1", "50000", "18")))
    assert (
        inter["supply_type"] == "inter" and inter["igst"] == "9000.00" and inter["cgst"] == "0.00"
    )
    assert inter["number"] == "INV/2026-27/00002"

    # Receipts: oldest first, then the rest is an advance.
    r = a.post(
        f"{AC}/receipts",
        {
            "party_id": local["id"],
            "settle_date": "2026-05-20",
            "amount": "100000",
            "mode": "upi",
            "account_id": acc["bank"],
        },
    )
    assert r.status_code == 201, r.text
    rc1 = r.json()
    assert rc1["number"] == "RCT/2026-27/00001" and rc1["allocated"] == "100000.00"
    got = a.get(f"{INV}/{inv['id']}").json()
    assert got["paid"] == "100000.00" and got["balance"] == "119751.00"
    assert a.post(f"{INV}/{inv['id']}/cancel", {"reason": "wrong"}).json()["code"] == (
        "invoice_has_receipts"
    )
    rc2 = a.post(
        f"{AC}/receipts",
        {
            "party_id": local["id"],
            "settle_date": "2026-05-28",
            "amount": "150000",
            "mode": "bank_transfer",
            "account_id": acc["bank"],
            "reference": "NEFT 991",
        },
    ).json()
    assert rc2["allocated"] == "119751.00" and rc2["unallocated"] == "30249.00"
    assert a.get(f"{INV}/{inv['id']}").json()["payment_status"] == "paid"
    bal = {b["name"]: b for b in a.get(f"{AC}/customers/balances?as_of=2026-06-30").json()}
    assert bal["Sharma Residence"]["balance"] == "-30249.00"
    assert bal["Sharma Residence"]["advance"] == "30249.00"
    # The inter-state invoice is 30 days overdue at 30 June (due = invoice date 10 May: 51 days).
    assert bal["Bengaluru Mills"]["ageing"]["31_60"] == "59000.00"
    # Explicit allocation cannot exceed what is due.
    over = a.post(
        f"{AC}/receipts",
        {
            "party_id": other["id"],
            "settle_date": "2026-05-28",
            "amount": "70000",
            "mode": "cash",
            "account_id": acc["cash"],
            "allocations": [{"document_id": inter["id"], "amount": "60000"}],
        },
    )
    assert over.json()["code"] == "over_allocation"
    wrong = a.post(
        f"{AC}/receipts",
        {
            "party_id": other["id"],
            "settle_date": "2026-05-28",
            "amount": "10",
            "mode": "cash",
            "account_id": acc["cash"],
            "allocations": [{"document_id": inv["id"], "amount": "10"}],
        },
    )
    assert wrong.json()["code"] == "document_not_open"
    # Receipts go to a bank or cash account only.
    r = a.post(
        f"{AC}/receipts",
        {
            "party_id": other["id"],
            "settle_date": "2026-05-28",
            "amount": "10",
            "mode": "cash",
            "account_id": acc["sales"],
        },
    )
    assert r.json()["code"] == "wrong_account"

    # Cancelling the second receipt frees what it settled.
    r = a.post(
        f"{AC}/settlements/{rc2['id']}/cancel", {"reason": "Bounced", "cancel_date": "2026-06-01"}
    )
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert a.get(f"{INV}/{inv['id']}").json()["balance"] == "119751.00"

    # Cancel the unpaid inter-state invoice: reversed in the ledger.
    r = a.post(
        f"{INV}/{inter['id']}/cancel", {"reason": "Order cancelled", "cancel_date": "2026-05-11"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "cancelled" and r.json()["payment_status"] == "cancelled"
    tb = _tb(a)
    assert "2220" not in tb  # IGST fully reversed
    assert tb["1300"] == (D("119751.00"), 0)
    assert tb["1200"] == (D("100000.00"), 0)

    pdf = a.c.get(f"{INV}/{inv['id']}/pdf", headers=a._h())
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    listed = a.get(f"{INV}?status=issued").json()
    assert [i["number"] for i in listed] == ["INV/2026-27/00001"]


@pytest.mark.db
def test_bills_expenses_payments_and_reports(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    acc = _books(a)
    proj_customer = _customer(a, "Patil", gstin="27PQRST1234F1Z5")
    site = a.post(f"/api/v1/customers/{proj_customer['id']}/sites", {"name": "Roof"}).json()
    proj = a.post("/api/v1/projects", {"site_id": site["id"], "assumptions": {}}).json()
    local = _supplier(a, "Pune Solar Traders", gstin="27AAACP1234F1Z5")
    noreg = _supplier(a, "Local Hardware")

    bill = a.post(
        f"{AC}/bills",
        {
            "supplier_id": local["id"],
            "supplier_invoice_number": "PST/551",
            "bill_date": "2026-05-05",
            "due_date": "2026-06-04",
            "project_id": proj["id"],
            "lines": [
                {
                    "description": "Mounting structure",
                    "quantity": "10",
                    "unit_price": "1000",
                    "gst_rate": "18",
                    "hsn_sac": "7308",
                }
            ],
        },
    )
    assert bill.status_code == 201, bill.text
    bill = bill.json()
    assert bill["number"] == "BILL/2026-27/00001" and bill["itc_claimed"] is True
    assert (bill["cgst"], bill["sgst"], bill["total"]) == ("900.00", "900.00", "11800.00")
    dup = a.post(
        f"{AC}/bills",
        {
            "supplier_id": local["id"],
            "supplier_invoice_number": "PST/551",
            "bill_date": "2026-05-05",
            "lines": [{"description": "x", "quantity": "1", "unit_price": "1", "gst_rate": "0"}],
        },
    )
    assert dup.status_code == 409 and dup.json()["code"] == "bill_exists"
    # Without the vendor's GSTIN there is no input credit; the GST is part of the cost.
    nb = a.post(
        f"{AC}/bills",
        {
            "supplier_id": noreg["id"],
            "supplier_invoice_number": "77",
            "bill_date": "2026-05-06",
            "itc_claimed": True,
            "lines": [
                {"description": "Bolts", "quantity": "1", "unit_price": "1000", "gst_rate": "18"}
            ],
        },
    )
    assert nb.json()["code"] == "itc_not_allowed"
    nb = a.post(
        f"{AC}/bills",
        {
            "supplier_id": noreg["id"],
            "supplier_invoice_number": "77",
            "bill_date": "2026-05-06",
            "lines": [
                {
                    "description": "Bolts",
                    "quantity": "1",
                    "unit_price": "1000",
                    "gst_rate": "18",
                    "account_id": acc["5300"],
                }
            ],
        },
    ).json()
    assert nb["itc_claimed"] is False and nb["total"] == "1180.00"

    exp = a.post(
        f"{AC}/expenses",
        {
            "expense_date": "2026-05-07",
            "account_id": acc["5600"],
            "paid_from_account_id": acc["bank"],
            "amount": "25000",
            "gst_rate": "18",
            "vendor_name": "Landlord LLP",
            "vendor_gstin": "29AAACL1234F1Z5",
            "vendor_invoice_number": "R-5",
        },
    )
    assert exp.status_code == 201, exp.text
    exp = exp.json()
    assert exp["supply_type"] == "inter" and exp["igst"] == "4500.00" and exp["total"] == "29500.00"
    fuel = a.post(
        f"{AC}/expenses",
        {
            "expense_date": "2026-05-08",
            "account_id": acc["5800"],
            "paid_from_account_id": acc["cash"],
            "amount": "2000",
            "project_id": proj["id"],
        },
    ).json()
    assert fuel["itc_claimed"] is False and fuel["total"] == "2000.00"
    bad = a.post(
        f"{AC}/expenses",
        {
            "expense_date": "2026-05-08",
            "account_id": acc["5800"],
            "paid_from_account_id": acc["5600"],
            "amount": "1",
        },
    )
    assert bad.json()["code"] == "wrong_account"

    pay = a.post(
        f"{AC}/supplier-payments",
        {
            "party_id": local["id"],
            "settle_date": "2026-05-15",
            "amount": "5000",
            "mode": "bank_transfer",
            "account_id": acc["bank"],
        },
    ).json()
    assert pay["number"] == "PAY/2026-27/00001" and pay["allocated"] == "5000.00"
    assert a.get(f"{AC}/bills/{bill['id']}").json()["balance"] == "6800.00"
    assert a.post(f"{AC}/bills/{bill['id']}/cancel", {"reason": "dup"}).json()["code"] == (
        "bill_has_payments"
    )
    sup = {b["name"]: b for b in a.get(f"{AC}/suppliers/balances?as_of=2026-06-30").json()}
    assert sup["Pune Solar Traders"]["balance"] == "6800.00"
    assert sup["Pune Solar Traders"]["ageing"]["1_30"] == "6800.00"
    assert sup["Local Hardware"]["balance"] == "1180.00"

    sale = _issue(
        a,
        _draft(
            a,
            proj_customer["id"],
            _line("Solar system 3 kW", "1", "150000", "5"),
            project_id=proj["id"],
        ),
    )
    assert sale["project_id"] == proj["id"] and sale["cgst"] == "3750.00"
    rc = a.post(
        f"{AC}/receipts",
        {
            "party_id": proj_customer["id"],
            "settle_date": "2026-05-20",
            "amount": "50000",
            "mode": "cheque",
            "account_id": acc["bank"],
            "allocations": [],
        },
    ).json()
    assert rc["allocated"] == "0.00" and rc["unallocated"] == "50000.00"

    g = a.get(f"{AC}/reports/gst-summary?date_from=2026-05-01&date_to=2026-05-31").json()
    assert g["output"] == {"cgst": "3750.00", "sgst": "3750.00", "igst": "0.00"}
    assert g["input"] == {"cgst": "900.00", "sgst": "900.00", "igst": "4500.00"}
    assert g["net_payable"] == "1200.00"
    assert [(r["rate"], r["taxable"]) for r in g["output_by_rate"]] == [("5.00", "150000.00")]

    pp = a.get(f"{AC}/reports/project-profit").json()
    assert len(pp) == 1 and pp[0]["project_id"] == proj["id"]
    assert (pp[0]["income"], pp[0]["costs"], pp[0]["profit"]) == (
        "150000.00",
        "12000.00",
        "138000.00",
    )
    assert pp[0]["margin_percent"] == "92.0"

    cb = a.get(f"{AC}/cash-book/{acc['bank']}?date_from=2026-05-01&date_to=2026-05-31").json()
    assert (
        cb["opening"] == "0.00"
        and cb["closing"] == str(D("50000") - D("29500") - D("5000")) + ".00"
    )
    assert [r["number"] for r in cb["rows"]] == [
        "EXP/2026-27/00001",
        "PAY/2026-27/00001",
        "RCT/2026-27/00001",
    ]
    assert a.get(f"{AC}/cash-book/{acc['sales']}").json()["code"] == "not_bank_or_cash"

    reg = a.get(f"{AC}/reports/purchase-register?date_from=2026-05-01&date_to=2026-05-31").json()
    assert reg["totals"]["Total"] == "12980.00" and len(reg["rows"]) == 2
    csv = a.c.get(f"{AC}/reports/sales-register?format=csv", headers=a._h())
    assert csv.status_code == 200 and "text/csv" in csv.headers["content-type"]
    assert csv.text.lstrip("﻿").startswith("Date,Number,Customer,GSTIN")
    exp_reg = a.get(f"{AC}/reports/expense-register").json()
    assert exp_reg["totals"]["Total"] == "31500.00"
    stmt = a.get(f"{AC}/customers/{proj_customer['id']}/statement").json()
    assert [(x["kind"], x["balance"]) for x in stmt["lines"]] == [
        ("invoice", "157500.00"),
        ("receipt", "107500.00"),
    ]

    # Cancelling an expense reverses it.
    r = a.post(f"{AC}/expenses/{fuel['id']}/cancel", {"reason": "duplicate"})
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert a.post(f"{AC}/expenses/{fuel['id']}/cancel", {"reason": "again"}).status_code == 409
    tb = _tb(a)
    assert "1100" not in tb  # the cash expense was reversed


@pytest.mark.db
def test_invoice_from_bom_and_milestones(new_client: Callable[[], Client]) -> None:
    from tests.test_boms import _create, _ready

    s = _ready(new_client)
    a, p = s["owner"], s["project"]
    acc = _books(a)
    assert acc
    bom = _create(a, p)
    r = a.post(f"{INV}/from-bom", {"bom_id": bom["id"], "invoice_date": "2026-05-10"})
    assert r.status_code == 409 and r.json()["code"] == "bom_not_released"
    bom = a.post(
        f"/api/v1/projects/{p['id']}/boms/{bom['id']}/tax",
        {"lock_version": bom["lock_version"], "tax_rate_percent": "12"},
    ).json()
    bom = a.post(
        f"/api/v1/projects/{p['id']}/boms/{bom['id']}/release",
        {"lock_version": bom["lock_version"]},
    ).json()
    assert bom["status"] == "released"
    r = a.post(
        f"{INV}/from-bom", {"bom_id": bom["id"], "invoice_date": "2026-05-10", "percent": "30"}
    )
    assert r.status_code == 201, r.text
    inv = r.json()
    assert inv["project_id"] == p["id"] and inv["bom_id"] == bom["id"]
    assert len(inv["lines"]) == 2 and "(30% of BOM 1)" in inv["lines"][0]["description"]
    # 30% of the BOM's net (16 x 11200 + 52678.57), 12% GST.
    net = D(bom["totals"]["net"])
    assert abs(D(inv["subtotal"]) - net * D("0.3")) < D("0.05")
    assert inv["lines"][0]["gst_rate"] == "12.00"


@pytest.mark.db
def test_composition_business_issues_bill_of_supply(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    _books(a, gst_registration="composition")
    c = _customer(a, "Joshi")
    r = a.post(
        INV,
        {
            "customer_id": c["id"],
            "invoice_date": "2026-05-10",
            "lines": [_line("Panel", "1", "100", "5")],
        },
    )
    assert r.json()["code"] == "no_gst_on_bill_of_supply"
    inv = _issue(a, _draft(a, c["id"], _line("Panel", "2", "100.40", "0", hsn=None)))
    assert inv["kind"] == "bill_of_supply" and inv["total"] == "201.00"
    pdf = a.c.get(f"{INV}/{inv['id']}/pdf", headers=a._h())
    assert pdf.content.startswith(b"%PDF")


@pytest.mark.db
def test_documents_tiers_roles_and_isolation(
    new_client: Callable[[], Client], clean_db: str
) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    acc = _books(a)
    c = _customer(a, "Sharma", gstin="27ABCDE1234F1Z5")
    inv = _issue(a, _draft(a, c["id"], _line("Panel", "1", "1000", "5")))
    sales = join(new_client, invite(a, "s@example.com", "sales"))
    d = _draft(sales, c["id"], _line("Panel", "1", "1000", "5"))
    assert sales.post(f"{INV}/{d['id']}/issue").status_code == 403
    assert sales.get(f"{AC}/customers/balances").status_code == 403
    eng = join(new_client, invite(a, "e@example.com", "engineer"))
    assert eng.get(INV).status_code == 403
    proc = join(new_client, invite(a, "p@example.com", "procurement"))
    sup = _supplier(a, "Sun Traders")
    bill = {
        "supplier_id": sup["id"],
        "supplier_invoice_number": "1",
        "bill_date": "2026-05-05",
        "lines": [{"description": "x", "quantity": "1", "unit_price": "10", "gst_rate": "0"}],
    }
    assert proc.post(f"{AC}/bills", bill).status_code == 201

    b = signup(new_client, "b@example.com", "Org B")
    b_acc = _books(b)
    assert b.get(f"{INV}/{inv['id']}").status_code == 404
    assert b.get(f"{INV}/{inv['id']}/pdf").status_code == 404
    assert b.post(f"{INV}/{inv['id']}/cancel", {"reason": "mine"}).status_code == 404
    assert (
        b.post(
            INV,
            {
                "customer_id": c["id"],
                "invoice_date": "2026-05-10",
                "lines": [_line("x", "1", "1", "5")],
            },
        ).json()["code"]
        == "customer_not_found"
    )
    r = b.post(
        f"{AC}/receipts",
        {
            "party_id": c["id"],
            "settle_date": "2026-05-20",
            "amount": "1",
            "mode": "cash",
            "account_id": b_acc["cash"],
        },
    )
    assert r.json()["code"] == "customer_not_found"
    r = a.post(
        f"{AC}/receipts",
        {
            "party_id": c["id"],
            "settle_date": "2026-05-20",
            "amount": "1",
            "mode": "cash",
            "account_id": b_acc["cash"],
        },
    )
    assert r.json()["code"] == "account_not_found"
    assert b.get(f"{AC}/bills").json() == [] and b.get(INV).json() == []
    assert b.get(f"{AC}/customers/balances").json() == []

    # The database refuses changes to issued documents and over-allocation.
    eng_ = create_engine(clean_db)
    with pytest.raises(DBAPIError, match="cannot change"), eng_.begin() as conn:
        conn.execute(text("UPDATE sales_invoices SET notes = 'x' WHERE status = 'issued'"))
    with pytest.raises(DBAPIError, match="cannot change"), eng_.begin() as conn:
        conn.execute(
            text("UPDATE sales_invoice_lines SET unit_price = 1 WHERE invoice_id = :i"),
            {"i": inv["id"]},
        )
    with pytest.raises(DBAPIError, match="cancel it instead"), eng_.begin() as conn:
        conn.execute(text("DELETE FROM supplier_bills"))
    with pytest.raises(DBAPIError, match="when the payment is recorded"), eng_.begin() as conn:
        s_id = a.post(
            f"{AC}/receipts",
            {
                "party_id": c["id"],
                "settle_date": "2026-05-20",
                "amount": "5000",
                "mode": "cash",
                "account_id": acc["cash"],
                "allocations": [],
            },
        ).json()["id"]
        conn.execute(
            text(
                "INSERT INTO settlement_allocations (organization_id, settlement_id, invoice_id, "
                "amount) SELECT organization_id, :s, :i, 5000 FROM settlements WHERE id = :s"
            ),
            {"s": s_id, "i": inv["id"]},
        )

    # Plan tiers: a plan without accounting refuses documents.
    staff = signup(new_client, "ops@example.com", "Platform Ops")
    _make_admin(clean_db, staff)
    plan = _plan(staff, "free", "0", accounting_tier="none")
    staff.patch(f"{PL}/plans/{plan['id']}", {"is_default": True})
    r = a.get(INV)
    assert r.status_code == 402 and r.json()["details"]["required_tier"] == "basic"
    assert (
        a.post(
            f"{AC}/receipts",
            {
                "party_id": c["id"],
                "settle_date": "2026-05-20",
                "amount": "1",
                "mode": "cash",
                "account_id": acc["cash"],
            },
        ).status_code
        == 402
    )
    assert SETUP
