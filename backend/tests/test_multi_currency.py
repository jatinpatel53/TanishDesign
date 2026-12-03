"""Foreign-currency export invoices and receipts with exchange differences (Phase 9.6d)."""

from collections.abc import Callable

import pytest

from tests.clients import Client, signup
from tests.test_accounting import AC, _books
from tests.test_accounting_advanced import _jlines
from tests.test_accounting_documents import INV, _customer, _line
from tests.test_design import store  # noqa: F401 - in-memory file store fixture

pytestmark = pytest.mark.usefixtures("store")

FX = f"{AC}/receipts/foreign"


def _export(cl: Client, cust: str, *lines: dict, **kw: object) -> dict:
    body = {"customer_id": cust, "invoice_date": "2026-05-10", "lines": list(lines),
            "currency_code": "USD", "exchange_rate": "83.25", **kw}  # fmt: skip
    r = cl.post(INV, body)
    assert r.status_code == 201, r.text
    r = cl.post(f"{INV}/{r.json()['id']}/issue")
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.db
def test_export_invoice_receipts_and_exchange(
    new_client: Callable[[], Client], clean_db: str
) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    acc = _books(a)
    acme = _customer(a, "Acme GmbH")
    inv = _export(a, acme["id"], _line("Design services", "1", "1000", "0", hsn="998331"),
                  export_lut="AD270326000123")  # fmt: skip
    assert (inv["place_of_supply"], inv["supply_type"], inv["currency_code"]) == (
        "97",
        "inter",
        "USD",
    )
    assert (inv["subtotal"], inv["total"], inv["round_off"], inv["foreign_total"]) == (
        "83250.00", "83250.00", "0.00", "1000.00",
    )  # fmt: skip
    assert inv["lines"][0]["foreign_unit_price"] == "1000.00"
    assert inv["lines"][0]["unit_price"] == "83250.00"
    assert _jlines(a, inv["journal_entry_id"]) == {
        "1300": ("83250.00", "0.00"),
        "4100": ("0.00", "83250.00"),
    }
    pdf = a.get(f"{INV}/{inv['id']}/pdf")
    assert pdf.status_code == 200

    # Rupee receipts do not touch it.
    r = a.post(f"{AC}/receipts", {
        "party_id": acme["id"], "settle_date": "2026-05-20", "amount": "1000", "mode": "upi",
        "account_id": acc["bank"], "allocations": [{"document_id": inv["id"], "amount": "1000"}],
    })  # fmt: skip
    assert r.status_code == 422 and r.json()["code"] == "document_not_open"

    body = {"invoice_id": inv["id"], "settle_date": "2026-06-05", "foreign_amount": "400",
            "exchange_rate": "84", "account_id": acc["bank"], "reference": "SWIFT-1"}  # fmt: skip
    r = a.post(FX, body)
    assert r.status_code == 201, r.text
    st = r.json()
    assert (st["amount"], st["foreign_amount"], st["fx_difference"]) == (
        "33300.00",
        "400.00",
        "300.00",
    )
    assert _jlines(a, st["journal_entry_id"]) == {
        "1200": ("33600.00", "0.00"),
        "1300": ("0.00", "33300.00"),
        "4500": ("0.00", "300.00"),
    }
    got = a.get(f"{INV}/{inv['id']}").json()
    assert (got["balance"], got["foreign_balance"]) == ("49950.00", "600.00")
    assert a.post(FX, body | {"foreign_amount": "601"}).json()["code"] == "over_allocation"
    # The rest at a lower rate: the invoice clears fully and the shortfall is a loss.
    r = a.post(
        FX, body | {"foreign_amount": "600", "exchange_rate": "82.5", "settle_date": "2026-06-30"}
    )
    st = r.json()
    assert (st["amount"], st["fx_difference"]) == ("49950.00", "-450.00")
    assert _jlines(a, st["journal_entry_id"]) == {
        "1200": ("49500.00", "0.00"),
        "1300": ("0.00", "49950.00"),
        "6300": ("450.00", "0.00"),
    }
    got = a.get(f"{INV}/{inv['id']}").json()
    assert (got["balance"], got["foreign_balance"], got["payment_status"]) == (
        "0.00",
        "0.00",
        "paid",
    )

    # Credit notes are refused for now.
    note = {
        "kind": "credit",
        "document_id": inv["id"],
        "note_date": "2026-07-01",
        "reason": "discount",
        "lines": [{"description": "x", "taxable_value": "10", "gst_rate": "0", "hsn_sac": "9983"}],
    }
    r = a.post(f"{AC}/notes", note)
    assert r.json()["code"] == "foreign_invoice_note"

    # Checks on drafts.
    base = {"customer_id": acme["id"], "invoice_date": "2026-05-10",
            "lines": [_line("x", "1", "10", "0")]}  # fmt: skip
    assert a.post(INV, base | {"exchange_rate": "80"}).json()["code"] == "rate_for_inr"
    assert a.post(INV, base | {"currency_code": "USD"}).json()["code"] == "exchange_rate_required"
    r = a.post(INV, base | {"currency_code": "USD", "exchange_rate": "80", "place_of_supply": "27"})
    assert r.json()["code"] == "foreign_currency_export_only"
    # A receipt in foreign currency only for a foreign invoice.
    rupee = a.post(INV, base | {"customer_id": _customer(a, "Local")["id"]}).json()
    a.post(f"{INV}/{rupee['id']}/issue")
    assert a.post(FX, body | {"invoice_id": rupee["id"]}).json()["code"] == "not_foreign_invoice"


@pytest.mark.db
def test_exports_in_gst_returns(new_client: Callable[[], Client], clean_db: str) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    _books(a)
    assert a.patch(f"{AC}/settings", {"gst_filing": "monthly"}).status_code == 200
    acme = _customer(a, "Acme GmbH")
    lut = _export(a, acme["id"], _line("Design services", "1", "1000", "0", hsn="998331"))
    paid = _export(
        a, acme["id"], _line("Modules", "1", "100", "18", hsn="8541"), exchange_rate="80"
    )
    assert (paid["subtotal"], paid["igst"], paid["total"], paid["foreign_total"]) == (
        "8000.00", "1440.00", "9440.00", "118.00",
    )  # fmt: skip
    g1 = a.get(f"{AC}/gst/gstr1/052026").json()
    exp = {g["exp_typ"]: g["inv"] for g in g1["payload"]["exp"]}
    assert [i["inum"] for i in exp["WOPAY"]] == [lut["number"]]
    assert exp["WPAY"][0]["itms"] == [{"txval": 8000.0, "rt": 18.0, "iamt": 1440.0, "csamt": 0.0}]
    assert "b2cl" not in g1["payload"] and "nil" not in g1["payload"]
    assert g1["summary"]["exp"] == {"count": 2, "txval": 91250.0, "iamt": 1440.0}
    g3 = a.get(f"{AC}/gst/gstr3b/052026").json()
    sup = g3["payload"]["sup_details"]
    assert sup["osup_zero"] == {"txval": 91250.0, "iamt": 1440.0, "csamt": 0.0}
    assert sup["osup_det"]["txval"] == 0.0 and sup["osup_nil_exmp"]["txval"] == 0.0
