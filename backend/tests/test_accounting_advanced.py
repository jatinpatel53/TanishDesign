"""Advanced books (Phase 9.3): credit and debit notes, profit and loss, balance sheet, cash flow,
day book, year-end close and reopen; immutability, tiers, roles and tenant isolation."""

from collections.abc import Callable
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from tests.clients import Client, invite, join, signup
from tests.test_accounting import AC, _books, _jv
from tests.test_accounting_documents import INV, _customer, _draft, _issue, _line, _supplier
from tests.test_billing import PL, _make_admin, _plan
from tests.test_design import store  # noqa: F401 - in-memory file store fixture

pytestmark = pytest.mark.usefixtures("store")

NOTES = f"{AC}/notes"
D = Decimal


def _note(cl: Client, kind: str, doc: str, *lines: dict, on: str = "2026-06-01", **extra: object):  # noqa: ANN202
    return cl.post(
        NOTES,
        {
            "kind": kind,
            "document_id": doc,
            "note_date": on,
            "reason": "discount",
            "lines": list(lines),
            **extra,
        },
    )


def _nl(value: str, rate: str = "18", hsn: str | None = "8541") -> dict:
    return {"description": "Adjustment", "taxable_value": value, "gst_rate": rate, "hsn_sac": hsn}


def _jlines(cl: Client, entry_id: str) -> dict[str, tuple[str, str]]:
    je = cl.get(f"{AC}/journals/{entry_id}").json()
    return {ln["account_code"]: (ln["debit"], ln["credit"]) for ln in je["lines"]}


