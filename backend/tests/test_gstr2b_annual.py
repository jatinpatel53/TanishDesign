"""GSTR-2B import and matching, IMS actions, the 3B credit check, GSTR-9 and GSTR-9C (9.4b);
tiers and tenant isolation."""

from collections.abc import Callable
from typing import Any

import pytest

from tests.clients import Client, signup
from tests.test_accounting import AC
from tests.test_accounting_documents import _supplier
from tests.test_billing import PL, _make_admin, _plan
from tests.test_design import store  # noqa: F401 - in-memory file store fixture
from tests.test_gst_returns import GST, _month

pytestmark = pytest.mark.usefixtures("store")

TWO_B = f"{GST}/gstr2b"
SUP = "27AAACP1234F1Z5"


def _inv(num: str, txval: float, cgst: float = 0, igst: float = 0, **extra: Any) -> dict:
    return {
        "inum": num, "dt": "05-05-2026", "val": txval + 2 * cgst + igst, "pos": "27",
        "rev": "N", "itcavl": "Y", "typ": "R",
        "items": [{"num": 1, "rt": 18, "txval": txval, "igst": igst, "cgst": cgst,
                   "sgst": cgst, "cess": 0}],
        **extra,
    }  # fmt: skip


def _file(*b2b: tuple[str, list[dict]], cdnr: list | None = None, period: str = "052026") -> dict:
    return {
        "chksum": "x",
        "data": {
            "gstin": "27AAPCS1234F1Z5",
            "rtnprd": period,
            "docdata": {
                "b2b": [{"ctin": c, "trdnm": "Supplier", "inv": i} for c, i in b2b],
                "cdnr": cdnr or [],
            },
        },
    }


@pytest.mark.db
def test_gstr2b_matching_and_ims(new_client: Callable[[], Client]) -> None:
    cl = signup(new_client, "a@example.com", "Org A")
    _month(cl)
    other = _supplier(cl, "Ravi Cables", gstin="27AAACR1234F1Z5")
    r = cl.post(
        f"{AC}/bills",
        {
            "supplier_id": other["id"], "supplier_invoice_number": "RC/9",
            "bill_date": "2026-05-12",
            "lines": [{"description": "Cable", "quantity": "1", "unit_price": "1000",
                       "gst_rate": "18", "hsn_sac": "8544"}],
        },
    )  # fmt: skip
    assert r.status_code == 201, r.text
    assert cl.get(f"{TWO_B}/052026").json()["imported"] is False

    first = _file(
        (SUP, [_inv("pst-1", 40000, cgst=3600), _inv("PST/2", 10000, cgst=900)]),
        ("29AAACQ1234F1Z5", [_inv("Q-77", 20000, igst=3600)]),
        cdnr=[{"ctin": SUP, "nt": [{"ntnum": "CN-5", "dt": "20-05-2026", "val": 1180,
                                    "typ": "C", "itcavl": "Y",
                                    "items": [{"rt": 18, "txval": 1000, "igst": 0,
                                               "cgst": 90, "sgst": 90}]}]}],
    )  # fmt: skip
    rec = cl.post(f"{TWO_B}/052026/import", first)
    assert rec.status_code == 200, rec.text
    rec = rec.json()
    by = {d["doc_number"]: d for d in rec["documents"]}
    assert by["pst-1"]["status"] == "matched" and by["pst-1"]["bill_number"]
    assert by["PST/2"]["status"] == "missing_in_books"
    assert by["Q-77"]["status"] == "missing_in_books"
    assert by["CN-5"]["status"] == "note" and by["CN-5"]["doc_type"] == "credit_note"
    assert [b["supplier_invoice_number"] for b in rec["missing_in_2b"]] == ["RC/9"]
    assert rec["counts"] == {"matched": 1, "missing_in_books": 2, "note": 1, "missing_in_2b": 1}
    assert rec["itc_2b"] == {"igst": "3600.00", "cgst": "4410.00", "sgst": "4410.00"}
    assert rec["itc_books"] == {"igst": "0.00", "cgst": "3690.00", "sgst": "3690.00"}

    # IMS: rejecting needs a reason and takes the document out of the credit.
    pst2 = by["PST/2"]["id"]
    bad = cl.post(f"{TWO_B}/documents/{pst2}/action", {"action": "rejected"})
    assert bad.json()["code"] == "reason_required"
    r = cl.post(f"{TWO_B}/documents/{pst2}/action",
                {"action": "rejected", "reason": "Not received"})  # fmt: skip
    assert r.status_code == 200 and r.json()["ims_action"] == "rejected"
    assert cl.get(f"{TWO_B}/052026").json()["itc_2b"]["cgst"] == "3510.00"
    g3 = cl.get(f"{GST}/gstr3b/052026").json()
    assert g3["summary"]["itc_2b"] == {"iamt": 3600.0, "camt": 3510.0, "samt": 3510.0}

    # Importing again updates amounts, keeps IMS actions, drops what left the statement.
    second = _file((SUP, [_inv("PST-1", 40000, cgst=3700), _inv("PST/2", 10000, cgst=900)]))
    rec = cl.post(f"{TWO_B}/052026/import", second).json()
    by = {d["doc_number"]: d for d in rec["documents"]}
    assert set(by) == {"PST-1", "PST/2"}  # "pst-1" left the statement; "PST-1" is new
    pst1 = by["PST-1"]
    assert pst1["status"] == "mismatch" and pst1["differences"] == {
        "cgst": "100.00", "sgst": "100.00",
    }  # fmt: skip
    assert by["PST/2"]["ims_action"] == "rejected"
    assert "Q-77" not in by

    assert cl.post(f"{TWO_B}/052026/import", _file(period="062026")).json()["code"] == (
        "gstr2b_period"
    )
    assert cl.post(f"{TWO_B}/052026/import", _file(("27BAD", []))).json()["code"] == (
        "invalid_gstr2b"
    )

    b = signup(new_client, "b@example.com", "Org B")
    _month(b)
    assert b.get(f"{TWO_B}/052026").json()["imported"] is False
    assert b.post(f"{TWO_B}/documents/{pst2}/action", {"action": "accepted"}).status_code == 404


