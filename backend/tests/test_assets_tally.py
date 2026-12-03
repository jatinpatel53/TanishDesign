"""Fixed assets and depreciation, and the Tally export (Phase 9.6a)."""

import xml.etree.ElementTree as ET
from collections.abc import Callable
from datetime import date
from decimal import Decimal

import pytest

from app.accounting.assets import charge
from app.db.models import FixedAsset
from tests.clients import Client, invite, join, signup
from tests.test_accounting import AC, _books, _jv
from tests.test_accounting_advanced import _jlines
from tests.test_accounting_documents import _customer, _draft, _issue, _line
from tests.test_billing import PL, _make_admin, _plan
from tests.test_design import store  # noqa: F401 - in-memory file store fixture

pytestmark = pytest.mark.usefixtures("store")

FA = f"{AC}/assets"
D = Decimal


def _asset(**kw: object) -> FixedAsset:
    base: dict[str, object] = {
        "cost": D("100000"),
        "salvage": D("0"),
        "method": "wdv",
        "rate": D("10"),
        "opening_depreciation": D("0"),
        "depreciated": D("0"),
        "depreciated_through": None,
        "put_to_use": date(2026, 4, 1),
        "status": "active",
    }
    return FixedAsset(**(base | kw))


def test_depreciation_maths() -> None:
    # WDV falls year by year: the second year's charge is on the value after the first.
    assert charge(_asset(), date(2027, 4, 30), []) == (date(2026, 4, 1), D("10739.73"))
    # A later run picks up from where the last stopped, on that year's opening value.
    a = _asset(depreciated=D("10000"), depreciated_through=date(2027, 3, 31))
    assert charge(a, date(2027, 4, 30), [(date(2027, 3, 31), D("10000"))]) == (
        date(2027, 4, 1),
        D("739.73"),
    )
    # SLM never goes below salvage.
    s = _asset(method="slm", rate=D("100"), cost=D("1000"), salvage=D("100"))
    assert charge(s, date(2029, 1, 1), []) == (date(2026, 4, 1), D("900.00"))
    assert charge(s, date(2026, 3, 31), []) is None  # before it was put to use
    assert charge(_asset(status="disposed"), date(2027, 1, 1), []) is None


def _new(cl: Client, **kw: object) -> dict:
    r = cl.post(FA, kw)
    assert r.status_code == 201, r.text
    return r.json()