@pytest.mark.db
def test_credit_and_debit_notes(new_client: Callable[[], Client], clean_db: str) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    acc = _books(a)
    cust = _customer(a, "Sharma Residence", gstin="27ABCDE1234F1Z5")
    inv = _issue(a, _draft(a, cust["id"], _line("Solar system", "1", "100000", "18")))
    assert inv["total"] == "118000.00"
    r = a.post(
        f"{AC}/receipts",
        {
            "party_id": cust["id"],
            "settle_date": "2026-05-20",
            "amount": "50000",
            "mode": "upi",
            "account_id": acc["bank"],
        },
    )
    assert r.status_code == 201, r.text

    cn = _note(a, "credit", inv["id"], _nl("10000"))
    assert cn.status_code == 201, cn.text
    cn = cn.json()
    assert cn["number"] == "CN/2026-27/00001" and cn["document_number"] == inv["number"]
    assert (cn["cgst"], cn["sgst"], cn["igst"], cn["total"], cn["applied"]) == (
        "900.00", "900.00", "0.00", "11800.00", "11800.00",
    )  # fmt: skip
    assert _jlines(a, cn["journal_entry_id"]) == {
        "4100": ("10000.00", "0.00"),
        "2200": ("900.00", "0.00"),
        "2210": ("900.00", "0.00"),
        "1300": ("0.00", "11800.00"),
    }
    got = a.get(f"{INV}/{inv['id']}").json()
    assert (got["paid"], got["credited"], got["balance"]) == ("50000.00", "11800.00", "56200.00")

    # Never more than the invoice in all.
    too_much = _note(a, "credit", inv["id"], _nl("100000"))
    assert too_much.status_code == 422 and too_much.json()["code"] == "note_exceeds_document"
    # More than the open balance: the rest stays on the customer's account.
    cn2 = _note(a, "credit", inv["id"], _nl("60000"), on="2026-06-05").json()
    assert (cn2["total"], cn2["applied"]) == ("70800.00", "56200.00")
    got = a.get(f"{INV}/{inv['id']}").json()
    assert got["payment_status"] == "paid" and got["balance"] == "0.00"
    bal = next(r for r in a.get(f"{AC}/customers/balances").json() if r["party_id"] == cust["id"])
    assert (bal["billed"], bal["settled"], bal["balance"], bal["advance"]) == (
        "118000.00", "132600.00", "-14600.00", "14600.00",
    )  # fmt: skip
    st = a.get(f"{AC}/customers/{cust['id']}/statement").json()
    kinds = [ln["kind"] for ln in st["lines"]]
    assert kinds == ["invoice", "receipt", "credit_note", "credit_note"]
    assert st["closing"] == "-14600.00"
    g = a.get(f"{AC}/reports/gst-summary").json()
    assert g["output"]["cgst"] == str(D("9000") - D("900") - D("5400")) + ".00"
    row18 = next(r for r in g["output_by_rate"] if D(r["rate"]) == 18)
    assert row18["taxable"] == "30000.00"
    # The invoice cannot be cancelled under its notes.
    assert a.post(f"{INV}/{inv['id']}/cancel", {"reason": "x" * 5}).json()["code"] in (
        "invoice_has_receipts",
        "invoice_has_notes",
    )
    # Cancelling a note reverses it and reopens the invoice.
    r = a.post(f"{NOTES}/{cn2['id']}/cancel", {"reason": "issued in error"})
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert a.post(f"{NOTES}/{cn2['id']}/cancel", {"reason": "again"}).status_code == 409
    assert a.get(f"{INV}/{inv['id']}").json()["balance"] == "56200.00"
    assert [n["number"] for n in a.get(f"{NOTES}?kind=credit").json()] == [
        cn2["number"],
        cn["number"],
    ]

    # Debit note to a supplier: reverses cost and the input credit claimed on the bill.
    sup = _supplier(a, "Pune Solar Traders", gstin="27AAACP1234F1Z5")
    bill = a.post(
        f"{AC}/bills",
        {
            "supplier_id": sup["id"],
            "supplier_invoice_number": "PST/9",
            "bill_date": "2026-05-05",
            "lines": [
                {"description": "Panels", "quantity": "1", "unit_price": "50000",
                 "gst_rate": "18", "hsn_sac": "8541"},
            ],
        },
    ).json()  # fmt: skip
    assert bill["itc_claimed"] is True
    dn = _note(a, "debit", bill["id"], _nl("5000"), reason="return")
    assert dn.status_code == 201, dn.text
    dn = dn.json()
    assert dn["number"] == "DN/2026-27/00001" and dn["gst_adjusted"] is True
    assert _jlines(a, dn["journal_entry_id"]) == {
        "2100": ("5900.00", "0.00"),
        "5100": ("0.00", "5000.00"),
        "1500": ("0.00", "450.00"),
        "1510": ("0.00", "450.00"),
    }
    got = a.get(f"{AC}/bills/{bill['id']}").json()
    assert (got["credited"], got["balance"]) == ("5900.00", "53100.00")
    assert a.post(f"{AC}/bills/{bill['id']}/cancel", {"reason": "wrong"}).json()["code"] == (
        "bill_has_notes"
    )
    g = a.get(f"{AC}/reports/gst-summary").json()
    assert g["input"]["cgst"] == "4050.00"

    # The wrong kind of document, a draft, a date before the document.
    assert _note(a, "credit", bill["id"], _nl("1")).json()["code"] == "invoice_not_found"
    draft = _draft(a, cust["id"], _line("x", "1", "100", "18"))
    assert _note(a, "credit", draft["id"], _nl("1")).json()["code"] == "invoice_not_issued"
    early = _note(a, "credit", inv["id"], _nl("1"), on="2026-05-01")
    assert early.json()["code"] == "note_before_document"
    assert _note(a, "credit", inv["id"], _nl("1", rate="13")).json()["code"] == "invalid_gst_rate"

    # The database keeps posted notes and their lines as they are.
    with create_engine(clean_db).begin() as c, pytest.raises(DBAPIError):
        c.execute(text("UPDATE adjustment_notes SET total = 1 WHERE id = :i"), {"i": cn["id"]})
    with create_engine(clean_db).begin() as c, pytest.raises(DBAPIError):
        c.execute(text("DELETE FROM adjustment_note_lines WHERE note_id = :i"), {"i": cn["id"]})

    tb = a.get(f"{AC}/reports/trial-balance?as_of=2027-03-31").json()
    assert tb["total_debit"] == tb["total_credit"]