@pytest.mark.db
def test_gstr9_and_9c(new_client: Callable[[], Client]) -> None:
    cl = signup(new_client, "a@example.com", "Org A")
    _month(cl)
    assert (
        cl.post(f"{GST}/returns/GSTR3B/052026/filed", {"filed_on": "2026-06-20"}).status_code == 201
    )  # noqa: E501
    g9 = cl.get(f"{GST}/gstr9/2026-27")
    assert g9.status_code == 200, g9.text
    t = g9.json()["payload"]
    assert t["table4"]["4B_b2b"]["txval"] == 150000.0
    assert t["table4"]["4A_b2c"]["txval"] == 228000.0
    assert t["table4"]["4I_credit_notes"]["txval"] == 10000.0
    assert t["table4"]["4N_total"] == {"txval": 368000.0, "iamt": 28300.0, "camt": 9720.0,
                                       "samt": 9720.0}  # fmt: skip
    assert t["table5"] == {"5D_nil_rated": 1000.0, "5N_total": 369000.0}
    assert t["table8"]["8B_as_per_books"] == {"iamt": 0.0, "camt": 3150.0, "samt": 3150.0}
    assert t["table9"]["paid_through_3b"] == {"iamt": 28300.0, "camt": 9720.0, "samt": 9720.0}
    assert any(r["hsn_sc"] == "8541" for r in t["table17"])
    assert cl.get(f"{GST}/gstr9/2026-28").json()["code"] == "invalid_fiscal_year"

    c = cl.get(f"{GST}/gstr9c/2026-27").json()["payload"]
    assert c["turnover"] == {"books": 369000.0, "gstr9": 369000.0, "difference": 0.0}
    assert c["tax"]["difference"] == {"iamt": 0.0, "camt": 0.0, "samt": 0.0}
    assert c["itc"]["difference"] == {"iamt": 0.0, "camt": 0.0, "samt": 0.0}
    early = cl.post(f"{GST}/returns/GSTR9C/2026-27/filed", {"filed_on": "2026-12-01"})
    assert early.json()["code"] == "filed_before_period_end"
    no9 = cl.post(f"{GST}/returns/GSTR9C/2025-26/filed", {"filed_on": "2026-12-01"})
    assert no9.json()["code"] == "gstr9_not_filed"
    assert (
        cl.post(f"{GST}/returns/GSTR9/2025-26/filed", {"filed_on": "2026-12-01"}).status_code == 201
    )  # noqa: E501
    assert (
        cl.post(f"{GST}/returns/GSTR9C/2025-26/filed", {"filed_on": "2026-12-01"}).status_code
        == 201
    )  # noqa: E501
    f = cl.get(f"{GST}/gstr9/2026-27?format=json")
    assert f.status_code == 200 and f.json()["fy"] == "2026-27"


@pytest.mark.db
def test_2b_and_annual_need_advanced(new_client: Callable[[], Client], clean_db: str) -> None:
    staff = signup(new_client, "ops@example.com", "Platform Ops")
    _make_admin(clean_db, staff)
    plan = _plan(staff, "starter", "0")
    assert staff.patch(f"{PL}/plans/{plan['id']}", {"is_default": True}).status_code == 200
    a = signup(new_client, "a@example.com", "Org A")
    _month(a, notes=False)
    for resp in (
        a.get(f"{TWO_B}/052026"),
        a.post(f"{TWO_B}/052026/import", _file()),
        a.get(f"{GST}/gstr9/2026-27"),
        a.get(f"{GST}/gstr9c/2026-27"),
    ):
        assert resp.status_code == 402, resp.text
    assert a.get(f"{GST}/gstr3b/052026").json()["summary"]["itc_2b"] is None