@pytest.mark.db
def test_register_depreciation_undo_and_disposal(
    new_client: Callable[[], Client], clean_db: str
) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    acc = _books(a)
    assert (
        _jv(a, "2026-04-10", (acc["1720"], "120000", "0"), (acc["bank"], "0", "120000")).status_code
        == 201
    )
    comp = _new(
        a, code="IT-1", name="Design workstation", account_id=acc["1720"],
        put_to_use="2026-04-10", cost="120000", method="slm", rate="40",
    )  # fmt: skip
    # A vehicle in use before these books: depreciated from the books' first day.
    van = _new(
        a, code="VEH-1", name="Installation van", account_id=acc["1710"],
        put_to_use="2025-04-01", cost="800000", method="wdv", rate="15",
        opening_depreciation="120000",
    )  # fmt: skip
    assert van["depreciated_through"] == "2026-03-31" and van["book_value"] == "680000.00"
    # Checks.
    r = a.post(FA, {**{k: comp[k] for k in ("name", "account_id", "put_to_use", "method")},
                    "code": "IT-1", "cost": "1", "rate": "1"})  # fmt: skip
    assert r.status_code == 409 and r.json()["code"] == "asset_code_taken"
    r = a.post(FA, {"code": "X", "name": "X", "account_id": acc["bank"], "put_to_use": "2026-05-01",
                    "cost": "100", "method": "slm", "rate": "10"})  # fmt: skip
    assert r.status_code == 422 and r.json()["code"] == "wrong_account"

    r = a.post(f"{FA}/depreciation", {"through": "2026-09-30"})
    assert r.status_code == 201, r.text
    run = r.json()
    # Workstation: 120000 x 40% x 174/365; van: 680000 x 15% x 183/365.
    assert {ln["code"]: ln["amount"] for ln in run["lines"]} == {
        "IT-1": "22882.19",
        "VEH-1": "51139.73",
    }
    assert run["amount"] == "74021.92"
    assert _jlines(a, run["journal_entry_id"]) == {
        "6100": ("74021.92", "0.00"),
        "1790": ("0.00", "74021.92"),
    }
    again = a.post(f"{FA}/depreciation", {"through": "2026-09-30"})
    assert again.status_code == 409 and again.json()["code"] == "nothing_to_depreciate"

    # Undo puts everything back; only the latest run can be undone.
    r = a.post(f"{FA}/depreciation/{run['id']}/undo")
    assert r.status_code == 200 and r.json()["reversal_journal_id"]
    assets = {x["code"]: x for x in a.get(FA).json()}
    assert assets["IT-1"]["depreciated"] == "0.00" and assets["IT-1"]["depreciated_through"] is None
    assert assets["VEH-1"]["depreciated_through"] == "2026-03-31"
    assert a.post(f"{FA}/depreciation/{run['id']}/undo").json()["code"] == "not_latest_run"
    run = a.post(f"{FA}/depreciation", {"through": "2026-09-30"}).json()
    assert run["amount"] == "74021.92"
    assert len(a.get(f"{FA}/depreciation").json()) == 2

    # Sold on 31 Oct for 90000: a month's depreciation, then the loss on sale.
    r = a.post(f"{FA}/{comp['id']}/dispose", {"disposed_on": "2026-10-31", "amount": "90000"})
    assert r.status_code == 422 and r.json()["code"] == "account_required"
    r = a.post(
        f"{FA}/{comp['id']}/dispose",
        {"disposed_on": "2026-10-31", "amount": "90000", "account_id": acc["bank"]},
    )
    assert r.status_code == 200, r.text
    sold = r.json()
    assert sold["status"] == "disposed" and sold["depreciated"] == "26958.90"
    lines = _jlines(a, sold["disposal_journal_id"])
    assert lines == {
        "1200": ("90000.00", "0.00"),
        "6100": ("4076.71", "0.00"),
        "1790": ("22882.19", "0.00"),
        "6110": ("3041.10", "0.00"),
        "1720": ("0.00", "120000.00"),
    }
    r = a.post(f"{FA}/{comp['id']}/dispose", {"disposed_on": "2026-11-01", "amount": "0"})
    assert r.json()["code"] == "asset_disposed"
    assert a.delete(f"{FA}/{comp['id']}").status_code == 409
    # The run with the sold asset can no longer be undone.
    assert a.post(f"{FA}/depreciation/{run['id']}/undo").json()["code"] == "asset_disposed"
    # An asset added by mistake can be deleted.
    oops = _new(a, code="OOPS", name="Typo", account_id=acc["1700"], put_to_use="2026-06-01",
                cost="10", method="slm", rate="10")  # fmt: skip
    assert a.delete(f"{FA}/{oops['id']}").status_code == 204
    tb = a.get(f"{AC}/reports/trial-balance?as_of=2027-03-31").json()
    assert tb["total_debit"] == tb["total_credit"]