@pytest.mark.db
def test_statements_and_year_close(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    acc = _books(a, books_start="2025-04-01")
    assert (
        _jv(
            a, "2025-04-01", (acc["bank"], "500000", "0"), (acc["capital"], "0", "500000")
        ).status_code
        == 201
    )  # noqa: E501
    cust = _customer(a, "Sharma Residence", gstin="27ABCDE1234F1Z5")
    inv = _issue(
        a, _draft(a, cust["id"], _line("Solar system", "1", "100000", "18"),
                  invoice_date="2025-06-10")
    )  # fmt: skip
    r = a.post(
        f"{AC}/receipts",
        {
            "party_id": cust["id"],
            "settle_date": "2025-07-01",
            "amount": inv["total"],
            "mode": "bank_transfer",
            "account_id": acc["bank"],
        },
    )
    assert r.status_code == 201, r.text
    r = a.post(
        f"{AC}/expenses",
        {
            "expense_date": "2025-08-01",
            "account_id": acc["5600"],
            "paid_from_account_id": acc["bank"],
            "amount": "20000",
        },
    )
    assert r.status_code == 201, r.text
    assert (
        _jv(a, "2025-09-01", (acc["1700"], "100000", "0"), (acc["bank"], "0", "100000")).status_code
        == 201
    )  # noqa: E501

    fy = "date_from=2025-04-01&date_to=2026-03-31"
    pl = a.get(f"{AC}/reports/profit-and-loss?{fy}").json()
    assert (pl["total_income"], pl["total_expenses"], pl["profit"]) == (
        "100000.00", "20000.00", "80000.00",
    )  # fmt: skip
    assert [g["name"] for g in pl["income"]] == ["Revenue from operations"]

    bs = a.get(f"{AC}/reports/balance-sheet?as_of=2026-03-31").json()
    assert bs["balanced"] is True
    assert (bs["total_assets"], bs["total_liabilities"], bs["total_equity"]) == (
        "598000.00", "18000.00", "580000.00",
    )  # fmt: skip
    assert bs["unclosed_profit"] == "80000.00"

    cf = a.get(f"{AC}/reports/cash-flow?{fy}").json()
    assert (cf["opening"], cf["closing"]) == ("0.00", "498000.00")
    assert (cf["net_operating"], cf["net_investing"], cf["net_financing"]) == (
        "98000.00", "-100000.00", "500000.00",
    )  # fmt: skip

    day = a.get(f"{AC}/reports/day-book?date_from=2025-06-10").json()
    assert len(day) == 1 and day[0]["number"] == inv["number"] and len(day[0]["lines"]) == 4

    st = a.get(f"{AC}/year-close").json()
    assert st["closed"] == [] and st["next_to_close"] == "2025-26"
    assert a.post(f"{AC}/year-close", {"fiscal_year": "2026-27"}).json()["code"] == (
        "year_not_over"
    )
    assert a.post(f"{AC}/year-close", {"fiscal_year": "2025-27"}).status_code == 422
    c = a.post(f"{AC}/year-close", {"fiscal_year": "2025-26"})
    assert c.status_code == 201, c.text
    c = c.json()
    assert c["profit"] == "80000.00" and c["journal_number"] == "YC/2025-26/00001"
    assert _jlines(a, c["journal_entry_id"])["3200"] == ("0.00", "80000.00")
    assert a.get(f"{AC}/settings").json()["lock_date"] == "2026-03-31"
    # The year's P&L still shows its trading; the balance sheet now carries retained earnings.
    assert a.get(f"{AC}/reports/profit-and-loss?{fy}").json()["profit"] == "80000.00"
    bs = a.get(f"{AC}/reports/balance-sheet?as_of=2026-03-31").json()
    assert bs["balanced"] is True and bs["unclosed_profit"] == "0.00"
    re_ = next(g for g in bs["equity"] if g["name"] == "Reserves and surplus")
    assert re_["amount"] == "80000.00"
    locked = _jv(a, "2026-03-15", (acc["cash"], "1", "0"), (acc["bank"], "0", "1"))
    assert locked.status_code == 409
    assert a.post(f"{AC}/year-close", {"fiscal_year": "2025-26"}).json()["code"] == "year_closed"
    assert a.get(f"{AC}/year-close").json()["next_to_close"] is None

    # Only the owner reopens; reopening reverses the closing entry and unlocks the year.
    admin = join(new_client, invite(a, "admin@example.com", "admin"))
    assert admin.post(f"{AC}/year-close/2025-26/reopen").json()["code"] == "owner_only"
    r = a.post(f"{AC}/year-close/2025-26/reopen")
    assert r.status_code == 200, r.text
    assert r.json()["closed"] == [] and r.json()["lock_date"] == "2026-03-30"
    bs = a.get(f"{AC}/reports/balance-sheet?as_of=2026-03-31").json()
    assert bs["balanced"] is True and bs["unclosed_profit"] == "80000.00"
    assert a.get(f"{AC}/reports/profit-and-loss?{fy}").json()["profit"] == "80000.00"
    assert a.post(f"{AC}/year-close/2025-26/reopen").status_code == 404
    again = a.post(f"{AC}/year-close", {"fiscal_year": "2025-26"})
    assert again.status_code == 201 and again.json()["journal_number"] == "YC/2025-26/00002"
    tb = a.get(f"{AC}/reports/trial-balance?as_of=2026-03-31").json()
    assert tb["total_debit"] == tb["total_credit"]


@pytest.mark.db
def test_advanced_tier_roles_and_isolation(new_client: Callable[[], Client], clean_db: str) -> None:
    staff = signup(new_client, "ops@example.com", "Platform Ops")
    _make_admin(clean_db, staff)
    plan = _plan(staff, "starter", "0")
    assert staff.patch(f"{PL}/plans/{plan['id']}", {"is_default": True}).status_code == 200
    a = signup(new_client, "a@example.com", "Org A")
    _books(a)
    cust = _customer(a, "Sharma Residence", gstin="27ABCDE1234F1Z5")
    inv = _issue(a, _draft(a, cust["id"], _line("Solar system", "1", "100000", "18")))
    for resp in (
        _note(a, "credit", inv["id"], _nl("100")),
        a.get(NOTES),
        a.get(f"{AC}/reports/profit-and-loss"),
        a.get(f"{AC}/reports/balance-sheet"),
        a.get(f"{AC}/reports/cash-flow"),
        a.get(f"{AC}/reports/day-book"),
        a.get(f"{AC}/year-close"),
        a.post(f"{AC}/year-close", {"fiscal_year": "2025-26"}),
    ):
        assert resp.status_code == 402, resp.text
        assert resp.json()["details"]["required_tier"] == "advanced"
    assert a.get(f"{AC}/status").json()["features"]["notes"] is False
    assert (
        staff.patch(f"{PL}/plans/{plan['id']}", {"accounting_tier": "advanced"}).status_code == 200
    )  # noqa: E501
    cn = _note(a, "credit", inv["id"], _nl("100"))
    assert cn.status_code == 201, cn.text
    cn = cn.json()

    sales = join(new_client, invite(a, "s@example.com", "sales"))
    assert _note(sales, "credit", inv["id"], _nl("100")).status_code == 403
    assert sales.get(f"{AC}/reports/profit-and-loss").status_code == 403
    assert sales.post(f"{AC}/year-close", {"fiscal_year": "2025-26"}).status_code == 403

    b = signup(new_client, "b@example.com", "Org B")
    _books(b)
    assert b.get(f"{NOTES}/{cn['id']}").status_code == 404
    assert b.get(NOTES).json() == []
    assert b.post(f"{NOTES}/{cn['id']}/cancel", {"reason": "not mine"}).status_code == 404
    assert _note(b, "credit", inv["id"], _nl("100")).json()["code"] == "invoice_not_found"
    assert b.get(f"{AC}/reports/profit-and-loss").json()["total_income"] == "0.00"
    assert b.get(f"{AC}/reports/day-book?date_from=2026-05-10").json() == []
    assert a.get(f"{NOTES}/{cn['id']}").status_code == 200