@pytest.mark.db
def test_tally_export(new_client: Callable[[], Client], clean_db: str) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    acc = _books(a)
    cust = _customer(a, "Sharma Residence", gstin="27ABCDE1234F1Z5")
    inv = _issue(a, _draft(a, cust["id"], _line("Solar system", "1", "100000", "18")))
    r = a.post(
        f"{AC}/receipts",
        {"party_id": cust["id"], "settle_date": "2026-05-20", "amount": "50000", "mode": "upi",
         "account_id": acc["bank"]},
    )  # fmt: skip
    assert r.status_code == 201
    _jv(a, "2026-06-01", (acc["5600"], "25000", "0"), (acc["bank"], "0", "25000"))
    r = a.get(f"{AC}/export/tally?date_from=2026-04-01&date_to=2027-03-31")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/xml")
    root = ET.fromstring(r.content)  # noqa: S314 - our own output
    ledgers = {lg.findtext("NAME"): lg.findtext("PARENT") for lg in root.iter("LEDGER")}
    assert ledgers["Sharma Residence"] == "Sundry Debtors"
    assert ledgers["Bank account"] == "Bank Accounts"
    assert ledgers["Output CGST"] == "Duties & Taxes"
    assert ledgers["Sales of solar systems"] == "Sales Accounts"
    assert ledgers["Rent"] == "Indirect Expenses"
    vouchers = list(root.iter("VOUCHER"))
    assert [v.get("VCHTYPE") for v in vouchers] == ["Sales", "Receipt", "Journal"]
    sale = vouchers[0]
    assert sale.findtext("VOUCHERNUMBER") == inv["number"] and sale.findtext("DATE") == "20260510"
    entries = {
        le.findtext("LEDGERNAME"): (le.findtext("AMOUNT"), le.findtext("ISDEEMEDPOSITIVE"))
        for le in sale.iter("ALLLEDGERENTRIES.LIST")
    }
    assert entries["Sharma Residence"] == ("-118000.00", "Yes")
    assert entries["Sales of solar systems"] == ("100000.00", "No")
    total = sum(
        D(le.findtext("AMOUNT") or "0") for v in vouchers for le in v.iter("ALLLEDGERENTRIES.LIST")
    )
    assert total == 0
    bad = a.get(f"{AC}/export/tally?date_from=2026-04-01&date_to=2028-03-31")
    assert bad.status_code == 422


@pytest.mark.db
def test_tiers_roles_and_isolation(new_client: Callable[[], Client], clean_db: str) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    acc = _books(a)
    asset = _new(a, code="IT-1", name="Laptop", account_id=acc["1720"], put_to_use="2026-04-10",
                 cost="60000", method="slm", rate="40")  # fmt: skip
    run = a.post(f"{FA}/depreciation", {"through": "2026-06-30"}).json()
    b = signup(new_client, "b@example.com", "Org B")
    b_acc = _books(b, gstin="27AABCB1234K1Z5", pan="AABCB1234K")
    assert b.get(FA).json() == []
    assert (
        b.post(
            f"{FA}/{asset['id']}/dispose", {"disposed_on": "2026-07-01", "amount": "0"}
        ).status_code
        == 404
    )
    assert b.delete(f"{FA}/{asset['id']}").status_code == 404
    assert b.post(f"{FA}/depreciation/{run['id']}/undo").status_code == 404
    assert b.get(f"{FA}/depreciation").json() == []
    # Another company's account cannot be used.
    r = b.post(FA, {"code": "X", "name": "X", "account_id": acc["1720"], "put_to_use": "2026-05-01",
                    "cost": "100", "method": "slm", "rate": "10"})  # fmt: skip
    assert r.status_code == 422
    xml = b.get(f"{AC}/export/tally?date_from=2026-04-01&date_to=2027-03-31").content
    assert b"VOUCHER " not in xml and b"Laptop" not in xml
    del b_acc

    sales = join(new_client, invite(a, "s@example.com", "sales"))
    assert sales.get(FA).status_code == 403
    assert (
        sales.get(f"{AC}/export/tally?date_from=2026-04-01&date_to=2027-03-31").status_code == 403
    )

    staff = signup(new_client, "ops@example.com", "Platform Ops")
    _make_admin(clean_db, staff)
    plan = _plan(staff, "starter", "0")
    assert staff.patch(f"{PL}/plans/{plan['id']}", {"is_default": True}).status_code == 200
    for resp in (
        a.get(FA),
        a.post(f"{FA}/depreciation", {"through": "2026-07-31"}),
        a.get(f"{AC}/export/tally?date_from=2026-04-01&date_to=2027-03-31"),
    ):
        assert resp.status_code == 402, resp.text
